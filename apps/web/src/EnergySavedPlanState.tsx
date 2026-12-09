import BusinessSelect from './BusinessSelect';
import type {EContext} from './energyTypes';

export function defaultSavedPlan(ctx:EContext){
 const choices=ctx.plans.filter(p=>p.mode===ctx.mode&&Date.parse(p.cutoff_at)<=Date.parse(ctx.cutoff));
 return choices.find(p=>p.id===ctx.simulation?.plan_id)||[...choices].sort((a,b)=>Date.parse(b.created_at)-Date.parse(a.created_at)||b.version-a.version)[0];
}

export default function EnergySavedPlanState({ctx,pick,history=false}:{ctx:EContext;pick:(id:string)=>void;history?:boolean}){
 const state=ctx.simulation?.plan_state,working=state==='pending'||state==='running';
 return <section className="saved-plan-state" aria-label="方案保存状态"><div><h2>{ctx.plans.length?'正在打开保存方案':working?'正在生成量价方案':history?'暂无历史方案':'暂无保存方案'}</h2><span role="status">{state==='failed'?'本次生成未完成':ctx.simulation?.auto_plan?.enabled===false?'自动调整已关闭':working?'完成后保存为新版本':ctx.plans.length?'读取固定版本':'当前日期尚无保存结果'}</span></div>{ctx.plans.length>0&&<label>保存版本<BusinessSelect aria-label="打开保存方案" value="" onChange={e=>pick(e.target.value)}><option value="" disabled>选择保存版本</option>{ctx.plans.map(p=><option key={p.id} value={p.id}>{p.purpose==='day_ahead'?'日前':'日内'} · 第{p.version}版 · 截止 {p.cutoff_at.slice(11,16)} UTC</option>)}</BusinessSelect></label>}</section>;
}
