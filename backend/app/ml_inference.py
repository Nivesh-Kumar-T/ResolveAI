"""Score bounded database windows and publish deduplicated incident updates."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Connection, Engine, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app import ml_models as detector, telemetry_models as telemetry
from app.settings import Settings
from app.incident_lifecycle import Lifecycle, record_detection
from app.telemetry_store import retry_database
from ml.artifacts import Bundle
from ml.features import FEATURES, METRIC_NAMES, US, as_datetime, event_from_log, extract, group_for, samples_from_rows, time_us

DETECTOR_ID = "isolation-forest"
LOCK_ID = 7643250400
MAX_INPUT_ROWS = 20_000
MAX_WINDOWS = 25_000


def load_windows(connection: Connection, bundle: Bundle, after: int, until: int) -> list:
    lower = as_datetime(after - bundle.window.width_us)
    upper = as_datetime(until)
    logs, metrics = telemetry.logs, telemetry.metrics
    log_rows = connection.execute(
        select(logs.c.timestamp, logs.c.service_name, logs.c.severity, logs.c.attributes)
        .where(logs.c.timestamp >= lower, logs.c.timestamp < upper,
               logs.c.attributes["event"].astext == "http_request")
        .order_by(logs.c.timestamp, logs.c.id).limit(MAX_INPUT_ROWS + 1)
    ).mappings().all()
    metric_rows = connection.execute(
        select(metrics.c.timestamp, metrics.c.service_name, metrics.c.metric_name, metrics.c.metric_value)
        .where(metrics.c.timestamp >= lower, metrics.c.timestamp < upper, metrics.c.metric_name.in_(METRIC_NAMES))
        .order_by(metrics.c.timestamp, metrics.c.id).limit(MAX_INPUT_ROWS + 1)
    ).mappings().all()
    if max(len(log_rows), len(metric_rows)) > MAX_INPUT_ROWS:
        raise ValueError("Inference scan exceeded its row limit. Reduce ML_LOOKBACK_SECONDS.")
    events = [event for row in log_rows if (event := event_from_log(dict(row))) is not None]
    samples = samples_from_rows([dict(row) for row in metric_rows])
    windows = extract(events, samples, bundle.window, after_us=after, until_us=until)
    if len(windows) > MAX_WINDOWS:
        raise ValueError("Inference scan exceeded its window limit. Reduce ML_LOOKBACK_SECONDS.")
    return windows


def attach_incident(connection: Connection, anomaly_id, service: str, instant, score: float, gap: int) -> bool:
    incidents = detector.incidents
    group = group_for(service)
    first_allowed = as_datetime(time_us(instant) - gap * US)
    existing = connection.execute(
        select(incidents).where(
            incidents.c.group_key == group, incidents.c.closed_at.is_(None),
            incidents.c.lifecycle_state.not_in([Lifecycle.RESOLVED, Lifecycle.CLOSED]),
            incidents.c.last_seen_at >= first_allowed, incidents.c.last_seen_at <= instant,
        ).order_by(incidents.c.last_seen_at.desc()).limit(1).with_for_update()
    ).mappings().one_or_none()
    if existing is None:
        incident_id = uuid4()
        connection.execute(incidents.insert().values(
            id=incident_id, group_key=group, first_seen_at=instant, last_seen_at=instant,
            affected_services=[service], anomaly_count=1, peak_score=score,
        ))
        record_detection(connection, incident_id, instant)
    else:
        incident_id = existing["id"]
        connection.execute(update(incidents).where(incidents.c.id == incident_id).values(
            last_seen_at=instant, affected_services=sorted({*existing["affected_services"], service}),
            anomaly_count=existing["anomaly_count"] + 1, peak_score=max(existing["peak_score"], score),
        ))
    connection.execute(update(detector.anomalies).where(detector.anomalies.c.id == anomaly_id)
                       .values(incident_id=incident_id))
    return existing is None


def run_inference(engine: Engine, settings: Settings, bundle: Bundle, *, now: datetime | None = None) -> dict:
    step = bundle.window.stride_us
    cutoff = (time_us(now or datetime.now(UTC)) - settings.ml_late_arrival_seconds * US) // step * step
    first = cutoff - settings.ml_lookback_seconds * US
    state = detector.inference_state

    def process() -> dict:
        with engine.begin() as connection:
            if not connection.execute(select(func.pg_try_advisory_xact_lock(LOCK_ID))).scalar_one():
                return {"status": "busy", "version": bundle.version}
            watermark = connection.execute(select(state.c.watermark).where(state.c.id == DETECTOR_ID)).scalar_one_or_none()
            after = max(first, time_us(watermark)) if watermark else first
            if after >= cutoff:
                return {"status": "up_to_date", "version": bundle.version, "windows": 0, "anomalies": 0, "incidents": 0}
            windows = load_windows(connection, bundle, after, cutoff)
            scores = bundle.scores(windows)
            anomalies, opened = 0, 0
            for window, score in zip(windows, scores, strict=True):
                if score < bundle.threshold:
                    continue
                end = as_datetime(window.end_us)
                statement = insert(detector.anomalies).values(
                    id=uuid4(), service_name=window.service, window_start=as_datetime(window.start_us),
                    window_end=end, score=float(score), threshold=bundle.threshold, model_version=bundle.version,
                    features=dict(zip(FEATURES, window.values, strict=True)),
                ).on_conflict_do_nothing(constraint="uq_ml_anomaly_service_window").returning(detector.anomalies.c.id)
                anomaly_id = connection.execute(statement).scalar_one_or_none()
                if anomaly_id is None:
                    continue
                anomalies += 1
                opened += attach_incident(connection, anomaly_id, window.service, end, float(score),
                                          settings.ml_incident_gap_seconds)
            stale = as_datetime(cutoff - settings.ml_incident_gap_seconds * US)
            connection.execute(update(detector.incidents).where(
                detector.incidents.c.closed_at.is_(None), detector.incidents.c.last_seen_at < stale,
            ).values(closed_at=as_datetime(cutoff)))
            fields = {"watermark": as_datetime(cutoff), "model_version": bundle.version}
            connection.execute(insert(state).values(id=DETECTOR_ID, **fields)
                               .on_conflict_do_update(index_elements=[state.c.id], set_=fields))
            return {"status": "scored", "version": bundle.version, "windows": len(windows),
                    "anomalies": anomalies, "incidents": opened}

    return retry_database(process)
