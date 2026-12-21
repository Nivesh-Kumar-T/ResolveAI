"use client";
import { useEffect, useMemo, useState, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { Background, Controls, ReactFlow, MarkerType, Position, type Node, type Edge } from "@xyflow/react";
import { useDashboard } from "@/components/dashboard-shell";
import { Badge, Empty, ErrorState, fmt, Heading, label, Loading, Panel, pct, Range, Refresh, stamp } from "@/components/dashboard-ui";
import { query, useResource } from "@/lib/client";
import type { Graph, Incident, Overview } from "@/lib/contracts";

function TopologyPage(){
  const params=useSearchParams(),{operator}=useDashboard();
  const [incident,setIncident]=useState(params.get("id")??""),[range,setRange]=useState(60),[selected,setSelected]=useState("");
  const incidents=useResource<Incident[]>("incidents?limit=100",operator);
  const graph=useResource<Graph>(incident?"incidents/"+incident+"/topology":query("dashboard/topology",{minutes:range}),operator,15000);
  const health=useResource<Overview>(query("dashboard/overview",{minutes:range}),operator,15000);
  const strongest=graph.data?.candidates[0];
  const [mobile,setMobile]=useState(false);
  useEffect(()=>{const media=window.matchMedia("(max-width: 760px)");const sync=()=>setMobile(media.matches);sync();media.addEventListener("change",sync);return()=>media.removeEventListener("change",sync);},[]);
  const {nodes,edges}=useMemo(()=>{
    const data=graph.data;
    if(!data)return {nodes:[],edges:[]};
    const depth=new Map(data.nodes.map(n=>[n.service,0]));
    // Bounded passes allow cycles without an unbounded graph traversal.
    for(let pass=0;pass<data.nodes.length-1;pass++)for(const e of data.edges)
      if(e.caller!==e.callee)depth.set(e.callee,Math.min(data.nodes.length-1,Math.max(depth.get(e.callee)??0,(depth.get(e.caller)??0)+1)));
    const counts=new Map<number,number>();
    const nodes:Node[]=data.nodes.map(n=>{
      const d=depth.get(n.service)??0,index=counts.get(d)??0;counts.set(d,index+1);
      const probable=strongest?.service===n.service&&strongest.cause!=="unknown";
      const healthStatus=health.data?.services.find(s=>s.service_name===n.service)?.health??"unknown";
      return {id:n.service,position:mobile?{x:index*230,y:d*150}:{x:d*285,y:index*145},sourcePosition:mobile?Position.Bottom:Position.Right,targetPosition:mobile?Position.Top:Position.Left,
        data:{label:<div className="text-left"><div className="flex justify-between gap-2 items-center"><strong>{n.service}</strong><Badge value={healthStatus}/></div><div className="text-xs muted mt-2">{n.request_count} requests · {pct(n.error_rate)} errors</div>{probable&&<div className="text-xs mt-1" style={{color:"var(--danger)"}}>Probable root cause</div>}</div>},
        style:{width:188,background:"var(--card)",color:"var(--foreground)",border:probable?"2px solid var(--danger)":"1px solid var(--border)",borderRadius:8,padding:12,boxShadow:"var(--shadow)"}};
    });
    const edges:Edge[]=data.edges.map(e=>({id:e.caller+"-"+e.callee,source:e.caller,target:e.callee,
      label:fmt(e.mean_latency_ms)+" ms",type:"smoothstep",animated:false,markerEnd:{type:MarkerType.ArrowClosed,color:e.errors?"#d65a64":"#71879c"},
      style:{stroke:e.errors?"#d65a64":"#71879c",strokeWidth:e.errors?2.5:1.5},labelStyle:{fill:"var(--foreground)",fontSize:11},labelBgStyle:{fill:"var(--card)"}}));
    return {nodes,edges};
  },[graph.data,health.data,strongest,mobile]);
  const detail=graph.data?.nodes.find(n=>n.service===selected);
  return <div className="space-y-4"><Heading title="Service topology" description="Observed caller-to-callee dependencies from distributed traces."><span className="data-tag">Actual traces</span><Range value={range} onChange={setRange}/><Refresh onClick={()=>{graph.refresh();health.refresh()}}/></Heading>
    <div className="panel panel-body flex items-end flex-wrap gap-3"><label className="field flex-1 min-w-48">Graph scope<select aria-label="Graph scope" value={incident} onChange={e=>{setIncident(e.target.value);setSelected("")}}><option value="">Recent telemetry window</option>{incident&&!incidents.data?.some(i=>i.id===incident)&&<option value={incident}>{incident}</option>}{incidents.data?.map(i=><option key={i.id} value={i.id}>{i.group_key} · {i.id.slice(0,8)} · {label(i.lifecycle_state)}</option>)}</select></label></div>
    {graph.error&&<ErrorState error={graph.error} retry={graph.refresh}/>}
    {graph.loading&&<Loading/>}
    {graph.data&&<>
      <div className="chart-grid"><Panel title="Dependency graph" action={<span className="data-tag">{graph.data.edges.length} observed edges</span>}>
        {graph.data.nodes.some(n=>n.request_count>0)||graph.data.edges.length>0?<div className="h-[460px] sm:h-[410px] bg-background"><ReactFlow key={incident+"-"+range+"-"+nodes.length+"-"+edges.length+"-"+mobile} nodes={nodes} edges={edges} nodesDraggable={false} nodesConnectable={false}
          fitView fitViewOptions={{padding:.25,maxZoom:mobile ? .85 : .78}} minZoom={.2} maxZoom={2} onNodeClick={(_,node)=>setSelected(node.id)} proOptions={{hideAttribution:false}}><Background color="var(--border)"/><Controls showInteractive={false}/></ReactFlow></div>:<Empty title="No observed service dependencies" detail="Generate or ingest distributed trace records."/>}
        <div className="flex flex-wrap gap-4 p-3 text-xs muted border-t border-border"><span><span style={{color:"var(--danger)"}}>●</span> Failed dependency / probable cause</span><span>Arrow: request direction</span><span>Click a service for details</span></div>
      </Panel><Panel title="Probable root causes"><div className="panel-body space-y-4">{graph.data.candidates.length?graph.data.candidates.map((c,i)=><div key={c.service} className="border border-border rounded-md p-3"><div className="flex justify-between"><strong>#{i+1} {c.service}</strong><span className="font-semibold">{fmt(c.score,3)}</span></div><div className="text-sm muted mt-1">{label(c.cause)}</div><div className="h-1.5 rounded-full bg-muted mt-3"><div className="h-full rounded-full bg-primary" style={{width:pct(c.score)}}/></div><div className="text-xs muted mt-2">{Object.entries(c.components).map(([k,v])=>label(k)+": "+fmt(v,2)).join(" · ")}</div></div>):<Empty title="No root cause candidates"/>}{detail&&<div className="border-t border-border pt-3 space-y-1"><strong>{detail.service}</strong><p className="text-sm muted">{detail.request_count} requests · {pct(detail.error_rate)} errors</p><p className="text-sm muted">First anomaly {stamp(detail.first_anomaly)}</p></div>}</div></Panel></div>
      <Panel title="Observed dependencies">{graph.data.edges.length?<div className="table-scroll"><table><thead><tr><th>Caller</th><th>Callee</th><th>Requests</th><th>Mean latency</th><th>Errors</th><th>Propagated errors</th></tr></thead><tbody>{graph.data.edges.map(e=><tr key={e.caller+e.callee}><td>{e.caller}</td><td>{e.callee}</td><td>{e.request_count}</td><td>{fmt(e.mean_latency_ms)} ms</td><td>{e.errors}</td><td>{e.propagated_errors}</td></tr>)}</tbody></table></div>:<Empty/>}</Panel>
      <Panel title="Telemetry limitations"><ul className="panel-body list-disc pl-9 text-sm muted space-y-1">{graph.data.limitations.map(x=><li key={x}>{x}</li>)}{Object.entries(graph.data.missing).map(([k,v])=><li key={k}>{label(k)}: {v}</li>)}</ul></Panel>
    </>}
  </div>;
}
export default function Page(){return <Suspense fallback={<Loading/>}><TopologyPage/></Suspense>}
