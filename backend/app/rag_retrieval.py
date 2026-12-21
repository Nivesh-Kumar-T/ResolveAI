"""Scoped PostgreSQL retrieval, rank fusion and CPU reranking."""
import hashlib
import json
import re
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime
from functools import lru_cache
from threading import RLock, BoundedSemaphore
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, func, literal_column, select, text
from app.telemetry_types import utc

from app.knowledge_embedding import REVISION, embed, encoder
from app.knowledge_models import chunks, documents, versions
from app.evaluation_corpus import evaluation_condition
from app.llmops import observe

RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
RERANK_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
STOP_WORDS = set("a an the is are was were what which where when why how to of for and or in on with can should do does I my me we our it its be after before".lower().split())
ACRONYMS = {"db": "database", "otel": "opentelemetry", "fts": "full text search"}


class RetrievalQuery(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(min_length=2, max_length=1000)
    strategy: Literal["v1", "v2", "v3", "v4"] = "v4"
    top_k: int | None = Field(default=None, ge=1, le=20)
    service_name: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_.-]{1,128}$")
    document_type: Literal["runbook", "incident", "documentation", "other"] | None = None
    rewrite: bool = True
    parent_child: bool = False
    observed_before: datetime | None = None
    evaluation_only: bool = False

    @field_validator("observed_before")
    @classmethod
    def normalize_cutoff(cls, value):
        return utc(value) if value is not None else None


def rewrite_query(query: str, enabled: bool) -> tuple[str, str]:
    normalized = " ".join(query.split())
    words = re.findall(r"[A-Za-z0-9]+", normalized.lower())
    if enabled:
        expansions = [ACRONYMS[word] for word in words if word in ACRONYMS]
        dense = " ".join([normalized, *dict.fromkeys(expansions)])
        terms = [word for word in re.findall(r"[a-z0-9]+", dense.lower()) if word not in STOP_WORDS]
        lexical = " OR ".join(dict.fromkeys(terms))
        return dense, lexical or normalized
    return normalized, normalized


@lru_cache(maxsize=1)
def cross_encoder():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(RERANK_MODEL, revision=RERANK_REVISION, device="cpu", max_length=512,
                        trust_remote_code=False, model_kwargs={"use_safetensors": True}, token=False)


def reciprocal_rank_fusion(rankings: list[list[dict]], constant: int = 60) -> list[dict]:
    records = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            record = records.setdefault(item["chunk_id"], {**item, "rrf_score": 0.0})
            record.update({key: value for key, value in item.items() if value is not None})
            record["rrf_score"] += 1 / (constant + rank)
    return sorted(records.values(), key=lambda item: (-item["rrf_score"], str(item["chunk_id"])))


def latest_ready(observed_before=None, evaluation_only=False):
    statement = select(versions.c.document_id, func.max(versions.c.number).label("number")).where(
        versions.c.status == "ready")
    if evaluation_only:
        statement = statement.select_from(versions.join(documents)).where(evaluation_condition(documents, versions))
    if observed_before:
        statement = statement.where(versions.c.observed_at < observed_before)
    return statement.group_by(versions.c.document_id).subquery()


def scope_conditions(query: RetrievalQuery):
    conditions = [versions.c.status == "ready", versions.c.embedding_revision == REVISION]
    if query.evaluation_only:
        conditions.append(evaluation_condition(documents, versions))
    if query.service_name:
        conditions.append(versions.c.service_name == query.service_name)
    if query.document_type:
        conditions.append(versions.c.document_type == query.document_type)
    if query.observed_before:
        conditions.append(versions.c.observed_at < query.observed_before)
    return conditions


def scoped_versions(query: RetrievalQuery):
    latest = latest_ready(query.observed_before, query.evaluation_only)
    return versions.join(latest, and_(versions.c.document_id == latest.c.document_id,
                                      versions.c.number == latest.c.number)).join(documents)


def base_query(query: RetrievalQuery):
    return (select(chunks.c.id.label("chunk_id"), chunks.c.version_id, chunks.c.ordinal,
                   chunks.c.heading, chunks.c.page, chunks.c.text, chunks.c.content_hash,
                   documents.c.id.label("document_id"), documents.c.source_key,
                   versions.c.source_url, versions.c.filename, versions.c.license,
                   versions.c.number.label("version"), versions.c.observed_at,
                   versions.c.service_name, versions.c.document_type)
            .select_from(chunks.join(scoped_versions(query), chunks.c.version_id == versions.c.id))
            .where(*scope_conditions(query)))


