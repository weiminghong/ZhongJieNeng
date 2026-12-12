import ChartZoom from './ChartZoom';
import {useId,useLayoutEffect,useRef,useState} from 'react';
import {ChevronLeft,ChevronRight} from 'lucide-react';
import {fmt} from './api';
import {axisRange,finite,timelineRuns,type SeriesRow} from './energyChartDisplay';
import {noticeKey,type NoticePosition} from './EnergyChartNotices';
import EnergyChartNotices from './EnergyChartNotices';
import type {ChartWarning} from './energyWarnings';

type Props={
 view:'heat'|'tracks'|'distance'; rows:SeriesRow[]; labels:string[]; label:string; unit:string;
 coverage?:boolean[]; absentName?:string;
 selected:number; choose:(at:number)=>void; warnings?:ChartWarning[]; cutoff?:string;
};
const tint=(token:string)=>'var(--ce-color-'+token+')';
const indexX=(index:number,count:number)=>100*(index+.5)/count;
const precise=(n:number|null)=>finite(n)?n!==0&&Math.abs(n)<.005?n.toExponential(2):fmt(n):'—';
function Track({row,range,at}:{row:SeriesRow;range:NonNullable<ReturnType<typeof axisRange>>;at:number}){
 const id=useId().replace(/:/g,'');
 const x=(k:number)=>indexX(k,row.values.length);
 const y=(k:number)=>100-range.position(row.values[k]!);
 const runs=timelineRuns(row.values);
 return <div className="series-track" style={{color:tint(row.role)}} aria-hidden="true">
  <svg width="100%" height="100%" viewBox="0 0 100 100" preserveAspectRatio="none">
   <defs><linearGradient id={id} x1="0%" y1="0%" x2="0%" y2="100%"><stop stopColor="currentColor" stopOpacity=".2"/><stop offset="100%" stopColor="currentColor" stopOpacity=".01"/></linearGradient></defs>
   {runs.filter(run=>run.length>1).map(run=>{
    const d='M'+run.map(k=>x(k)+' '+y(k)).join('L');
    return <g key={run[0]}><path d={d+'V100H'+x(run[0])+'Z'} fill={'url(#'+id+')'}/><path d={d} fill="none" stroke="currentColor" strokeWidth="1.9" vectorEffect="non-scaling-stroke" strokeLinejoin="round"/></g>;
   })}
  </svg>
  {row.values.map((v,i)=>finite(v)&&(at===i||(!finite(row.values[i-1])&&!finite(row.values[i+1])))?<i key={i} style={{left:x(i)+'%',top:'calc(5px + (100% - 10px) * '+y(i)/100+')'}}/>:null)}
 </div>;
}
function Heat({row,range,at,coverage}:{row:SeriesRow;coverage?:boolean[];range:NonNullable<ReturnType<typeof axisRange>>;at:number}){
 const signed=range.lo<0;
 const extent=Math.max(Math.abs(range.lo),Math.abs(range.hi))||1;
 return <div className="series-heat" aria-hidden="true">{row.values.map((v,i)=>{
  if(coverage&&!coverage[i])return <i key={i} className="not-covered"/>;
  if(!finite(v))return <i key={i} className="no-sample"/>;
  const strength=signed?Math.abs(v)/extent:range.lo===range.hi?v===0?0:.55:(v-range.lo)/(range.hi-range.lo);
  const paint=tint(signed&&v<0?'chart-price':'chart-heat');
  return <i key={i} data-selected={at===i} style={{background:'color-mix(in srgb,'+paint+' '+(8+90*strength)+'%,var(--ce-color-surface))'}}/>;
 })}</div>;
}

