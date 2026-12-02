import {cutoffQuery} from './simulationTime';
import {useState,type CSSProperties} from 'react';
import {ChevronLeft,ChevronRight} from 'lucide-react';
import {fmt,useResource} from './api';
import {Status} from './components';
import {simTaskName,type SimTask} from './simulationTypes';
import {heatmapCell} from './simulationHeatmap';

type Day={day:string;state:string;mae:number|null;paired:number;predicted:number;expected:number};
type Calendar={metric_kind?:string;month:string;unit:string;days:Day[];scale_max:number;first:string|null;last:string|null};
const tone=(token:string,ratio:number):CSSProperties=>({background:`color-mix(in srgb, var(--ce-color-${token}) ${Math.round(20+ratio*65)}%, var(--ce-color-surface))`});
export default function SimulationHeatmaps({day,until,view,task,slot,selectSlot,selectDay,batchId,baselineId}:{day:string;until:string;view:string;task:SimTask|undefined;slot:number|null;selectSlot:(n:number)=>void;selectDay:(date:string,task:string)=>void;batchId?:string;baselineId?:string}){
 const [section,setSection]=useState('intervals'),[month,setMonth]=useState(day.slice(0,7)),[half,setHalf]=useState(0);
 const params=new URLSearchParams({day,...cutoffQuery(until),view_mode:view,task_id:task?.id||'',month,...(batchId?{batch_id:batchId}:{}),...(baselineId?{baseline_id:baselineId}:{})});
 const calendar=useResource<Calendar>(section==='history'&&task?'/api/v1/simulation/calendar?'+params:null,0);
 const points=task?.points||[],max=Math.max(0,...points.map(p=>Math.abs(p.error??0))),hourly=!!task?.hourly;
 const offset=calendar.data?new Date(calendar.data.month+'-01T12:00:00').getDay():0;
 function moveMonth(delta:number){const d=new Date(month+'-01T12:00:00');d.setMonth(d.getMonth()+delta);setMonth(`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`);}
 return <section className="simulation-heatmap-section" aria-label="偏差分析">
  <header className="simulation-section-heading"><h2>偏差分析</h2><nav className="simulation-inline-tabs" aria-label="偏差分析范围"><button aria-pressed={section==='intervals'} onClick={()=>setSection('intervals')}>当日时段</button><button aria-pressed={section==='history'} onClick={()=>setSection('history')}>历史日历</button></nav></header>
  {section==='intervals'?<>
   <div className="simulation-heatmap-key"><span>{hourly?'每格1小时':'每格15分钟'} · {task?.execution_method==='baseline_revision'?'采用参考减实际':'预测减实际'} / {task?.unit}</span><span><i className="heat-key-negative"/>偏低 <i className="heat-key-positive"/>偏高 · 深色偏差更大 · 最大 {fmt(max,2)}</span></div>
   <div className="heatmap-half-controls">{[0,1].map(h=><button key={h} aria-pressed={half===h} onClick={()=>setHalf(h)}>{h?'12—23时':'00—11时'}</button>)}</div>
   <div className="simulation-hour-map" data-half={half} role="group" aria-label={hourly?'24小时偏差定位':'24小时乘四季度偏差定位'}>
    {Array.from({length:24},(_,h)=><span key={'h'+h} className={'heat-hour '+(h<12?'heat-first':'heat-second')} style={{'--hour-column':h+2,'--compact-column':h%12+2} as CSSProperties}>{String(h).padStart(2,'0')}</span>)}
    {(hourly?[0]:[0,1,2,3]).map(q=><span key={'q'+q} className="heat-quarter" style={{gridRow:q+2}}>{hourly?'小时':':'+String(q*15).padStart(2,'0')}</span>)}
    {(hourly?[0]:[0,1,2,3]).flatMap(q=>Array.from({length:24},(_,h)=>{
     const {slot:n,label:time,point:p}=heatmapCell(task,h,q),state=!p?'no-prediction':p.error!==null?(p.error===0?'zero':p.error>0?'positive':'negative'):p.quality==='missing'?'missing':'pending';
     const text=state==='no-prediction'?'无预测':state==='pending'?'未到观测':state==='missing'?'实际缺测':`偏差 ${fmt(p?.error,2)} ${task?.unit}`;
     return <button key={n} type="button" disabled={!p} aria-label={time+' · '+text} title={time+' · '+text} aria-pressed={p?.slot===slot} className={`heat-cell heat-${state} ${h<12?'heat-first':'heat-second'}`} style={{'--hour-column':h+2,'--compact-column':h%12+2,gridRow:q+2,...(p?.error? tone(p.error>0?'warning':'success',Math.abs(p.error)/max):{})} as CSSProperties} onClick={()=>selectSlot(n)}><span>{state==='zero'?'0':state==='missing'?'缺':state==='pending'?'待':!p?'无':''}</span></button>;
    }))}
   </div>
   <div className="simulation-heatmap-key"><span>0 零偏差</span><span>待 未到观测</span><span>缺 实际缺测</span><span>无 无预测</span></div>
  </>:<>
   <div className="simulation-calendar-toolbar"><span>{task&&simTaskName(task.id)} · 每日{task?.execution_method==='baseline_revision'||calendar.data?.metric_kind==='adopted_reference_mae'?'采用参考':'预测'}配对误差 / {task?.unit}</span><div><button aria-label="上一个月" disabled={!!calendar.data?.first&&month<=calendar.data.first.slice(0,7)} onClick={()=>moveMonth(-1)}><ChevronLeft size={16}/></button><input aria-label="历史月份" type="month" value={month} min={calendar.data?.first?.slice(0,7)} max={calendar.data?.last?.slice(0,7)} onChange={e=>{if(e.target.value)setMonth(e.target.value);}}/><button aria-label="下一个月" disabled={!!calendar.data?.last&&month>=calendar.data.last.slice(0,7)} onClick={()=>moveMonth(1)}><ChevronRight size={16}/></button></div></div>
   <Status loading={calendar.loading} error={calendar.error}/>
   {calendar.data&&<div className="simulation-history-layout"><div className="simulation-history-grid" role="group" aria-label="每日配对误差日历">{['日','一','二','三','四','五','六'].map(d=><span className="heat-weekday" key={d}>{d}</span>)}{Array.from({length:offset},(_,i)=><span key={'empty'+i}/>)}{calendar.data.days.map(d=><button key={d.day} type="button" disabled={d.state==='unavailable'} aria-pressed={d.day===day} className={'history-day history-'+d.state} style={d.mae!==null?tone('primary',calendar.data!.scale_max?d.mae/calendar.data!.scale_max:0):undefined} title={`${d.day} · ${d.mae===null?(d.state==='pending_actual'?'按所选信息截止，尚未到实绩可见时点':d.state==='missing_actual'?'应到实绩缺失':d.state==='saved'?'有预测，未配对':d.state==='raw'?'仅原始数据':'无数据'):`误差 ${fmt(d.mae,2)} ${calendar.data!.unit} · 配对 ${d.paired}/${d.expected}`}`} onClick={()=>task&&selectDay(d.day,task.id)}><b>{Number(d.day.slice(8))}</b><small>{d.mae!==null?fmt(d.mae,1):d.state==='pending_actual'?'未到':d.state==='missing_actual'?'缺实绩':d.state==='saved'?'待配对':d.state==='raw'?'原始':'无数据'}</small></button>)}</div><div className="simulation-calendar-legend"><strong>配对误差</strong><span>0 — {fmt(calendar.data.scale_max,2)} {calendar.data.unit}</span><div className="heat-scale"/ >{calendar.data.days.find(d=>d.day===day)&&<p>{day}<br/>配对 {calendar.data.days.find(d=>d.day===day)!.paired}/{calendar.data.days.find(d=>d.day===day)!.expected} · 预测 {calendar.data.days.find(d=>d.day===day)!.predicted}/{calendar.data.days.find(d=>d.day===day)!.expected}</p>}<p>同任务、同色阶；每格一天。</p></div></div>}
  </>}
 </section>;
}