def corpus_version(connection, query: RetrievalQuery) -> str:
    rows = connection.execute(select(versions.c.id, versions.c.checksum, versions.c.source_url,
                                     versions.c.license, versions.c.observed_at, versions.c.service_name,
                                     versions.c.document_type, versions.c.chunk_size, versions.c.overlap)
                              .select_from(scoped_versions(query)).where(*scope_conditions(query))
                              .order_by(versions.c.id)).all()
    return hashlib.sha256(json.dumps([list(row) for row in rows], default=str).encode()).hexdigest()


class Retriever:
    def __init__(self, engine, settings, model_factory=encoder, reranker_factory=cross_encoder):
        self.engine = engine
        self.settings = settings
        self.model_factory = model_factory
        self.reranker_factory = reranker_factory
        self.cache = OrderedDict()
        self.embedding_cache = OrderedDict()
        self.lock = RLock()
        self.model_lock = RLock()
        self.slots = BoundedSemaphore(settings.rag_max_concurrency)

    def retrieve(self, query: RetrievalQuery, *, use_cache: bool = True, statement_timeout_ms: int | None = None,
                 use_embedding_cache: bool | None = None) -> dict:
        if not self.slots.acquire(blocking=False):
            raise RuntimeError("retrieval_capacity_exceeded")
        try:
            with observe(self.settings, "retrieval", kind="retriever", strategy=query.strategy, model_revision=REVISION,
                         top_k=query.top_k or self.settings.rag_default_top_k) as observation:
                result = self._retrieve(query, use_cache=use_cache, statement_timeout_ms=statement_timeout_ms,
                    use_embedding_cache=use_cache if use_embedding_cache is None else use_embedding_cache)
                observation.fields.update(cache_hit=result["cache_hit"], embedding_cache_hit=result.get("embedding_cache_hit", False),
                                          result_count=len(result["hits"]))
                return result
        finally:
            self.slots.release()

    def query_embedding(self, dense_query: str, use_cache: bool):
        key = (REVISION, hashlib.sha256(dense_query.encode()).hexdigest())
        with self.model_lock:
            if use_cache and key in self.embedding_cache:
                self.embedding_cache.move_to_end(key)
                return self.embedding_cache[key], True
            vector = embed(self.model_factory(), ["Represent this sentence for searching relevant passages: " + dense_query])[0]
            if use_cache and self.settings.rag_embedding_cache_entries:
                self.embedding_cache[key] = vector
                while len(self.embedding_cache) > self.settings.rag_embedding_cache_entries:
                    self.embedding_cache.popitem(last=False)
            return vector, False

    def _retrieve(self, query: RetrievalQuery, *, use_cache: bool, statement_timeout_ms: int | None, use_embedding_cache: bool) -> dict:
        if self.settings.kb_evaluation_mode:
            query = query.model_copy(update={"evaluation_only": True})
        started = perf_counter()
        top_k = query.top_k or self.settings.rag_default_top_k
        candidate_k = max(top_k, self.settings.rag_candidate_k)
        dense_query, lexical_query = rewrite_query(query.query, query.rewrite)
        # A repeatable-read snapshot keeps ranking and corpus fingerprint consistent.
        with self.engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, connection.begin():
            connection.execute(text("SET TRANSACTION READ ONLY"))
            if statement_timeout_ms is not None:
                connection.execute(text("SELECT set_config('statement_timeout', :timeout, true)"),
                                   {"timeout": str(max(1, min(90000, int(statement_timeout_ms))))})
            fingerprint = corpus_version(connection, query)
            key = (fingerprint, hashlib.sha256(query.model_dump_json().encode()).hexdigest(), top_k, candidate_k, REVISION, RERANK_REVISION)
            with self.lock:
                if use_cache and key in self.cache:
                    self.cache.move_to_end(key)
                    return {**deepcopy(self.cache[key]), "cache_hit": True, "latency_ms": (perf_counter() - started) * 1000}
            statement = base_query(query)
            dense, lexical = [], []
            embedding_cache_hit = False
            if query.strategy != "v2":
                vector, embedding_cache_hit = self.query_embedding(dense_query, use_embedding_cache)
                similarity = (1 - chunks.c.embedding.cosine_distance(vector)).label("dense_score")
                dense = [dict(row) for row in connection.execute(statement.add_columns(similarity)
                         .order_by(similarity.desc(), chunks.c.id).limit(candidate_k)).mappings()]
                for rank, item in enumerate(dense, 1):
                    item["dense_rank"] = rank
            if query.strategy != "v1":
                terms = func.websearch_to_tsquery(literal_column("'english'::regconfig"), lexical_query)
                score = func.ts_rank_cd(chunks.c.search_vector, terms).label("keyword_score")
                lexical = [dict(row) for row in connection.execute(statement.add_columns(score)
                           .where(chunks.c.search_vector.op("@@")(terms))
                           .order_by(score.desc(), chunks.c.id).limit(candidate_k)).mappings()]
                for rank, item in enumerate(lexical, 1):
                    item["keyword_rank"] = rank
            if query.strategy == "v1":
                ranked = dense
            elif query.strategy == "v2":
                ranked = lexical
            else:
                ranked = reciprocal_rank_fusion([dense, lexical])[:candidate_k]
                if query.strategy == "v4" and ranked:
                    with self.model_lock, observe(self.settings, "reranking", model=RERANK_MODEL, model_revision=RERANK_REVISION,
                                                  candidate_count=len(ranked)):
                        scores = self.reranker_factory().predict(
                            [(dense_query, (item["heading"] or "") + "\n" + item["text"]) for item in ranked],
                            batch_size=16, show_progress_bar=False)
                    for item, score in zip(ranked, scores, strict=True):
                        item["rerank_score"] = float(score)
                    ranked.sort(key=lambda item: (-item["rerank_score"], str(item["chunk_id"])))
            # Remove identical passages before truncating to top-k.
            hits, seen = [], set()
            for item in ranked:
                if item["content_hash"] not in seen:
                    hits.append(item)
                    seen.add(item["content_hash"])
                if len(hits) == top_k:
                    break
            expanded = []
            if query.parent_child:
                for hit in hits:
                    # A parent is the source section (same revision, heading and page).
                    siblings = connection.execute(statement.where(
                        chunks.c.version_id == hit["version_id"],
                        chunks.c.heading.is_not_distinct_from(hit["heading"]),
                        chunks.c.page.is_not_distinct_from(hit["page"]),
                        chunks.c.ordinal.between(max(0, hit["ordinal"] - 2), hit["ordinal"] + 2))
                        .order_by(chunks.c.ordinal).limit(5)).mappings()
                    for sibling in siblings:
                        if sibling["content_hash"] not in seen:
                            expanded.append({**sibling, "parent_of": hit["chunk_id"]})
                            seen.add(sibling["content_hash"])
            result = {"strategy": query.strategy, "query": query.query, "dense_query": dense_query,
                      "keyword_query": lexical_query, "corpus_version": fingerprint, "top_k": top_k,
                      "dense_candidates": len(dense), "keyword_candidates": len(lexical),
                      "hits": hits, "expanded": expanded, "cache_hit": False,
                      "embedding_cache_hit": embedding_cache_hit,
                      "latency_ms": (perf_counter() - started) * 1000}
            if use_cache and self.settings.rag_cache_entries:
                with self.lock:
                    self.cache[key] = deepcopy(result)
                    while len(self.cache) > self.settings.rag_cache_entries:
                        self.cache.popitem(last=False)
            return result

    def verify(self, query: RetrievalQuery, fingerprint: str, cited: list[dict]) -> bool:
        if self.settings.kb_evaluation_mode:
            query = query.model_copy(update={"evaluation_only": True})
        with self.engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, connection.begin():
            if corpus_version(connection, query) != fingerprint:
                return False
            ids = [item["chunk_id"] for item in cited]
            current = {row["chunk_id"]: dict(row) for row in connection.execute(
                base_query(query).where(chunks.c.id.in_(ids))).mappings()}
            fields = ("version_id", "version", "ordinal", "document_id", "source_url", "source_key", "heading", "page", "license",
                      "filename", "observed_at", "content_hash", "service_name", "document_type", "text")
            return all(item["chunk_id"] in current and all(current[item["chunk_id"]][key] == item[key]
                       for key in fields) for item in cited)
