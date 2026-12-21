"use client";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Empty, ErrorState, fmt, Heading, label, Loading, Panel, pct, Refresh } from "@/components/dashboard-ui";
import { useResource } from "@/lib/client";
import type { Evaluation } from "@/lib/contracts";
import { BenchmarkResults } from "@/components/benchmark-results";

export default function EvaluationPage(){
  const {data,error,loading,refresh}=useResource<Evaluation>("/api/evaluation");
  const ml=data?.ml.rows??[],retrieval=data?.retrieval.rows??[];
  return <div className="space-y-4"><Heading title="Model evaluation" description="Measured, saved benchmark results from the local evaluation pipelines."><span className="data-tag">Saved benchmark results</span><Refresh onClick={refresh}/></Heading>
    {error&&<ErrorState error={error} retry={refresh}/>} {loading&&<Loading/>}
    {data&&<BenchmarkResults runs={data.benchmarks}/>}
    <Panel title="Anomaly detection · held-out test" action={<span className="data-tag">{data?.ml.version??"No local artifact"}</span>}>
      {ml.length?<><div className="h-64 p-3"><ResponsiveContainer width="100%" height="100%"><BarChart data={ml.map(row=>({...row,method:label(row.method)}))}><CartesianGrid stroke="var(--border)" vertical={false}/><XAxis dataKey="method" tick={{fill:"var(--muted-foreground)",fontSize:11}} tickLine={false}/><YAxis domain={[0,1]} tick={{fill:"var(--muted-foreground)",fontSize:11}} tickFormatter={v=>pct(v)}/><Tooltip formatter={v=>typeof v==="number"?pct(v):String(v)}/><Legend/><Bar dataKey="precision" fill="#159c9a" isAnimationActive={false}/><Bar dataKey="recall" fill="#5287d4" isAnimationActive={false}/><Bar dataKey="f1" fill="#d88b39" isAnimationActive={false}/></BarChart></ResponsiveContainer></div>
        <div className="table-scroll"><table><thead><tr><th>Detector</th><th>Precision</th><th>Recall</th><th>F1</th><th>PR-AUC</th><th>Incident F1</th><th>False alerts/hour</th><th>Detection delay</th><th>Windows</th></tr></thead><tbody>{ml.map(x=><tr key={x.method}><td><strong>{label(x.method)}</strong></td><td>{pct(x.precision)}</td><td>{pct(x.recall)}</td><td>{pct(x.f1)}</td><td>{pct(x.pr_auc)}</td><td>{pct(x.incident_f1)}</td><td>{fmt(x.false_alerts_per_hour)}</td><td>{x.detection_delay_seconds==null?"—":fmt(x.detection_delay_seconds,2)+" s"}</td><td>{fmt(x.windows,0)}</td></tr>)}</tbody></table></div></>:!loading&&<Empty title="No saved ML evaluation" detail="Run the automated ML training pipeline to publish actual results."/>}
    </Panel>
    <Panel title="Retrieval comparison" action={<span className="data-tag">K = {data?.retrieval.top_k??"—"}</span>}>
      {data?.retrieval.label_status&&<p className="panel-body text-xs muted">Relevance labels: {data.retrieval.label_status}</p>}
      {retrieval.length?<div className="table-scroll"><table><thead><tr><th>Strategy</th><th>Questions</th><th>Recall@K</th><th>MRR</th><th>nDCG</th><th>Mean latency</th><th>p95</th><th>CPU cost</th><th>Peak memory</th><th>USD cost</th></tr></thead><tbody>{retrieval.map(r=><tr key={r.strategy}><td><strong>{r.strategy?.toUpperCase()}</strong></td><td>{fmt(r.questions,0)}</td><td>{pct(r.recall_at_k)}</td><td>{fmt(r.mrr_at_k,3)}</td><td>{fmt(r.ndcg_at_k,3)}</td><td>{fmt(r.latency_ms)} ms</td><td>{fmt(r.p95_ms)} ms</td><td>{fmt(r.cpu_seconds)} s</td><td>{fmt(r.memory_mib)} MiB</td><td>{r.cost===null?"Not recorded":"$"+fmt(r.cost,4)}</td></tr>)}</tbody></table></div>:!loading&&<Empty title="No retrieval benchmark" detail="Run the retrieval evaluation command to populate results."/>}
    </Panel>
    {data?.topology.map(run=><Panel key={run.filename} title="Diagnosis accuracy and ablation" action={<span className="data-tag">{run.model??run.provider??"Saved run"}</span>}><div className="panel-body text-xs muted">{run.filename} · Dataset {run.dataset??"—"} · {run.provider}</div>
      <div className="h-64 p-3"><ResponsiveContainer width="100%" height="100%"><BarChart data={run.rows.map(r=>({...r,method:label(r.method)}))}><CartesianGrid stroke="var(--border)" vertical={false}/><XAxis dataKey="method" tick={{fontSize:10,fill:"var(--muted-foreground)"}} interval={0} angle={-15} height={65} textAnchor="end"/><YAxis domain={[0,1]} tick={{fill:"var(--muted-foreground)",fontSize:11}} tickFormatter={v=>pct(v)}/><Tooltip formatter={v=>typeof v==="number"?pct(v):String(v)}/><Legend/><Bar dataKey="top1" name="Top-1" fill="#159c9a" isAnimationActive={false}/><Bar dataKey="top3" name="Top-3" fill="#5287d4" isAnimationActive={false}/></BarChart></ResponsiveContainer></div>
      <div className="table-scroll"><table><thead><tr><th>Method</th><th>Episodes</th><th>Top-1</th><th>Top-3</th><th>Fault type</th><th>Latency</th><th>USD cost</th></tr></thead><tbody>{run.rows.map(r=><tr key={r.method}><td>{label(r.method)}</td><td>{r.episodes??"—"}</td><td>{pct(r.top1)}</td><td>{pct(r.top3)}</td><td>{pct(r.fault_type_accuracy)}</td><td>{r.latency_ms===null?"Not recorded":fmt(r.latency_ms)+" ms"}</td><td>{r.cost===null?"Not recorded":"$"+fmt(r.cost,4)}</td></tr>)}</tbody></table></div></Panel>)}
    {data&&!data.topology.length&&<Panel title="Diagnosis accuracy and ablation"><Empty title="No saved diagnosis benchmark" detail="Run evaluation.topology to publish actual held-out results."/></Panel>}
    <p className="text-xs muted">Metrics are shown only when present in saved reports. Monetary cost and latency are unavailable where the original benchmark did not record them.</p>
  </div>;
}
