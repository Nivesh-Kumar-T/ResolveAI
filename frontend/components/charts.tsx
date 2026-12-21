"use client";
import { useMemo } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, PieChart, Pie, Cell } from "recharts";
import { Empty, stamp } from "./dashboard-ui";

const colors = ["#159c9a", "#5287d4", "#d88b39", "#995ed1", "#e36b85", "#7f98a6"];
type Point = { timestamp:string; series:string; value:number|null };
export function SeriesChart({ points, unit="", anomalies=[], gapMs=120_000 }: {points:Point[];unit?:string;anomalies?:string[];gapMs?:number}) {
  const { data, names } = useMemo(()=>{
    const rows = new Map<number, Record<string,number|null>>();
    const names = [...new Set(points.map(p=>p.series))].sort();
    for(const point of points){
      const time=Date.parse(point.timestamp);
      if(!Number.isFinite(time))continue;
      const row=rows.get(time)??{time};
      row["series_"+names.indexOf(point.series)]=point.value;
      rows.set(time,row);
    }
    const ordered=[...rows.values()].sort((a,b)=>Number(a.time)-Number(b.time));
    const data:Record<string,number|null>[]=[];
    for(const row of ordered){
      const previous=data.at(-1);
      if(previous && Number(row.time)-Number(previous.time)>gapMs){
        data.push({time:Number(previous.time)+gapMs});
      }
      data.push(row);
    }
    return {data,names};
  },[points,gapMs]);
  if(!data.length)return <Empty title="No chart data" detail="No matching telemetry samples." />;
  const showSeconds=Number(data.at(-1)?.time)-Number(data[0].time)<600_000;
  return <div className="chart-wrap">
    <ResponsiveContainer width="100%" height="86%">
      <LineChart data={data} margin={{top:12,right:12,left:4,bottom:0}}>
        <CartesianGrid stroke="var(--border)" vertical={false} strokeDasharray="3 4"/>
        <XAxis dataKey="time" type="number" domain={["dataMin","dataMax"]} tickFormatter={v=>new Date(v).toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit",...(showSeconds?{second:"2-digit"}:{})})} tick={{fill:"var(--muted-foreground)",fontSize:11}} minTickGap={30} tickLine={false} axisLine={false}/>
        <YAxis width={68} tick={{fill:"var(--muted-foreground)",fontSize:11}} tickLine={false} axisLine={false} tickFormatter={v=>Number(v).toLocaleString(undefined,{maximumFractionDigits:1})+unit}/>
        <Tooltip labelFormatter={v=>stamp(new Date(Number(v)).toISOString())} formatter={value=>typeof value==="number"?value.toLocaleString(undefined,{maximumFractionDigits:2})+unit:String(value)}/>
        {names.map((name,i)=><Line key={name} type="linear" name={name} dataKey={"series_"+i} stroke={colors[i%colors.length]} strokeWidth={2} dot={data.length<=100?{r:2}:false} connectNulls={false} isAnimationActive={false}/>)}
        {anomalies.map((time,i)=><ReferenceLine key={i} x={Date.parse(time)} stroke="var(--danger)" strokeDasharray="4 3" ifOverflow="discard"/>)}
      </LineChart>
    </ResponsiveContainer>
    <div className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs muted">{names.map((name,i)=><span key={name} className="inline-flex items-center gap-1.5"><span className="size-2 rounded-full" style={{background:colors[i%colors.length]}}/>{name}</span>)}{anomalies.length>0&&<span className="inline-flex items-center gap-1.5"><span className="size-2 rounded-full" style={{background:"var(--danger)"}}/>Anomaly</span>}</div>
  </div>;
}
export function SeverityChart({ counts }: {counts:Record<string,number>}) {
  const entries=Object.entries(counts).map(([name,value])=>({name,value}));
  const total=entries.reduce((n,e)=>n+e.value,0);
  if(!total)return <Empty title="No incidents in range" detail="Severity distribution appears when incidents are recorded."/>;
  const palette:Record<string,string>={low:"#50a99a",medium:"#e6a045",high:"#db606d"};
  return <div className="flex flex-wrap items-center justify-center gap-5 p-4 min-h-60">
    <div className="relative w-44 h-44"><ResponsiveContainer><PieChart><Pie data={entries} dataKey="value" nameKey="name" innerRadius={52} outerRadius={78} stroke="var(--card)" paddingAngle={3} isAnimationActive={false}>{entries.map(e=><Cell key={e.name} fill={palette[e.name]??"#6c8cba"}/>)}</Pie><Tooltip/></PieChart></ResponsiveContainer>
      <div className="absolute inset-0 pointer-events-none grid place-content-center text-center"><strong className="text-3xl">{total}</strong><span className="text-xs muted">Recorded</span></div></div>
    <div className="min-w-27 space-y-3">{entries.map(e=><div key={e.name} className="flex items-center gap-3 text-sm"><span className="size-2.5 rounded-sm" style={{background:palette[e.name]}}/><span className="capitalize flex-1 muted">{e.name}</span><strong>{e.value}</strong></div>)}</div>
  </div>;
}
