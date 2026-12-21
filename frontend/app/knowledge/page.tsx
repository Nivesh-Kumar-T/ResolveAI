"use client";
import { useEffect, useState, type FormEvent } from "react";
import { Search, Upload, Trash2, FileText } from "lucide-react";
import { useDashboard } from "@/components/dashboard-shell";
import { Badge, Empty, ErrorState, Heading, Loading, Panel, Refresh, stamp, fmt } from "@/components/dashboard-ui";
import { Button } from "@/components/ui/button";
import { json, post, query, useResource } from "@/lib/client";
import type { Chunk, Document, Page, Retrieval, Version } from "@/lib/contracts";

type Preview={items:Chunk[];next_after:number|null;version_id:string|null};
const kinds=["runbook","incident","documentation","other"];
export default function KnowledgePage(){
  const {operator,readOnly}=useDashboard();
  const [filter,setFilter]=useState(""),[kindFilter,setKindFilter]=useState(""),[serviceFilter,setServiceFilter]=useState("");
  const [cursor,setCursor]=useState<string|null>(null),[selected,setSelected]=useState<Document|null>(null),[editing,setEditing]=useState<Document|null>(null);
  const [file,setFile]=useState<File|null>(null),[sourceKey,setSourceKey]=useState(""),[license,setLicense]=useState(""),[service,setService]=useState("shared"),[kind,setKind]=useState("runbook"),[url,setUrl]=useState("");
  const [error,setError]=useState(""),[notice,setNotice]=useState(""),[busy,setBusy]=useState(false),[jobId,setJobId]=useState("");
  const [search,setSearch]=useState(""),[results,setResults]=useState<Retrieval|null>(null),[after,setAfter]=useState(-1);
  const docs=useResource<Page<Document>>(query("documents",{limit:100,after:cursor}),operator,5000);
  const preview=useResource<Preview>(selected?query("documents/"+selected.id+"/chunks",{limit:12,after}):null,operator,5000);
  const history=useResource<Version[]>(selected?"documents/"+selected.id+"/versions":null,operator,5000);
  const job=useResource<Version>(jobId?"document-jobs/"+jobId:null,operator,3000);
  useEffect(()=>{if(job.data?.status==="ready")setNotice("Document indexed successfully.");},[job.data?.status]);
  const entries=(docs.data?.items??[]).filter(d=>(!filter||((d.latest?.filename??"")+" "+d.source_key).toLowerCase().includes(filter.toLowerCase()))&&(!kindFilter||d.latest?.document_type===kindFilter)&&(!serviceFilter||d.latest?.service_name===serviceFilter));
  function choose(d:Document){setSelected(d);setAfter(-1);}
  function edit(d:Document){setEditing(d);setSourceKey(d.source_key);setLicense(d.latest?.license??"");setService(d.latest?.service_name??"shared");setKind(d.latest?.document_type??"runbook");setUrl(d.latest?.source_url??"");setFile(null);}
  function reset(){setEditing(null);setFile(null);setSourceKey("");setLicense("");setKind("runbook");setService("shared");setUrl("");}
  async function upload(e:FormEvent){e.preventDefault();if(!file||!sourceKey.trim()||!license.trim())return;setBusy(true);setError("");setNotice("");
    try{const result=await json<{id:string;document_id:string;status:string}>(query(editing?"documents/"+editing.id:"documents",{source_key:sourceKey.trim(),filename:file.name,license:license.trim(),service_name:service,document_type:kind,source_url:url.trim()||null}),operator,
      {method:editing?"PUT":"POST",headers:{"Content-Type":"application/octet-stream"},body:file});
      setJobId(result.id);setNotice("Document accepted. Indexing runs in the background.");reset();docs.refresh();
    }catch(e){setError(e instanceof Error?e.message:"Upload failed.");}finally{setBusy(false);}
  }
  async function remove(d:Document){if(!window.confirm("Delete this document and all indexed versions?"))return;setBusy(true);setError("");
    try{await json("documents/"+d.id,operator,{method:"DELETE"});if(selected?.id===d.id)setSelected(null);setNotice("Document deleted.");docs.refresh();}catch(e){setError(e instanceof Error?e.message:"Deletion failed.");}finally{setBusy(false);}
  }
  async function retrieve(e:FormEvent){e.preventDefault();setError("");setBusy(true);try{setResults(await json<Retrieval>("rag/retrieve",operator,post({query:search,strategy:"v2",top_k:10,service_name:serviceFilter||null,document_type:kindFilter||null})));}catch(e){setError(e instanceof Error?e.message:"Search failed.");}finally{setBusy(false);}}
  return <div className="space-y-4"><Heading title="Knowledge base" description="Manage versioned runbooks, technical documents and historical incident reports."><Refresh onClick={docs.refresh}/></Heading>
    {error&&<ErrorState error={error}/>} {notice&&<p role="status" className="status status-positive">{notice}</p>}
    {!readOnly&&<Panel title={editing?"Update document":"Upload document"} action={editing&&<Button variant="outline" onClick={reset}>Cancel update</Button>}>
      <form className="panel-body space-y-3" onSubmit={upload}><div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <label className="field">File (PDF, Markdown, text, HTML or JSON)<input key={editing?.id??"new"} type="file" accept=".pdf,.md,.txt,.html,.htm,.json" required onChange={e=>{const f=e.target.files?.[0]??null;setFile(f);if(f&&!sourceKey)setSourceKey("local:"+f.name);}}/></label>
        <label className="field">Source key<input value={sourceKey} onChange={e=>setSourceKey(e.target.value)} required disabled={!!editing} maxLength={500}/></label>
        <label className="field">Source license<input value={license} onChange={e=>setLicense(e.target.value)} required placeholder="e.g. LicenseRef-Project" maxLength={160}/></label>
        <label className="field">Document type<select aria-label="Document type" value={kind} onChange={e=>setKind(e.target.value)}>{kinds.map(k=><option key={k}>{k}</option>)}</select></label>
        <label className="field">Service scope<input value={service} onChange={e=>setService(e.target.value)} required pattern="[a-zA-Z0-9_.-]{1,128}"/></label>
        <label className="field">Source URL (optional)<input type="url" value={url} onChange={e=>setUrl(e.target.value)} placeholder="https://..."/></label></div>
        <Button type="submit" disabled={busy||!file}><Upload size={15}/>{editing?"Upload new version":"Upload and index"}</Button>
        {job.data&&<p className="text-sm">Indexing job <Badge value={job.data.status}/> {job.data.error_code??""}</p>}
      </form>
    </Panel>}
    <Panel title="Documents" action={<span className="data-tag">{entries.length} shown</span>}>
      <div className="panel-body flex flex-wrap items-end gap-3"><label className="field flex-1 min-w-40">Filter documents<input value={filter} onChange={e=>setFilter(e.target.value)} placeholder="Filename or source key"/></label><label className="field">Type<select aria-label="Type" value={kindFilter} onChange={e=>setKindFilter(e.target.value)}><option value="">All types</option>{kinds.map(k=><option key={k}>{k}</option>)}</select></label><label className="field">Service<input value={serviceFilter} onChange={e=>setServiceFilter(e.target.value)} placeholder="All services"/></label></div>
      {docs.loading?<Loading/>:docs.error?<ErrorState error={docs.error} retry={docs.refresh}/>:entries.length?<div className="table-scroll"><table><thead><tr><th>Document</th><th>Type / Service</th><th>Index status</th><th>Updated</th><th>Actions</th></tr></thead><tbody>{entries.map(d=><tr key={d.id}><td><button onClick={()=>choose(d)} className="text-primary font-semibold flex gap-2 items-center text-left"><FileText size={17}/>{d.latest?.filename??d.source_key}</button><div className="mono muted max-w-xs">{d.source_key}</div></td><td>{d.latest?.document_type}<div className="text-xs muted">{d.latest?.service_name}</div></td><td><Badge value={d.latest?.status??"pending"}/><div className="text-xs muted">v{d.latest?.number??"—"}</div></td><td className="whitespace-nowrap">{stamp(d.latest?.observed_at??d.created_at)}</td><td><div className="flex gap-2"><Button variant="outline" onClick={()=>choose(d)}>Preview</Button>{!readOnly&&<><Button variant="outline" onClick={()=>edit(d)}>Update</Button><Button variant="outline" disabled={busy} onClick={()=>remove(d)} aria-label={"Delete "+(d.latest?.filename??d.source_key)}><Trash2 size={15}/></Button></>}</div></td></tr>)}</tbody></table></div>:<Empty title="No indexed documents" detail="Upload approved documentation or adjust filters."/>}
      <div className="flex justify-end gap-2 p-3 border-t border-border"><Button variant="outline" disabled={!cursor} onClick={()=>setCursor(null)}>First page</Button><Button variant="outline" disabled={!docs.data?.next_cursor} onClick={()=>setCursor(docs.data?.next_cursor??null)}>Next page</Button></div>
    </Panel>
    {selected&&<Panel title={"Preview: "+(selected.latest?.filename??selected.source_key)} action={<Button variant="outline" onClick={()=>setSelected(null)}>Close</Button>}><div className="panel-body space-y-3">
      <div className="text-sm muted">Source license: {selected.latest?.license??"—"} · {history.data?.length??"—"} versions · Preview of latest ready revision</div>
      {preview.loading?<Loading/>:preview.error?<ErrorState error={preview.error}/>:preview.data?.items.length?preview.data.items.map(c=><article key={c.chunk_id} className="p-3 border border-border rounded-md"><h3 className="font-semibold">{c.heading??"Document section"}{c.page?" · page "+c.page:""}</h3><p className="whitespace-pre-wrap text-sm mt-2">{c.text}</p><div className="mono muted mt-2">{c.chunk_id}</div></article>):<Empty title="No indexed preview yet"/>}
      <Button variant="outline" disabled={!preview.data?.next_after&&preview.data?.next_after!==0} onClick={()=>setAfter(preview.data?.next_after??-1)}>More chunks</Button>
      {history.data&&<div className="text-sm muted">Versions: {history.data.map(v=>"v"+v.number+" ("+v.status+")").join(", ")}</div>}
    </div></Panel>}
    <Panel title="Search indexed content"><form onSubmit={retrieve} className="panel-body flex gap-2 items-end"><label className="field flex-1">Keyword search<input minLength={2} maxLength={1000} value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search runbook contents" required/></label><Button type="submit" disabled={busy}><Search size={15}/>Search</Button></form>
      {results&&<div className="panel-body space-y-3 border-t border-border"><p className="text-xs muted">{results.hits.length} matches · {fmt(results.latency_ms)} ms</p>{results.hits.map(h=><article key={h.chunk_id} className="border border-border p-3 rounded-md"><strong>{h.filename??h.source_key} · {h.heading??"Section"}</strong><p className="text-sm whitespace-pre-wrap mt-2">{h.text}</p><p className="mono muted mt-2">{h.chunk_id}</p></article>)}{!results.hits.length&&<Empty title="No matching indexed chunks"/>}</div>}
    </Panel>
  </div>;
}
