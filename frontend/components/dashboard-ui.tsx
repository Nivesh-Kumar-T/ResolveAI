"use client";
import { AlertCircle, Database, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import Link from "next/link";
import { Button } from "./ui/button";
import type { Incident } from "@/lib/contracts";

export const fmt = (n: number | null | undefined, digits = 1) => n == null || !Number.isFinite(n) ? "—" : n.toLocaleString(undefined,{maximumFractionDigits:digits});
export const pct = (n: number | null | undefined) => n == null ? "—" : fmt(n*100,1)+"%";
export const stamp = (s: string | null | undefined) => s ? new Date(s).toLocaleString(undefined,{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit"}) : "No observation";
export const label = (s: string) => s.replaceAll("_"," ").toLowerCase().replace(/^./, c=>c.toUpperCase());
export function Badge({ value }: { value: string }) {
  const v=value.toLowerCase();
  const kind = ["up","ready","resolved","closed","approved","completed","supported","healthy","info"].includes(v) ? "positive" :
    ["down","error","fatal","high","rejected","failed","unavailable"].includes(v) ? "negative" :
    ["warn","warning","medium","review_required","pending","insufficient","unknown"].includes(v) ? "warning" : "info";
  return <span className={"status status-"+kind}>{label(value)}</span>;
}
export function Heading({ title, description, children }: {title:string;description?:string;children?:ReactNode}) {
  return <div className="page-heading"><div><h1>{title}</h1>{description&&<p>{description}</p>}</div><div className="flex flex-wrap items-center gap-2">{children}</div></div>;
}
export function Panel({ title, action, children, className="" }: {title:string;action?:ReactNode;children:ReactNode;className?:string}) {
  return <section className={"panel "+className}><header className="panel-head"><h2>{title}</h2>{action}</header>{children}</section>;
}
export function Empty({ title="No observations", detail="There is no data in this time range." }: {title?:string;detail?:string}) {
  return <div className="empty"><Database size={24} strokeWidth={1.5}/><strong>{title}</strong><span className="text-sm">{detail}</span></div>;
}
export function Loading() {
  return <div className="panel p-5 space-y-3" role="status" aria-label="Loading data"><div className="skeleton h-5 w-1/3"/><div className="skeleton h-10"/><div className="skeleton h-10"/><div className="skeleton h-10"/></div>;
}
export function ErrorState({ error, retry }: {error:string;retry?:()=>void}) {
  return <div role="alert" className="panel p-4 flex flex-wrap items-center gap-3"><AlertCircle size={18} style={{color:"var(--danger)"}}/><span className="flex-1 text-sm">{error}</span>{retry&&<Button variant="outline" onClick={retry}><RefreshCw size={15}/>Retry</Button>}</div>;
}
export function Refresh({ onClick }: {onClick:()=>void}) { return <Button variant="outline" onClick={onClick}><RefreshCw size={15}/>Refresh</Button>; }
export function Range({ value,onChange }: {value:number;onChange:(v:number)=>void}) {
  return <label className="field sr-only-wrapper"><span className="sr-only">Time range</span><select aria-label="Time range" value={value} onChange={e=>onChange(+e.target.value)}>
    <option value={15}>Last 15 minutes</option><option value={60}>Last hour</option><option value={360}>Last 6 hours</option><option value={1440}>Last 24 hours</option>
  </select></label>;
}
export function IncidentTable({ items }: {items:Incident[]}) {
  return items.length ? <div className="table-scroll" tabIndex={0}><table><thead><tr><th>Incident</th><th>Affected services</th><th>State</th><th>Severity</th><th>Last seen</th><th>Anomalies</th></tr></thead>
    <tbody>{items.map(i=><tr key={i.id}><td className="whitespace-nowrap"><Link className="font-semibold text-primary hover:underline" href={"/incidents?id="+i.id}>{i.group_key}</Link><div className="mono muted mt-1">{i.id.slice(0,8)}</div></td>
      <td>{i.affected_services.join(", ")}</td><td><Badge value={i.lifecycle_state}/></td><td>{i.severity?<Badge value={i.severity}/>:"—"}</td><td className="whitespace-nowrap">{stamp(i.last_seen_at)}</td><td>{i.anomaly_count}</td></tr>)}</tbody></table></div> :
    <Empty title="No incident records available" detail="Detected incidents will appear here after telemetry is scored."/> ;
}
