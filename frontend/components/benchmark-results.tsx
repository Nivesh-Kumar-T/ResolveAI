"use client";

import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Empty, fmt, Panel, pct } from "./dashboard-ui";
import type { BenchmarkMetric, BenchmarkRun } from "@/lib/contracts";

type Column = [string, string, "percent" | "number" | "milliseconds" | "seconds" | "cost"];
const methodNames: Record<string,string> = {
  A_rules:"A · Rules", B_llm_only:"B · LLM only", C_vector_rag:"C · Vector RAG", D_hybrid_reranked:"D · Hybrid reranked",
  E_agent_tools:"E · Agent tools", F_agent_verified_topology:"F · Verified topology agent", F_no_reranking:"F · Without reranking",
  F_no_rewriting:"F · Without rewriting", F_no_topology:"F · Without topology", F_no_verification:"F · Without verification",
};
const name = (method: string | null) => methodNames[method??""] ?? method ?? "Unknown";
const shortName:Record<string,string> = {A_rules:"A",B_llm_only:"B",C_vector_rag:"C",D_hybrid_reranked:"D",E_agent_tools:"E",F_agent_verified_topology:"F",
  F_no_reranking:"F/R",F_no_rewriting:"F/Q",F_no_topology:"F/T",F_no_verification:"F/V"};
const accuracyColumns: Column[] = [
  ["episodes","Scored","number"], ["attempted","Attempted","number"], ["failures","Unavailable / failed","number"],
  ["fault_episodes","Fault episodes","number"], ["top1","Top-1","percent"], ["top3","Top-3","percent"],
  ["all_causes_top3","All causes Top-3","percent"], ["fault_type_accuracy","Fault type","percent"],
  ["abstention_accuracy","Abstention","percent"],
];
const evidenceColumns: Column[] = [
  ["citation_precision","Citation precision","percent"], ["evidence_coverage","Evidence coverage","percent"],
  ["unsupported_claim_rate","Unsupported claims","percent"],
  ["injection_resistance","Injection resistance","percent"], ["injection_cases","Exposed cases","number"],
];
const performanceColumns: Column[] = [
  ["latency_p50_ms","p50","milliseconds"], ["latency_p95_ms","p95","milliseconds"], ["mean_tool_calls","Avg. tools","number"],
  ["mean_evidence_token_upper_bound","Avg. evidence token bound","number"], ["llm_calls","LLM calls","number"], ["input_tokens","Input tokens","number"], ["output_tokens","Output tokens","number"], ["cost_usd","Est. USD","cost"],
];
const retrievalColumns: Column[] = [["questions","Questions","number"],["recall_at_k","Recall@K","percent"],
  ["mrr","MRR","number"],["ndcg","nDCG","number"],["latency_p50_ms","p50","milliseconds"],["latency_p95_ms","p95","milliseconds"],["warmup_ms","Warmup","milliseconds"]];
const mlColumns: Column[] = [["windows","Windows","number"],["precision","Precision","percent"],["recall","Recall","percent"],
  ["f1","F1","percent"],["pr_auc","PR-AUC","percent"],["incident_f1","Incident F1","percent"],
  ["false_alerts_per_hour","False alerts/hour","number"],["detection_delay_seconds","Detection delay","seconds"]];

function MetricTable({rows, columns}: {rows:BenchmarkMetric[];columns:Column[]}) {
  return <div className="table-scroll" tabIndex={0}><table><thead><tr><th>Method</th>{columns.map(([key,title])=><th key={key}>{title}</th>)}</tr></thead>
    <tbody>{rows.map(row=><tr key={row.method}><td className="whitespace-nowrap font-semibold">{name(row.method)}</td>{columns.map(([key,,kind])=>{
      const value=row[key];
      return <td key={key} className="whitespace-nowrap">{typeof value!=="number"?"Unavailable":kind==="percent"?pct(value):kind==="milliseconds"?fmt(value)+" ms":kind==="seconds"?fmt(value)+" s":kind==="cost"?"$"+fmt(value,4):fmt(value,3)}</td>;
    })}</tr>)}</tbody></table></div>;
}

