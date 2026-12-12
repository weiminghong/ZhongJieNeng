import ChartZoom from './ChartZoom';
import type {WorkbenchPlan} from './energyPlanWorkbenchState';
import {fullTime,slot} from './energyPlanWorkbenchState';
import {businessNumber,type PlanBusinessState} from './EnergyPlanBusinessFields';

function formatQuantity(n:number){
 return Math.abs(n)>=0.01||n===0?n.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}):businessNumber(n);
}

export default function EnergyPlanRange({plan,business,point,choose}:{plan:WorkbenchPlan;business:PlanBusinessState|null;point:string;choose:(start:string)=>void}) {
 const scope=business?.scope;
 const ready=!!scope;
 const group=plan.archive?scope?.confirmed:plan.purpose==='intraday'?scope?.revised:scope?.draft;
 const starts=group?.starts??(plan.archive?[]:plan.purpose==='intraday'?plan.simulation?.adoption_window?.revised_starts:plan.points.map(p=>p.start))??[];
 const chosen=new Set(starts.map(Date.parse));
 const label=group?.name??(plan.archive?'本版确认':plan.purpose==='intraday'?'本轮修订':'日前范围');
 const covered=plan.points.filter(p=>chosen.has(Date.parse(p.start)));
 const range=covered.length&&covered.length===chosen.size&&covered.every((p,i)=>!i||Date.parse(p.start)===Date.parse(covered[i-1].end))
  ?slot({start:covered[0].start,end:covered[covered.length-1].end}):null;
 return <section className="mq-plan-range" aria-label="本版方案时段与电量">
  <dl>
   <div><dt>{label} · UTC</dt><dd>{ready?range||((group?.count??chosen.size)+' 个时段'):business?'范围待核对':'读取中'}</dd></div>
   <div><dt>{label}电量</dt><dd>{!ready?(business?'电量待核对':'读取中'):group?.quantity==null?(group?.missing_quantity_count?'电量未齐':'暂无电量'):<>{formatQuantity(group.quantity)} <small>MWh</small></>}</dd></div>
   <div><dt>信息截止 · UTC{ready&&<ChartZoom compact label="方案时段与电量" render={()=><EnergyPlanRange plan={plan} business={business} point={point} choose={choose}/>}/>}</dt><dd>{fullTime(plan.cutoff_at).replace(/\s*UTC$/,'').slice(0,16)}</dd></div>
  </dl>
  <div className="mq-hour-strip" role="group" aria-label={label+'时段，按原始 UTC 小时选择'}>
   {Array.from({length:24},(_,h)=>{
     const hour=String(h).padStart(2,'0')+':00',time=Date.parse(plan.day+'T'+hour+':00Z');
     const p=plan.points.find(x=>Date.parse(x.start)===time);
     const name=hour+' UTC · '+(chosen.has(time)?label:p?'方案覆盖':'未覆盖');
     return <button key={hour} type="button" title={name} aria-label={name} disabled={!p}
       data-covered={chosen.has(time)} aria-pressed={!!p&&p.start===point} onClick={()=>p&&choose(p.start)}/>;
   })}
  </div>
  <div className="mq-ticks" aria-hidden="true">{['00:00','06:00','12:00','18:00','24:00'].map(x=><span key={x}>{x}</span>)}</div>
  <p>覆盖 {slot({start:plan.coverage_start,end:plan.coverage_end})} UTC · {plan.simulation?'本轮保存方案':plan.mode==='strict'?'固定截止研究':'历史研究记录'}</p>
 </section>;
}
