import { readFile, readdir, stat } from "node:fs/promises";
import path from "node:path";

export const dynamic = "force-dynamic";

type Obj = Record<string, unknown>;
const obj = (value: unknown): Obj => value && typeof value === "object" && !Array.isArray(value) ? value as Obj : {};
const num = (value: unknown) => typeof value === "number" && Number.isFinite(value) ? value : null;
const str = (value: unknown) => typeof value === "string" ? value : null;
async function read(file: string): Promise<Obj | null> {
  try {
    if ((await stat(file)).size > 8_000_000) return null;
    return obj(JSON.parse(await readFile(file, "utf8")));
  } catch { return null; }
}

export async function GET() {
  const root = process.env.EVALUATION_ROOT;
  const artifacts = root ?? path.resolve(process.cwd(), "../artifacts");
  const reports = root ? path.join(root, "reports") : path.resolve(process.cwd(), "../reports/generated");
  const model = await read(path.join(artifacts, "models/current.json"));
  const trainingRoot = path.join(artifacts, "training");
  const versions = await readdir(trainingRoot).catch(() => [] as string[]);
  const valid = (value: unknown): value is string => typeof value === "string" && /^[a-zA-Z0-9_-]{1,80}$/.test(value);
  const candidates = [...new Set([model?.version, ...versions.sort().reverse()].filter(valid))];
  let ml: Obj | null = null;
  let version: string | null = null;
  for (const candidate of candidates) {
    ml = await read(path.join(/* turbopackIgnore: true */ trainingRoot, candidate, "evaluation_metrics.json"));
    if (ml) { version = candidate; break; }
  }
  const mlRows = Object.entries(obj(ml?.test)).map(([method, value]) => {
    const window = obj(obj(value).window), incident = obj(obj(value).incident);
    return { method, precision: num(window.precision), recall: num(window.recall), f1: num(window.f1),
      pr_auc: num(window.pr_auc_average_precision), windows: num(window.observations),
      false_alerts_per_hour: num(window.false_alerts_per_hour), incident_f1: num(incident.f1),
      detection_delay_seconds: num(incident.median_detection_delay_seconds) };
  });
  const retrieval = await read(path.join(artifacts, "retrieval/generated_evaluation.json"))
    ?? await read(path.join(artifacts, "retrieval/evaluation.json"));
  const retrievalRows = (Array.isArray(retrieval?.results) ? retrieval.results : []).map((value) => {
    const v = obj(value);
    return { strategy: str(v.strategy), questions: num(v.questions), recall_at_k: num(v.recall_at_k),
      mrr_at_k: num(v.mrr_at_k), ndcg_at_k: num(v.ndcg_at_k), latency_ms: num(v.latency_mean_ms),
      p95_ms: num(v.latency_p95_ms), cpu_seconds: num(v.cpu_seconds), memory_mib: num(v.peak_process_rss_mib),
      cost: num(v.cost_usd) };
  });
  const topology = await Promise.all(["topology-quick-final.json", "topology-full-offline.json", "topology.json"].map(async (filename) => {
    const data = await read(path.join(/* turbopackIgnore: true */ reports, filename));
    if (!data) return null;
    return { filename, dataset: str(data.dataset), provider: str(data.provider), model: str(data.provider_model),
      rows: Object.entries(obj(data.scores)).map(([method, value]) => {
        const v = obj(value);
        return { method, episodes: num(v.episodes), top1: num(v.top1), top3: num(v.top3),
          fault_type_accuracy: num(v.fault_type_accuracy), latency_ms: num(v.latency_ms), cost: num(v.cost_usd) };
      }) };
  }));
  return Response.json({ ml: { version, rows: mlRows }, retrieval: { top_k: num(retrieval?.top_k), label_status: str(obj(retrieval?.benchmark).label_status),
    rows: retrievalRows }, topology: topology.filter(Boolean) }, { headers: { "Cache-Control": "no-store" } });
}
