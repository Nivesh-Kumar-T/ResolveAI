"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { MessageSquare, Send, Trash2, Bot, ExternalLink } from "lucide-react";
import { useDashboard } from "@/components/dashboard-shell";
import { Badge, Empty, ErrorState, Heading, Loading, Panel } from "@/components/dashboard-ui";
import { Button } from "@/components/ui/button";
import { post, stream, useResource } from "@/lib/client";
import type { Answer, Chunk } from "@/lib/contracts";

type Chat = { question:string; answer:Answer };
export default function AssistantPage(){
  const {operator}=useDashboard();
  const [history,setHistory]=useState<Chat[]>([]),[hydrated,setHydrated]=useState(false),[question,setQuestion]=useState("");
  const [strategy,setStrategy]=useState("v4"),[service,setService]=useState(""),[kind,setKind]=useState(""),[topK,setTopK]=useState(5),[parents,setParents]=useState(false);
  const [busy,setBusy]=useState(false),[partial,setPartial]=useState(""),[pending,setPending]=useState(""),[error,setError]=useState(""),[citation,setCitation]=useState("");
  const controller=useRef<AbortController|null>(null),end=useRef<HTMLDivElement|null>(null);
  const source=useResource<Chunk>(citation?"rag/chunks/"+citation:null,operator);
  useEffect(()=>{try{const saved=JSON.parse(sessionStorage.getItem("resolveai-chat")??"[]");if(Array.isArray(saved))setHistory(saved.slice(-30));}catch{}setHydrated(true);return ()=>controller.current?.abort();},[]);
  useEffect(()=>{if(hydrated)try{sessionStorage.setItem("resolveai-chat",JSON.stringify(history.slice(-30)));}catch{}},[history,hydrated]);
  useEffect(()=>{if(busy)end.current?.scrollIntoView({block:"nearest"});},[history,partial,busy]);
  async function ask(e:FormEvent){e.preventDefault();const text=question.trim();if(text.length<2||busy)return;
    setBusy(true);setError("");setPartial("");setPending(text);setQuestion("");const active=new AbortController();controller.current=active;
    let completed=false;
    try{await stream("rag/chat/stream",operator,{...post({query:text,strategy,top_k:topK,service_name:service||null,document_type:kind||null,parent_child:parents}),signal:active.signal},
      (event,payload)=>{if(event==="delta")setPartial(p=>p+String((payload as {text:string}).text));if(event==="error")throw new Error(String((payload as {message:string}).message));if(event==="final"){completed=true;setHistory(h=>[...h,{question:text,answer:payload as Answer}].slice(-30));}});
      if(!completed)throw new Error("Stream ended before verification completed.");
    }catch(e){setError(active.signal.aborted?"Request cancelled.":e instanceof Error?e.message:"Request failed.");}
    finally{setBusy(false);setPartial("");setPending("");controller.current=null;}
  }
  return <div className="space-y-4"><Heading title="AI assistant" description="Ask questions about indexed evidence and receive verified citations."><span className="data-tag">Actual provider responses</span><Button variant="outline" disabled={busy||!history.length} onClick={()=>{setHistory([]);sessionStorage.removeItem("resolveai-chat")}}><Trash2 size={15}/>Clear chat</Button></Heading>
    <div className="chart-grid">
      <Panel title="Knowledge conversation" action={<MessageSquare size={17} className="muted"/>}>
        <div className="panel-body space-y-5 max-h-[65vh] min-h-80 overflow-auto">
          {!history.length&&!busy&&<Empty title="Ask ResolveAI" detail="Try: How should I investigate a payment timeout? Answers rely on retrieved evidence."/>}
          {history.map((turn,index)=><div className="space-y-3" key={index}><div className="ml-auto max-w-[85%] bg-muted rounded-lg p-3 text-sm whitespace-pre-wrap">{turn.question}</div>
            <div className="flex items-center gap-2"><Bot size={20} className="text-primary"/><strong>ResolveAI</strong><Badge value={turn.answer.abstained?"insufficient":turn.answer.provider}/><span className="text-xs muted">{turn.answer.provider==="offline"?"Deterministic offline test output":turn.answer.provider}</span></div>
            <p className="text-sm leading-relaxed whitespace-pre-wrap">{turn.answer.answer}</p>
            {turn.answer.citations.map(c=><button type="button" className="block w-full text-left border border-border rounded-md p-3 hover:bg-muted" key={c.chunk_id} onClick={()=>setCitation(c.chunk_id)}>
              <div className="text-primary text-sm font-semibold">{c.filename} · {c.heading??"Source section"} · v{c.version}</div>
              {turn.answer.evidence_excerpts.filter(x=>x.chunk_id===c.chunk_id).map((x,i)=><blockquote key={i} className="border-l-2 border-border pl-3 mt-2 text-sm whitespace-pre-wrap">{x.excerpt}</blockquote>)}</button>)}
            {turn.answer.limitations.map((l,i)=><p key={i} className="text-xs muted">{l}</p>)}</div>)}
          {pending&&<div className="ml-auto max-w-[85%] bg-muted rounded-lg p-3 text-sm">{pending}</div>}
          {busy&&<div role="status" className="text-sm whitespace-pre-wrap text-muted-foreground">{partial||"Retrieving and verifying evidence…"}</div>}
          {error&&<ErrorState error={error}/>}<div ref={end}/>
        </div>
        <form className="panel-body border-t border-border space-y-3" onSubmit={ask}>
          <label className="field">Your question<textarea rows={3} value={question} onChange={e=>setQuestion(e.target.value)} maxLength={1000} placeholder="Ask about an incident, runbook or service…" required/></label>
          <div className="grid sm:grid-cols-2 gap-2"><label className="field">Retrieval strategy<select aria-label="Retrieval strategy" value={strategy} onChange={e=>setStrategy(e.target.value)}><option value="v1">V1 · Vector</option><option value="v2">V2 · Keyword</option><option value="v3">V3 · Hybrid</option><option value="v4">V4 · Reranked hybrid</option></select></label>
          <label className="field">Service scope<input value={service} onChange={e=>setService(e.target.value)} placeholder="All services"/></label>
          <label className="field">Document type<select aria-label="Document type" value={kind} onChange={e=>setKind(e.target.value)}><option value="">All types</option>{["runbook","incident","documentation","other"].map(x=><option key={x}>{x}</option>)}</select></label>
          <label className="field">Top results<input type="number" min={1} max={20} value={topK} onChange={e=>setTopK(+e.target.value)}/></label></div>
          <label className="flex gap-2 items-center text-xs muted"><input type="checkbox" checked={parents} onChange={e=>setParents(e.target.checked)}/>Include neighboring source sections</label>
          <div className="flex items-center justify-between"><span className="text-xs muted">History retained in this browser tab.</span>{busy?<Button variant="outline" onClick={()=>controller.current?.abort()}>Cancel</Button>:<Button type="submit" disabled={question.trim().length<2}><Send size={15}/>Ask</Button>}</div>
        </form>
      </Panel>
      <Panel title="Cited source">{!citation?<Empty title="Select a citation" detail="Inspect the indexed chunk and source metadata."/>:source.loading?<Loading/>:source.error?<ErrorState error={source.error} retry={source.refresh}/>:source.data&&<div className="panel-body space-y-3"><h3 className="font-semibold">{source.data.filename??"Document"} · {source.data.heading??"Section"}</h3><p className="mono muted">{source.data.chunk_id}</p><p className="text-sm whitespace-pre-wrap leading-relaxed">{source.data.text}</p>{source.data.source_url&&/^https?:\/\//i.test(source.data.source_url)&&<a className="text-primary inline-flex gap-1" href={source.data.source_url} target="_blank" rel="noreferrer">Open source <ExternalLink size={15}/></a>}</div>}</Panel>
    </div>
  </div>;
}
