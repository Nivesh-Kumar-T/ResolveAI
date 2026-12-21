"use client";
import { useEffect, useMemo, useState } from "react";
import { Search, ChevronRight } from "lucide-react";
import { useDashboard } from "@/components/dashboard-shell";
import { Badge, Empty, ErrorState, fmt, Heading, Loading, Panel, Range, Refresh, stamp } from "@/components/dashboard-ui";
import { SeriesChart } from "@/components/charts";
import { Button } from "@/components/ui/button";
import { query, useResource } from "@/lib/client";
import type { Anomaly, Log, Metric, Page, Trace } from "@/lib/contracts";

const names=["gateway","order","payment"];
const metricChoices=[
  ["resolveai_interval_mean_latency_seconds","Mean latency (seconds)"],["resolveai_interval_error_rate","Error rate"],
  ["resolveai_interval_requests","Request count"],["resolveai_interval_db_connections_in_use","DB connections in use"],
  ["resolveai_interval_db_connection_errors","DB connection errors"],["resolveai_interval_healthy","Interval service health"],["resolveai_service_healthy","Prometheus service health"],
];
function TraceInspector({ traceId, operator }: {traceId:string;operator:string}) {
  const result=useResource<Page<Trace>>(traceId?query("telemetry/traces",{trace_id:traceId,limit:250}):null,operator);
  const rows=useMemo(()=>[...(result.data?.items??[])].sort((a,b)=>Date.parse(a.timestamp)-Date.parse(b.timestamp)),[result.data]);
  const start=rows.length?Date.parse(rows[0].timestamp):0;
  const end=Math.max(start+1,...rows.map(r=>Date.parse(r.end_timestamp)));
  return <Panel title="Distributed trace" action={traceId&&<span className="data-tag">{traceId.slice(0,12)}</span>}>
    {!traceId?<Empty title="Select a trace" detail="Choose a trace from a log entry or enter its trace ID."/>:result.loading?<Loading/>:result.error?<ErrorState error={result.error} retry={result.refresh}/>:rows.length?<div className="table-scroll"><table><thead><tr><th>Service / operation</th><th>Duration</th><th>Timeline</th><th>Status</th></tr></thead><tbody>
      {rows.map(r=>{const duration=Date.parse(r.end_timestamp)-Date.parse(r.timestamp);return <tr key={r.id}><td><strong>{r.service_name}</strong><div className="text-xs muted">{r.name} · {r.span_kind}</div><div className="mono muted">Span {r.span_id}{r.parent_span_id&&" · parent "+r.parent_span_id}</div></td><td>{fmt(duration)} ms</td><td className="min-w-40"><div className="h-3 bg-muted rounded-sm relative mt-1"><div className="absolute h-3 rounded-sm" style={{left:100*(Date.parse(r.timestamp)-start)/(end-start)+"%",width:Math.max(1,100*duration/(end-start))+"%",background:r.status==="ERROR"?"var(--danger)":"var(--primary)"}}/></div></td><td><Badge value={r.status}/></td></tr>})}
    </tbody></table></div>:<Empty title="Trace unavailable" detail="The trace may be outside telemetry retention."/>}
  </Panel>;
}

