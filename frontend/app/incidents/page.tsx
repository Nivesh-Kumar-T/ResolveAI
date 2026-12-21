"use client";
import { useEffect, useRef, useState, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { FileDown, Play, ExternalLink } from "lucide-react";
import { useDashboard } from "@/components/dashboard-shell";
import { Badge, Empty, ErrorState, fmt, Heading, label, Loading, Panel, Refresh, stamp } from "@/components/dashboard-ui";
import { Button } from "@/components/ui/button";
import { json, post, query, request, stream, useResource } from "@/lib/client";
import type { Audit, Checkpoint, Evidence, Hypothesis, Incident, Investigation, Report, Version } from "@/lib/contracts";

function EvidenceViewer({ evidence, operator, incidentId }: {evidence:Evidence|null;operator:string;incidentId:string}) {
  const path=evidence?({log:"telemetry/logs/",metric:"telemetry/metrics/",trace:"telemetry/traces/",runbook:"rag/chunks/",historical_incident:"rag/chunks/"} as Record<string,string>)[evidence.source]:null;
  const source=useResource<Record<string,unknown>>(path&&evidence?path+encodeURIComponent(evidence.source_id):null,operator);
  const url=typeof source.data?.source_url==="string"&&/^https?:\/\//i.test(source.data.source_url)?source.data.source_url:null;
  return <Panel title="Evidence viewer">{!evidence?<Empty title="Select an evidence citation" detail="Inspect its persisted source and supporting excerpt."/>:
    <div className="panel-body space-y-3"><div className="flex flex-wrap gap-2"><Badge value={evidence.source}/><strong>{evidence.service}</strong><span className="text-xs muted">{stamp(evidence.timestamp)}</span></div>
      <p className="mono muted">{evidence.source_id}</p>{evidence.text&&<p className="whitespace-pre-wrap text-sm">{evidence.text}</p>}
      {source.loading&&<Loading/>}{source.error&&<ErrorState error={source.error}/>}
      {source.data&&<><pre className="mono p-3 bg-muted rounded-md max-h-80 overflow-auto whitespace-pre-wrap">{JSON.stringify(source.data,null,2)}</pre>{url&&<a href={url} target="_blank" rel="noreferrer" className="text-primary inline-flex gap-1 text-sm">Open source <ExternalLink size={14}/></a>}</>}
      {evidence.source==="topology"&&<Link className="text-primary text-sm" href={"/topology?id="+incidentId}>Inspect dependency graph →</Link>}
    </div>}</Panel>;
}
function Events({ id, status, operator }: {id:string|null;status:string|undefined;operator:string}){
  const [events,setEvents]=useState<Checkpoint[]>([]),[error,setError]=useState("");
  const scroll=useRef<HTMLDivElement>(null);
  useEffect(()=>{if(scroll.current&&["queued","running"].includes(status??""))scroll.current.scrollTop=scroll.current.scrollHeight;},[events.length,status]);
  useEffect(()=>{
    setEvents([]);setError("");
    if(!id)return;
    const controller=new AbortController();
    let cursor=-1,done=false;
    async function connect(){
      while(!controller.signal.aborted&&!done){
        try{
          await stream(query("investigations/"+id+"/events",{after:cursor}),operator,{signal:controller.signal},(event,data)=>{
            if(event!=="checkpoint")return;
            const row=data as Checkpoint;cursor=Math.max(cursor,row.sequence);
            setEvents(prev=>prev.some(e=>e.sequence===row.sequence)?prev:[...prev,row].slice(-100));
            if(["completed","cancelled"].includes(row.status))done=true;
          });
          if(["completed","cancelled","interrupted"].includes(status??""))done=true;
        }catch(e){if(!controller.signal.aborted)setError(e instanceof Error?e.message:"Stream disconnected");done=true;}
        if(!done&&!controller.signal.aborted)await new Promise(r=>setTimeout(r,800));
      }
    }
    void connect();
    return ()=>controller.abort();
  },[id,operator,status==="queued"||status==="running"]);
  return <Panel title="Investigation timeline" action={<Badge value={status??"pending"}/>}>
    {error&&<ErrorState error={error}/>}
    {events.length?<div ref={scroll} className="panel-body max-h-96 overflow-auto"><ol className="space-y-4 border-l border-border ml-2">{events.map(e=><li key={e.sequence} className="relative pl-4"><span className="absolute size-2 rounded-full bg-primary -left-1 top-1.5"/><div className="flex gap-2 items-center flex-wrap"><strong className="text-sm">{label(e.event)}</strong><time className="text-xs muted">{stamp(e.timestamp)}</time></div><p className="text-sm muted mt-1">{e.summary}</p></li>)}</ol></div>:<Empty title={id?"Waiting for investigation events":"Investigation not started"} detail="Checkpoint events stream from the backend."/>}
  </Panel>;
}

function InvestigationPage(){
  const params=useSearchParams();
  const {operator,reviewer,readOnly,openCredentials}=useDashboard();
  const [selected,setSelected]=useState(params.get("id")??"");
  const list=useResource<Incident[]>("incidents?limit=100",operator,10000);
  useEffect(()=>{if(params.get("id"))setSelected(params.get("id")!);},[params]);
  const id=selected||list.data?.[0]?.id||"";
  const incident=useResource<Incident>(id?"incidents/"+id:null,operator,5000);
  const investigation=useResource<Investigation>(id?"incidents/"+id+"/investigations":null,operator,3000);
  const report=useResource<Report>(id&&reviewer?"incidents/"+id+"/report":null,reviewer,5000);
  const audit=useResource<Audit>(id&&reviewer?"incidents/"+id+"/audit":null,reviewer,10000);
  const history=useResource<Version>(report.data?.history_job_id?"document-jobs/"+report.data.history_job_id:null,operator,4000);
  const [rationale,setRationale]=useState(""),[busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[failure,setFailure]=useState(""),[selectedEvidence,setSelectedEvidence]=useState<Evidence|null>(null);
  const [cause,setCause]=useState("unknown"),[service,setService]=useState("payment");
  useEffect(()=>{setSelectedEvidence(null);setNotice("");setFailure("");setRationale("");},[id]);
  const current=incident.data;
  const inv=investigation.data;
  const full=report.data;
  const diagnosis=full?.diagnosis??inv?.state.diagnosis;
  const hypotheses:Hypothesis[]=full?.ranked_probable_root_causes??inv?.state.hypotheses??[];
  const citations=full?.evidence_citations??inv?.state.collected_evidence??[];
  const evidenceById=new Map([...(inv?.state.collected_evidence??[]),...(full?.supporting_evidence??[])].map(e=>[e.id,e]));
  function show(identifier:string){const e=evidenceById.get(identifier)??citations.find(c=>c.id===identifier);if(e)setSelectedEvidence(e);}
  function refresh(){list.refresh();incident.refresh();investigation.refresh();report.refresh();audit.refresh();history.refresh();}
  async function action(path:string,token:string,body?:unknown){
    setBusy(true);setFailure("");setNotice("");
    try{await json(path,token,body===undefined?{method:"POST"}:post(body));setNotice("Operation recorded.");refresh();}
    catch(e){setFailure(e instanceof Error?e.message:"Operation failed.");refresh();}
    finally{setBusy(false);}
  }
  async function review(actionName:string,extra:Record<string,unknown>={}){
    if(!full||rationale.trim().length<3)return;
    await action("incidents/"+id+"/reviews",reviewer,{action:actionName,expected_version:full.review_version,rationale,...extra});
  }
  async function download(format:"json"|"markdown"){
    try{const result=await request(query("incidents/"+id+"/report/export",{format}),reviewer);const url=URL.createObjectURL(await result.blob());const link=document.createElement("a");link.href=url;link.download="incident-"+id+(format==="json"?".json":".md");link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
    catch(e){setFailure(e instanceof Error?e.message:"Export failed");}
  }
  const state=full?.lifecycle_state??current?.lifecycle_state;
  const pending=full?.suggested_remediation.find(r=>r.status==="pending");
  const reviewable=state==="REVIEW_REQUIRED"||state==="ACKNOWLEDGED";
  const canReview=!readOnly&&!!full&&!busy&&rationale.trim().length>=3;
  return <div className="space-y-4"><Heading title="Incident investigation" description="Review detector incidents, streamed evidence and human decisions."><Refresh onClick={refresh}/></Heading>
    {list.error&&<ErrorState error={list.error} retry={list.refresh}/>}
    <div className="panel panel-body flex flex-wrap items-end gap-4"><label className="field flex-1 min-w-48">Incident<select aria-label="Incident" value={id} onChange={e=>setSelected(e.target.value)}><option value="">Select an incident</option>{id&&!list.data?.some(i=>i.id===id)&&<option value={id}>{id}</option>}{list.data?.map(i=><option key={i.id} value={i.id}>{i.group_key} · {i.id.slice(0,8)} · {label(i.lifecycle_state)}</option>)}</select></label>
      {id&&<Link className="text-primary text-sm font-semibold" href={"/topology?id="+id}>Open topology →</Link>}</div>
    {!id&&!list.loading&&<Panel title="Incidents"><Empty title="No incident records available" detail="Run local demo traffic or ingest telemetry and run anomaly detection."/></Panel>}
    {incident.loading&&<Loading/>}{incident.error&&<ErrorState error={incident.error} retry={incident.refresh}/>}
    {current&&<div className="panel panel-body flex flex-wrap justify-between items-center gap-3"><div><div className="flex gap-2 items-center"><h2 className="font-semibold text-lg">{current.group_key}</h2><Badge value={state??current.lifecycle_state}/>{full&&<Badge value={full.severity}/>}</div><div className="text-sm muted mt-1">{current.affected_services.join(" · ")} · {current.anomaly_count} anomalous windows · {stamp(current.first_seen_at)}</div><div className="mono muted">{id}</div></div>
      {!readOnly&&(!inv||inv.status==="interrupted")&&<Button disabled={busy||state==="CLOSED"||state==="RESOLVED"||investigation.loading} onClick={()=>action(inv?"investigations/"+inv.id+"/resume":"incidents/"+id+"/investigations",operator)}><Play size={15}/>{inv?"Resume investigation":"Start investigation"}</Button>}
      {!readOnly&&inv&&["queued","running"].includes(inv.status)&&<Button variant="outline" disabled={busy} onClick={()=>action("investigations/"+inv.id+"/cancel",operator)}>Cancel investigation</Button>}</div>}
    {failure&&<ErrorState error={failure}/>} {notice&&<p role="status" className="status status-positive">{notice}</p>}
    {investigation.error&&investigation.status!==404&&<ErrorState error={investigation.error} retry={investigation.refresh}/>}
    {id&&<>
      <div className="chart-grid">
        <Panel title="Diagnosis" action={<Badge value={full?.verification_status??inv?.state.verification_status??"pending"}/>}>
          <div className="panel-body space-y-3"><div className="text-xl font-semibold">{diagnosis?.service?diagnosis.service+" · "+label(diagnosis.cause):"Awaiting verified diagnosis"}</div><p className="text-sm">{full?.summary??diagnosis?.summary??"Start an investigation to collect evidence."}</p>
          {inv&&<div className="text-xs muted">Provider: {inv.state.provider==="offline"?"Deterministic offline mode":inv.state.provider}</div>}
          {full&&<div className="text-sm"><strong>Observed impact</strong><div className="muted mt-1">{String(full.observed_impact.anomaly_windows??"—")} anomalous windows · {String(full.observed_impact.sampled_error_requests??"—")} sampled error requests</div></div>}
          {(full?.limitations??diagnosis?.limitations??[]).map((x,i)=><p key={i} className="text-xs muted">{x}</p>)}</div>
        </Panel>
        <Events id={inv?.id??null} status={inv?.status} operator={operator}/>
      </div>
      {full&&<Panel title="Incident timeline"><div className="table-scroll"><table><thead><tr><th>Time</th><th>Event</th><th>Observation</th></tr></thead><tbody>{full.timeline.filter(e=>e.audit_id||["first_anomaly","last_anomaly","detector_inactive"].includes(e.event)).map((e,i)=><tr key={i}><td>{stamp(e.timestamp)}</td><td>{label(e.event)}</td><td>{e.summary}</td></tr>)}</tbody></table></div></Panel>}
      <Panel title="Ranked probable root causes">
        {hypotheses.length?<div className="table-scroll"><table><thead><tr><th>Service</th><th>Cause</th><th>Score</th><th>Supporting citations</th></tr></thead><tbody>{hypotheses.map(h=><tr key={h.id}><td><strong>{h.service}</strong></td><td>{label(h.cause)}</td><td>{fmt(h.score)}</td><td><div className="flex flex-wrap gap-1">{h.support.map((s,i)=><button className="data-tag text-primary" key={s} onClick={()=>show(s)}>Evidence {i+1}</button>)}</div></td></tr>)}</tbody></table></div>:<Empty title="No ranked hypotheses" detail="The agent needs sufficient operational observations."/>}
      </Panel>
      <div className="chart-grid"><Panel title="Collected evidence" action={<span className="data-tag">{citations.length} citations</span>}>
        {citations.length?<div className="max-h-96 overflow-auto divide-y divide-border">{citations.map(e=><button className="p-3 block w-full text-left hover:bg-muted" key={e.id} onClick={()=>show(e.id)}><div className="flex gap-2 items-center"><Badge value={e.source}/><strong>{e.service}</strong><span className="text-xs muted">{stamp(e.timestamp)}</span></div><div className="text-xs muted truncate mt-1">{e.text??e.source_id}</div></button>)}</div>:<Empty title="No collected evidence"/>}
      </Panel><EvidenceViewer evidence={selectedEvidence} operator={operator} incidentId={id}/></div>
      {full&&<Panel title="Contradictory and missing evidence"><div className="panel-body space-y-3">
        {full.contradictory_evidence.map((e,i)=><div key={i} className="border border-border rounded-md p-3 text-sm whitespace-pre-wrap">{String(e.signal??e.text??"Conflicting observation")}{typeof e.topology_evidence_id==="string"&&<button className="text-primary ml-2" onClick={()=>show(String(e.topology_evidence_id))}>View evidence</button>}</div>)}
        {full.missing_evidence.map((e,i)=><p key={i} className="muted text-sm">{e}</p>)}{!full.contradictory_evidence.length&&!full.missing_evidence.length&&<p className="muted">No contradictions or missing evidence recorded in this report.</p>}
        {full.unresolved_questions.map((e,i)=><p key={i} className="text-sm">{e}</p>)}
      </div></Panel>}
      <Panel title="Human review and remediation" action={full?<div className="flex gap-2"><Button variant="outline" onClick={()=>download("json")}><FileDown size={15}/>JSON</Button><Button variant="outline" onClick={()=>download("markdown")}><FileDown size={15}/>Markdown</Button></div>:null}>
        {!reviewer?<div className="panel-body"><p className="text-sm muted mb-3">A named reviewer credential is required to open the report and record decisions.</p><Button variant="outline" onClick={openCredentials}>Enter reviewer credential</Button></div>:report.loading?<Loading/>:report.error?<ErrorState error={report.error} retry={report.refresh}/>:full&&<div className="panel-body space-y-4">
          <ul className="text-sm list-disc pl-5 space-y-1">{full.recommended_diagnostic_steps.map(s=><li key={s}>{s}</li>)}</ul>
          {full.suggested_remediation.map(rec=><div key={rec.id} className="border border-border rounded-md p-4 space-y-2"><div className="flex justify-between gap-2"><strong>Suggested remediation</strong><Badge value={rec.status}/></div><p>{rec.suggested_remediation}</p><p className="text-xs muted">Manual operator action · Review records a decision only.</p>{rec.reviewer&&<p className="text-xs muted">Reviewer {rec.reviewer}</p>}</div>)}
          {!readOnly&&<><label className="field">Review rationale<textarea value={rationale} onChange={e=>setRationale(e.target.value)} maxLength={2000} rows={3} placeholder="Explain the evidence and your decision"/></label>
          <div className="flex flex-wrap gap-2">
            {reviewable&&pending&&<><Button disabled={!canReview} onClick={()=>review("approve",{recommendation_id:pending.id})}>Approve recommendation</Button><Button variant="outline" disabled={!canReview} onClick={()=>review("reject",{recommendation_id:pending.id})}>Reject</Button></>}
            {reviewable&&<Button variant="outline" disabled={!canReview} onClick={()=>review("request_more_evidence")}>Request more evidence</Button>}
            {(state==="DETECTED"||state==="REVIEW_REQUIRED")&&<Button variant="outline" disabled={!canReview} onClick={()=>review("acknowledge")}>Acknowledge</Button>}
            {state==="ACKNOWLEDGED"&&<Button disabled={!canReview} onClick={()=>review("resolve")}>Mark resolved</Button>}
            {state==="RESOLVED"&&<Button variant="outline" disabled={!canReview} onClick={()=>review("close")}>Close incident</Button>}
            {(state==="RESOLVED"||state==="CLOSED")&&<Button variant="outline" disabled={!canReview} onClick={()=>action("incidents/"+id+"/history-index",reviewer,{expected_version:full.review_version,rationale})}>Index reviewed history</Button>}
          </div>
          {reviewable&&<div className="flex items-end gap-3 flex-wrap border-t border-border pt-3"><label className="field">Correct diagnosis<select aria-label="Correct diagnosis" value={cause} onChange={e=>setCause(e.target.value)}>{["unknown","database_connection","downstream_timeout","invalid_downstream_response","service_unavailable","high_latency"].map(x=><option key={x} value={x}>{label(x)}</option>)}</select></label>{cause!=="unknown"&&<label className="field">Service<select aria-label="Service" value={service} onChange={e=>setService(e.target.value)}>{[...new Set([...full.affected_services,"gateway","order","payment"])].map(x=><option key={x}>{x}</option>)}</select></label>}<Button variant="outline" disabled={!canReview} onClick={()=>review("correct_diagnosis",{correction:{cause,service:cause==="unknown"?null:service,evidence_ids:selectedEvidence?[selectedEvidence.id]:[]}})}>Save correction</Button></div>}</>}
          {history.data&&<p className="text-sm">Historical indexing <Badge value={history.data.status}/></p>}
        </div>}
      </Panel>
      {audit.data&&<Panel title="Audit history"><div className="table-scroll"><table><thead><tr><th>Time</th><th>Actor</th><th>Decision</th><th>State</th></tr></thead><tbody>{audit.data.items.map(e=><tr key={e.id}><td>{stamp(e.timestamp)}</td><td>{e.actor}</td><td>{label(e.action)}<div className="text-xs muted max-w-lg whitespace-pre-wrap">{typeof e.details.rationale==="string"?e.details.rationale:""}</div></td><td><Badge value={e.to_state}/></td></tr>)}</tbody></table></div></Panel>}
    </>}
  </div>;
}
export default function Page(){return <Suspense fallback={<Loading/>}><InvestigationPage/></Suspense>}
