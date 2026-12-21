"use client";
import { useState } from "react";
import Link from "next/link";
import { Activity, AlertTriangle, Clock3, Gauge } from "lucide-react";
import { useDashboard } from "./dashboard-shell";
import { useResource, query } from "@/lib/client";
import type { Overview } from "@/lib/contracts";
import { Badge, Empty, ErrorState, fmt, Heading, IncidentTable, Loading, Panel, pct, Range, Refresh, stamp } from "./dashboard-ui";
import { SeriesChart, SeverityChart } from "./charts";

export function OverviewDashboard() {
  const { operator }=useDashboard();
  const [range,setRange]=useState(60);
  const {data,error,loading,refresh}=useResource<Overview>(query("dashboard/overview",{minutes:range}),operator,15000);
  const cards=data?[
    {label:"Active incidents",value:fmt(data.active_incidents,0),icon:AlertTriangle,detail:"Awaiting resolution"},
    {label:"Observed requests",value:fmt(data.total_requests,0),icon:Activity,detail:data.demo_requests?fmt(data.demo_requests,0)+" local demo requests":"Server spans in range"},
    {label:"Error rate",value:pct(data.error_rate),icon:Gauge,detail:"Failed server spans"},
    {label:"Mean latency",value:data.mean_latency_ms==null?"—":fmt(data.mean_latency_ms)+" ms",icon:Clock3,detail:"Observed response duration"}
  ]:[];
  return <div className="space-y-4">
    <Heading title="Overview" description="Monitor service behavior, telemetry and open incidents."><span className="data-tag">Actual telemetry</span><Range value={range} onChange={setRange}/><Refresh onClick={refresh}/></Heading>
    {error&&<ErrorState error={error} retry={refresh}/>}
    {loading&&!data&&<Loading/>}
    {data&&<>
      <div className="kpi-grid">{cards.map(c=><div key={c.label} className="panel kpi"><div className="flex items-center justify-between"><span className="kpi-label">{c.label}</span><span className="kpi-icon"><c.icon size={18}/></span></div><strong className="kpi-value">{c.value}</strong><span className="text-xs muted">{c.detail}</span></div>)}</div>
      <div className="chart-grid">
        <Panel title="Service latency" action={<span className="text-xs muted">Mean response time</span>}><SeriesChart gapMs={data.bucket_seconds*2000} unit=" ms" points={data.series.map(s=>({timestamp:s.timestamp,series:s.service_name,value:s.mean_latency_ms}))}/></Panel>
        <Panel title="Incident severity" action={<span className="text-xs muted">{data.severity_truncated?"Latest 500":"Selected range"}</span>}><SeverityChart counts={data.severity_distribution}/></Panel>
      </div>
      <div className="chart-grid">
        <Panel title="Service error rate"><SeriesChart gapMs={data.bucket_seconds*2000} unit="%" points={data.series.map(s=>({timestamp:s.timestamp,series:s.service_name,value:s.requests?100*s.errors/s.requests:null}))}/></Panel>
        <Panel title="Service health" action={<span className="text-xs muted">Latest observed gauge</span>}>
          {data.services.length?<div className="divide-y divide-border">{data.services.map(s=><div key={s.service_name} className="flex items-center justify-between gap-3 p-4"><div><strong className="capitalize">{s.service_name}</strong><div className="text-xs muted mt-1">{stamp(s.health_observed_at)}</div></div><div className="text-right"><Badge value={s.health}/><div className="text-xs muted mt-1">{fmt(s.requests,0)} requests</div></div></div>)}</div>:<Empty/>}
          <p className="text-xs muted p-3 border-t border-border">Health is unknown without a measurement in the last two minutes.</p>
        </Panel>
      </div>
      <Panel title="Recent incidents" action={<Link href="/incidents" className="text-sm font-semibold text-primary">View all</Link>}><IncidentTable items={data.recent_incidents}/></Panel>
      <div className="text-xs muted">Last refreshed {stamp(data.end)} · Severity is a heuristic derived from collected evidence.</div>
    </>}
  </div>;
}