export default function MonitoringPage(){
  const {operator}=useDashboard();
  const [range,setRange]=useState(60),[service,setService]=useState(""),[severity,setSeverity]=useState(""),[search,setSearch]=useState(""),[q,setQ]=useState("");
  const [cursors,setCursors]=useState<(string|null)[]>([null]),[traceId,setTraceId]=useState(""),[traceInput,setTraceInput]=useState("");
  const [metric,setMetric]=useState(metricChoices[0][0]);
  const [anchor,setAnchor]=useState(()=>Date.now());
  useEffect(()=>{if(cursors.length!==1)return;const timer=setInterval(()=>setAnchor(Date.now()),60000);return()=>clearInterval(timer);},[cursors.length]);
  const start=useMemo(()=>new Date(anchor-range*60000).toISOString(),[range,anchor]);
  const filters={start,service_name:service||null};
  const logs=useResource<Page<Log>>(query("telemetry/logs",{...filters,q:q||null,severity:severity||null,limit:50,cursor:cursors[cursors.length-1]}),operator,15000);
  const metrics=useResource<Page<Metric>>(query("telemetry/metrics",{...filters,metric_name:metric,limit:250}),operator,15000);
  const anomalies=useResource<Anomaly[]>(query("anomalies",{...filters,limit:250}),operator,15000);
  const reset=()=>{setCursors([null]);setAnchor(Date.now());};
  return <div className="space-y-4"><Heading title="Live monitoring" description="Explore persisted application logs, metric samples and distributed traces."><span className="data-tag">Actual telemetry</span><Range value={range} onChange={v=>{setRange(v);reset()}}/><Refresh onClick={()=>{logs.refresh();metrics.refresh();anomalies.refresh()}}/></Heading>
    <Panel title="Metrics and detected anomalies" action={<span className="data-tag">{anomalies.data?.length??"—"} flagged windows</span>}>
      <div className="panel-body flex flex-wrap items-end gap-3"><label className="field min-w-36">Service<select aria-label="Service" value={service} onChange={e=>{setService(e.target.value);reset()}}><option value="">All services</option>{names.map(n=><option key={n}>{n}</option>)}</select></label>
      <label className="field min-w-48">Metric<select aria-label="Metric" value={metric} onChange={e=>setMetric(e.target.value)}>{metricChoices.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label></div>
      {metrics.error?<ErrorState error={metrics.error} retry={metrics.refresh}/>:metrics.loading?<Loading/>:<SeriesChart points={(metrics.data?.items??[]).map(m=>({timestamp:m.timestamp,series:m.service_name,value:metric==="resolveai_interval_error_rate"?m.metric_value*100:m.metric_value}))} unit={metric==="resolveai_interval_error_rate"?"%":metric==="resolveai_interval_mean_latency_seconds"?" s":""} anomalies={(anomalies.data??[]).map(a=>a.window_end)}/>}
      {anomalies.error&&<ErrorState error={anomalies.error} retry={anomalies.refresh}/>}
      <div className="px-4 pb-3 text-xs muted">Latest 250 metric samples and anomaly windows; dashed red markers indicate detected anomalies.</div>
    </Panel>
    <Panel title="Application logs" action={<span className="data-tag">{logs.data?.items.length??"—"} records</span>}>
      <form className="panel-body flex flex-wrap gap-3 items-end" onSubmit={e=>{e.preventDefault();setQ(search.trim());reset()}}>
        <label className="field flex-1 min-w-48">Search log messages<input value={search} onChange={e=>setSearch(e.target.value)} maxLength={200} placeholder="Search messages"/></label>
        <label className="field min-w-32">Severity<select aria-label="Severity" value={severity} onChange={e=>{setSeverity(e.target.value);reset()}}><option value="">All severities</option>{["TRACE","DEBUG","INFO","WARN","ERROR","FATAL","UNKNOWN"].map(s=><option key={s}>{s}</option>)}</select></label>
        <Button type="submit"><Search size={15}/>Search</Button>
      </form>
      {logs.loading?<Loading/>:logs.error?<ErrorState error={logs.error} retry={logs.refresh}/>:logs.data?.items.length?<div className="table-scroll"><table><thead><tr><th>Timestamp</th><th>Severity</th><th>Service</th><th>Message</th><th>Trace</th></tr></thead>
        <tbody>{logs.data.items.map(row=><tr key={row.id}><td className="whitespace-nowrap muted">{stamp(row.timestamp)}</td><td><Badge value={row.severity}/></td><td>{row.service_name}</td><td><div className="mono max-w-2xl">{row.message}</div>{row.attributes.route!=null&&<div className="text-xs muted mt-1">{String(row.attributes.method??"")} {String(row.attributes.route)} {String(row.attributes.status_code??"")}</div>}{row.attributes.data_origin==="local_demo"&&<span className="data-tag">Local demo</span>}</td><td>{row.trace_id?<button className="text-primary mono hover:underline" onClick={()=>{setTraceId(row.trace_id!);setTraceInput(row.trace_id!);document.getElementById("trace-panel")?.scrollIntoView({behavior:"smooth"})}}>{row.trace_id.slice(0,10)}…</button>:"—"}</td></tr>)}</tbody></table></div>:<Empty title="No matching logs" detail="Try widening the time range or clearing filters."/>}
      <div className="flex justify-end items-center gap-2 p-3 border-t border-border"><Button variant="outline" disabled={cursors.length<=1} onClick={()=>setCursors(c=>c.slice(0,-1))}>Previous</Button><span className="text-xs muted">Page {cursors.length}</span><Button variant="outline" disabled={!logs.data?.next_cursor} onClick={()=>setCursors(c=>[...c,logs.data!.next_cursor])}>Next <ChevronRight size={14}/></Button></div>
    </Panel>
    <div id="trace-panel" className="space-y-3"><form className="panel panel-body flex items-end flex-wrap gap-3" onSubmit={e=>{e.preventDefault();setTraceId(traceInput.trim().toLowerCase())}}><label className="field flex-1 min-w-48">Trace ID<input value={traceInput} onChange={e=>setTraceInput(e.target.value)} placeholder="32-character trace ID" pattern="[a-fA-F0-9]{32}" required/></label><Button type="submit">Inspect trace</Button></form>
      <TraceInspector traceId={traceId} operator={operator}/></div>
  </div>;
}