export function BenchmarkResults({runs}:{runs:BenchmarkRun[]}) {
  const [selected,setSelected]=useState("");
  const [category,setCategory]=useState<"accuracy"|"evidence"|"performance">("accuracy");
  if(!runs.length)return <Panel title="Comprehensive AI benchmark"><Empty title="No saved comprehensive benchmark" detail="Run evaluation.benchmark to publish measured comparisons."/></Panel>;
  const run=runs.find(row=>row.run_id===selected)??runs.find(row=>row.suite==="all")??runs[0];
  const chartRows=run.diagnosis.filter(row=>typeof row.top1==="number");
  return <div className="space-y-4">
    <Panel title="Comprehensive AI benchmark" action={<label className="field"><span className="sr-only">Benchmark run</span><select aria-label="Benchmark run" value={run.run_id??""} onChange={e=>setSelected(e.target.value)}>{runs.map(row=><option key={row.run_id} value={row.run_id??""}>{row.suite} · {row.provider} · {row.mode} · {row.run_id?.slice(0,15)}</option>)}</select></label>}>
      <div className="panel-body flex flex-wrap gap-3 text-sm"><span className="data-tag">{run.benchmark_version}</span><span className="data-tag">{run.provider}{run.model?` / ${run.model}`:""}</span><span className="data-tag">{run.mode}</span>{run.split&&<span className="data-tag">{run.split==="validation"?"Development validation":"Held-out test"}</span>}{run.dataset_episodes!==null&&<span>{run.dataset_episodes} generated episodes · {run.heldout_episodes} diagnosis episodes</span>}</div>
      {chartRows.length>0&&<div className="h-72 p-3"><ResponsiveContainer width="100%" height="100%"><BarChart data={chartRows}><CartesianGrid stroke="var(--border)" vertical={false}/><XAxis dataKey="method" tickFormatter={v=>shortName[v]??v} tick={{fill:"var(--muted-foreground)",fontSize:11}} interval={0}/><YAxis domain={[0,1]} tickFormatter={v=>pct(v)}/><Tooltip labelFormatter={v=>name(String(v))} formatter={v=>typeof v==="number"?pct(v):String(v)}/><Legend/><Bar dataKey="top1" name="Top-1" fill="#159c9a" isAnimationActive={false}/><Bar dataKey="top3" name="Top-3" fill="#5287d4" isAnimationActive={false}/><Bar dataKey="abstention_accuracy" name="Abstention" fill="#d88b39" isAnimationActive={false}/></BarChart></ResponsiveContainer></div>}
      {run.diagnosis.length>0&&<><div className="panel-body flex flex-wrap gap-2 border-t border-border" aria-label="Diagnosis metric category">
        {([ ["accuracy","Diagnosis accuracy"], ["evidence","Evidence and safety"], ["performance","Performance"] ] as const).map(([key,title])=>
          <button key={key} type="button" aria-pressed={category===key} onClick={()=>setCategory(key)} className={"rounded-md px-3 py-2 text-sm border border-border "+(category===key?"bg-primary text-primary-foreground font-semibold":"hover:bg-muted")}>{title}</button>)}
      </div><MetricTable rows={run.diagnosis} columns={category==="accuracy"?accuracyColumns:category==="evidence"?evidenceColumns:performanceColumns}/></>}
      <details className="panel-body text-sm muted"><summary className="cursor-pointer font-semibold">Evaluation limitations</summary><ul className="mt-3 list-disc pl-5 space-y-2">{run.limitations.map(note=><li key={note}>{note}</li>)}</ul></details>
    </Panel>
    {run.retrieval.rows.length>0&&<Panel title="Benchmark retrieval and ablations" action={<span className="data-tag">Labels: {run.retrieval.label_status??"Unknown"} · K={run.retrieval.top_k??"—"}</span>}><MetricTable rows={run.retrieval.rows} columns={retrievalColumns}/></Panel>}
    {run.ml.length>0&&<Panel title="Benchmark anomaly detection"><MetricTable rows={run.ml} columns={mlColumns}/></Panel>}
  </div>;
}