export default function EnergyChartProfiles(props:Props){
 const {view,rows,labels,label,unit,selected,choose,warnings=[],cutoff,coverage,absentName='范围外'}=props;
 const [bounds,setBounds]=useState({width:0,height:0});
 const plot=useRef<HTMLDivElement>(null);
 const [cursor,setCursor]=useState<number|null>(null);
 const range=axisRange(rows);
 const last=labels.length-1;
 const at=Math.max(0,Math.min(selected,last));
 const distance=view==='distance';
 const offset=distance?Math.floor(at/6)*6:0;
 const visible=distance?Math.min(6,labels.length-offset):labels.length;
 const current=cursor!==null&&cursor>=offset&&cursor<offset+visible?cursor:at;
 const group=labels.slice(offset,offset+visible);
 const cutoffIndex=cutoff?labels.indexOf(cutoff):-1;
 const pairEnd=rows.findIndex(row=>row.symbol==='dot');
 const reference=rows.findIndex(row=>row.symbol==='ring');
 const pairStart=reference>=0?reference:rows.findIndex(row=>row.symbol==='diamond');
 const warningRow=rows[pairEnd]||rows[0];
 useLayoutEffect(()=>{
  const node=plot.current;
  if(!node)return;
  const size=()=>setBounds({width:node.clientWidth,height:node.clientHeight});
  const observer=new ResizeObserver(size);observer.observe(node);size();
  return ()=>observer.disconnect();
 },[view,!!range]);
 if(!range||!visible)return <div role="status" className="energy-empty">暂无可绘制数值</div>;
 const positions:NoticePosition[]=warnings.flatMap(w=>{
  if(w.index<offset||w.index>=offset+visible||!finite(w.value))return [];
  const mapped=warningRow?.values[w.index];
  return [{key:noticeKey(w),x:distance?bounds.width*(finite(mapped)?range.position(mapped):50)/100:bounds.width*indexX(w.index,labels.length)/100,
   y:distance?bounds.height*indexX(w.index-offset,visible)/100:11}];
 });
 const covered=(k:number)=>!coverage||coverage[k];
 const missing=rows.some(r=>r.values.some((v,i)=>covered(i)&&!finite(v)));
 const labelsFor=(k:number)=>labels[k]+' UTC　'+(covered(k)?rows.map(r=>r.name+' '+precise(r.values[k])).join('　')+' '+unit:absentName);
 const extent=Math.max(Math.abs(range.lo),Math.abs(range.hi));
 const symmetric=view==='heat'&&range.lo<0;
 const from=symmetric?-extent:range.lo,to=symmetric?extent:range.hi;
 const wide=bounds.width>=490;
 function stepTo(i:number){setCursor(null);choose(i);}
 return <section className="series-profile" data-view={view} aria-label={label} onMouseLeave={()=>setCursor(null)}>
  <header>
   <b>{labels[current]} UTC</b>
   {!covered(current)&&<span>{absentName}</span>}
   {rows.map(row=><span key={row.name}><i className="series-symbol" data-symbol={row.symbol} style={{color:tint(row.role)}}/>{row.name} <strong>{precise(row.values[current])}</strong></span>)}
   <span>{unit}</span><ChartZoom label={label} render={()=><EnergyChartProfiles {...props}/>}/>
  </header>
  <div className={'series-profile-layout'+(distance?' distance-layout':'')}>
   <div className="series-names">{distance?group.map((s,i)=><span key={s} data-active={at===i+offset}>{s}</span>):rows.map(r=><span key={r.name}>{r.name}</span>)}</div>
   <div className="series-profile-plot" ref={plot}>
    {distance?group.map((_,n)=>{
     const idx=offset+n,base=rows[pairStart]?.values[idx],revision=rows[pairEnd]?.values[idx];
     return <div className="series-interval" key={idx} data-active={idx===at}>
      {finite(base)&&finite(revision)&&<span className="series-connector" style={{left:range.position(Math.min(base,revision))+'%',width:Math.abs(range.position(base)-range.position(revision))+'%'}}/>}
      {rows.map(row=>{const value=row.values[idx];return finite(value)?<i key={row.name} className="series-symbol" data-symbol={row.symbol} style={{left:range.position(value)+'%',color:tint(row.role)}}/>:null;})}
     </div>;
    }):<>
     {warnings.length>0&&<div className="series-risk-space"/>}
     {rows.map(row=>view==='tracks'?<Track key={row.name} row={row} at={at} range={range}/>:<Heat key={row.name} coverage={coverage} row={row} range={range} at={at}/>)}
     <div className="series-selection" style={{left:(100*at/visible)+'%',width:(100/visible)+'%'}}/>
     {cutoffIndex>=0&&<div className="series-cutoff" style={{left:indexX(cutoffIndex,visible)+'%'}}/>}
    </>}
    <div className="series-hits" role="group" aria-label="选择图表时段">
     {group.map((s,n)=>{const k=n+offset;return <button type="button" key={s} aria-label={labelsFor(k)} aria-pressed={k===at} title={labelsFor(k)} onFocus={()=>setCursor(k)} onBlur={()=>setCursor(null)} onMouseEnter={()=>setCursor(k)} onClick={()=>stepTo(k)}/>})}
    </div>
    {positions.length>0&&<EnergyChartNotices warnings={warnings} positions={positions} width={bounds.width} height={bounds.height} labels={labels} choose={stepTo}/>}
   </div>
   {distance?<div className="series-axis numeric"><span>{precise(range.lo)}</span><span>{precise(range.hi)}</span></div>:
    <div className="series-axis">{labels.map((s,i)=>(i===at||i%(wide?4:6)===0&&Math.abs(i-at)>(wide?1:3))?<span key={s} data-active={i===at} style={{left:indexX(i,visible)+'%'}}>{wide?s:s.slice(0,2)}</span>:null)}</div>}
  </div>
  <footer>
   {distance?<><button type="button" onClick={()=>stepTo(Math.max(0,offset-6))} disabled={!offset} aria-label="前一组时段"><ChevronLeft size={16}/></button>
   <span>{offset+1}–{offset+visible} / {labels.length}</span><button type="button" disabled={offset+visible===labels.length} onClick={()=>stepTo(offset+visible)} aria-label="后一组时段"><ChevronRight size={16}/></button></>:
   <>{from!==to&&<><span>{precise(from)}</span><i className="series-ramp" data-heat={view==='heat'} data-mixed={symmetric}/></>}<span>{precise(to)} {unit}</span>
   {view==='heat'&&missing&&<span className="series-missing"><i className="no-sample"/>缺项</span>}
   {coverage?.includes(false)&&<span className="series-missing"><i className="not-covered"/>{absentName}</span>}</>}
   {cutoff&&<span>截至 {cutoff} UTC</span>}
  </footer>
 </section>;
}
