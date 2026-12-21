"use client";
import { useState } from "react";
import { Play, RotateCcw, ShieldCheck } from "lucide-react";
import { useDashboard } from "@/components/dashboard-shell";
import { Badge, Empty, ErrorState, Heading, Loading, Panel, Refresh } from "@/components/dashboard-ui";
import { Button } from "@/components/ui/button";
import { json, post, useResource } from "@/lib/client";
type DemoStatus={status:string;scenario:string|null;requests:number|null;receipt:{inserted:number;duplicates:number;rejected:number}|null;message:string};
const scenarios=["database","timeout","latency","outage","invalid","saturation","cascade","error"];
export default function DemoPage(){
  const {demoEnabled,demo,openCredentials}=useDashboard();
  const [mode,setMode]=useState("timeout"),[count,setCount]=useState(8),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const state=useResource<DemoStatus>(demoEnabled&&demo?"/api/demo/status":null,demo,2000);
  async function run(action:string,scenario?:string){setBusy(true);setError("");try{await json("/api/demo/"+action,demo,post(action==="run"?{scenario,requests:count}:{}));state.refresh();}catch(e){setError(e instanceof Error?e.message:"Demo operation failed");}finally{setBusy(false);}}
  if(!demoEnabled)return <><Heading title="Local demo control"/><Panel title="Demo disabled"><Empty title="Local demo controls are disabled" detail="Production and public read-only workspaces cannot trigger testbed scenarios."/></Panel></>;
  return <div className="space-y-4"><Heading title="Local demo control" description="Generate controlled traffic and bounded fault episodes in the isolated testbed."><span className="data-tag">Local demo · actual traffic</span><Refresh onClick={state.refresh}/></Heading>
    <div className="panel panel-body flex items-center gap-3"><ShieldCheck size={24} className="text-primary"/><p className="text-sm">Each scenario automatically attempts recovery and imports real telemetry. Faults expire after a bounded interval.</p></div>
    {!demo?<Panel title="Local demo authorization"><div className="panel-body"><p className="text-sm muted mb-3">Enter the configured local demo credential to operate the private testbed.</p><Button onClick={openCredentials}>Enter demo credential</Button></div></Panel>:<>
      {state.error&&<ErrorState error={state.error} retry={state.refresh}/>}
      {error&&<ErrorState error={error}/>}
      <Panel title="Traffic and scenarios" action={<Badge value={state.data?.status??"pending"}/>}>
        <div className="panel-body grid sm:grid-cols-2 gap-4">
          <div className="border border-border rounded-md p-4 space-y-3"><h3 className="font-semibold">Healthy workload</h3><p className="text-sm muted">Send real checkout requests through gateway, order and payment services.</p><Button disabled={busy||state.data?.status==="running"} onClick={()=>run("run","healthy")}><Play size={16}/>Start healthy traffic</Button></div>
          <div className="border border-border rounded-md p-4 space-y-3"><h3 className="font-semibold">Controlled fault</h3><label className="field">Scenario<select aria-label="Scenario" value={mode} onChange={e=>setMode(e.target.value)}>{scenarios.map(x=><option key={x}>{x}</option>)}</select></label><label className="field">Requests per phase<input type="number" min={4} max={12} value={count} onChange={e=>setCount(+e.target.value)}/></label><Button disabled={busy||state.data?.status==="running"||count<4||count>12} onClick={()=>run("run",mode)}><Play size={16}/>Trigger scenario</Button></div>
          <div className="border border-border rounded-md p-4 sm:col-span-2 flex items-center justify-between gap-3"><div><h3 className="font-semibold">Recover testbed services</h3><p className="text-sm muted">Cancel an active demo and clear supported controlled faults.</p></div><Button variant="outline" disabled={busy} onClick={()=>run("recover")}><RotateCcw size={16}/>Recover services</Button></div>
        </div>
      </Panel>
      <Panel title="Latest demo progress">{state.loading?<Loading/>:state.data?<div className="panel-body space-y-3"><div className="flex gap-3 items-center"><Badge value={state.data.status}/><strong>{state.data.scenario??"No active scenario"}</strong></div><p className="text-sm muted">{state.data.message||"Collecting telemetry…"}</p>{state.data.receipt&&<div className="grid grid-cols-2 sm:grid-cols-4 gap-3">{Object.entries({requests:state.data.requests,...state.data.receipt}).map(([k,v])=><div key={k} className="bg-muted rounded-md p-3"><div className="text-xs capitalize muted">{k}</div><strong className="text-xl">{v??"—"}</strong></div>)}</div>}</div>:<Empty title="No demo status"/>}</Panel>
    </>}
  </div>;
}
