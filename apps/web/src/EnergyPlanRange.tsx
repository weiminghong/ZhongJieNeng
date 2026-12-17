import type {Schedule} from './EnergyTradeGroups';
import {fmt} from './api';
import type {WorkbenchPlan} from './energyPlanWorkbenchState';
import {fullTime,slot,isNumber,type WorkbenchPoint} from './energyPlanWorkbenchState';
import {businessNumber,type PlanBusinessState} from './EnergyPlanBusinessFields';

function formatQuantity(n:number){
 return Math.abs(n)>=0.01||n===0?n.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}):businessNumber(n);
}

export default function EnergyPlanRange({plan,business,point,choose,schedule}:{schedule?:Schedule;plan:WorkbenchPlan;business:PlanBusinessState|null;point:string;choose:(start:string)=>void}) {
 const scope=business?.scope;
 const ready=!!schedule||!!scope;
 const group=plan.archive?scope?.confirmed:plan.purpose==='intraday'?scope?.revised:scope?.draft;
 const starts=group?.starts??(plan.archive?[]:plan.purpose==='intraday'?plan.simulation?.adoption_window?.revised_starts:plan.points.map(p=>p.start))??[];
 const chosen=new Set(schedule?schedule.map(x=>Date.parse(x.start.replace(' ','T')+':00Z')):starts.map(Date.parse));
 const label=schedule?'分组采用':group?.name??(plan.archive?'本版确认':plan.purpose==='intraday'?'本轮修订':'日前范围');
 const covered=plan.points.filter(p=>chosen.has(Date.parse(p.start)));
 const range=covered.length&&covered.length===chosen.size&&covered.every((p,i)=>!i||Date.parse(p.start)===Date.parse(covered[i-1].end))
  ?slot({start:covered[0].start,end:covered[covered.length-1].end}):null;
 const selected:WorkbenchPoint=plan.points.find(p=>p.start===point)??plan.points[0];
 const confirmed=chosen.has(Date.parse(selected.start));
 const effective=scope?.effective.starts.some(start=>Date.parse(start)===Date.parse(selected.start));
 const powerLabel=schedule?'原方案功率':!plan.archive?'方案功率':!ready?'原方案功率':!confirmed?'未采用 · 原方案功率':effective?'生效功率':'已替换 · 原采用功率';
 const delta=isNumber(selected.pv)&&isNumber(selected.baseline_pv)?selected.pv-selected.baseline_pv:null;
 const intraday=plan.purpose==='intraday';
 const signed=(n:number)=>n>0?'+'+fmt(n):fmt(n);
 const quantity=group?.quantity;
 return <section className="mq-plan-range plan-range-brief" aria-label="本版方案时段与电量">
  <div className="plan-range-meta">
   <strong>{label}　{ready?range||((group?.count??chosen.size)+' 个时段'):business?'范围待核对':'读取中'} UTC</strong>
   {schedule?<span>实物安排 {formatQuantity(schedule.reduce((sum,x)=>sum+Number(x.physical),0))} MWh　拟报现货 {schedule.filter(x=>x.offer!==null).length} 个时段</span>:ready&&<span>{isNumber(quantity)?label+'电量 '+formatQuantity(quantity)+' MWh':!business?.draft?'申报电量未填':group?.missing_quantity_count?'缺 '+group.missing_quantity_count+' 段电量':'暂无电量'}</span>}
   <span>信息截止　{fullTime(plan.cutoff_at).slice(0,16)} UTC</span>
  </div>
  {plan.points.length>1&&<><div className="mq-hour-strip" role="group" aria-label={label+'时段，按原始 UTC 小时选择'}>
   {Array.from({length:24},(_,h)=>{
     const hour=String(h).padStart(2,'0')+':00',time=Date.parse(plan.day+'T'+hour+':00Z');
     const p=plan.points.find(x=>Date.parse(x.start)===time);
     const name=hour+' UTC · '+(chosen.has(time)?label:p?'方案覆盖':'未覆盖');
     return <button key={hour} type="button" title={name} aria-label={name} disabled={!p}
       data-covered={chosen.has(time)} aria-pressed={!!p&&p.start===point} onClick={()=>p&&choose(p.start)}/>;
   })}
  </div>
  <div className="mq-ticks" aria-hidden="true">{['00:00','06:00','12:00','18:00','24:00'].map(x=><span key={x}>{x}</span>)}</div>
  </>}
  <dl className="plan-quote-line">
   {plan.points.length>1&&<div><dt>所选时段 · UTC</dt><dd>{slot(selected)}</dd></div>}
   <div><dt>{powerLabel} · MW</dt><dd>{fmt(selected.pv)}</dd></div>
   {intraday&&<div><dt>较日前功率 · MW</dt><dd>{delta===null?'—':signed(delta)}</dd></div>}
   <div><dt>{intraday?'实时参考价':'日前参考价'} · 美元/MWh</dt><dd>{fmt(selected.price)}</dd></div>
   {intraday&&<div><dt>预测价差 · 美元/MWh</dt><dd>{isNumber(selected.spread)?signed(selected.spread):'—'}</dd></div>}
  </dl>
 </section>;
}
