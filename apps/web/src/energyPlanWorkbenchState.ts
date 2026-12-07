import type {EPlan,PlanPoint,EContext,Module} from './energyTypes';
import {utcInstant,utcLabel} from './energyTimePresentation';

export type WorkbenchPoint=PlanPoint&{editable?:boolean;price_anchor?:{kind?:string;value?:number|null;business_value?:number|null;automatic_delta?:number|null;name?:string};business_reference?:{pv:number|null;price:number|null;is_manual:false}};
export type WorkbenchPlan=EPlan&{points:WorkbenchPoint[];simulation?:(NonNullable<EPlan['simulation']>&{wall_clock?:{is_current_cycle?:boolean}})|null;parent_id?:string;runs?:Partial<Record<Module,string|null>>;actor_name?:string;created_by_name?:string;modified_by_name?:string;archive:(EPlan['archive']&{actor_name?:string;reviewer_name?:string})|null};
export type PlanWorkbenchProps={ctx:EContext;planId:string;setPlanId:(id:string)=>void;selected:string;choose:(start:string)=>void;revision:number;changed:()=>void;openPrediction?:(module:Module,start:string)=>void};
export type PlanTask={state:string;message:string;plan_id?:string;scope?:{source_id:string;day:string;cutoff:string;mode:string}};
export type PlanEdit={pv:string;price:string;reason:string};
export type PlanDetail='evidence'|'risk'|'records'|'inputs'|'advice'|'changes'|'trace'|'support'|null;
export const isNumber=(n:unknown):n is number=>typeof n==='number'&&Number.isFinite(n);
export function hour(value:string){return utcInstant(value)?.toISOString().slice(11,16)||'未记录';}
export function slot(point:Pick<PlanPoint,'start'|'end'>){return hour(point.start)+'—'+(hour(point.end)==='00:00'?'次日00:00':hour(point.end));}
export function sameScope(plan:WorkbenchPlan,ctx:EContext){return plan.source_id===ctx.source_id&&plan.day===ctx.day&&Date.parse(plan.cutoff_at)===Date.parse(ctx.cutoff)&&plan.mode===ctx.mode&&(!ctx.bundle_id||plan.bundle_id===ctx.bundle_id);}
export function currentWindow(plan:WorkbenchPlan){return !!plan.simulation&&plan.simulation.wall_clock?.is_current_cycle!==false&&Date.parse(plan.simulation.current_business_time)<Date.parse(plan.coverage_end);}
export function planActions(plan:WorkbenchPlan,ctx:EContext){
 const newest=plan.versions.reduce((found,row)=>row.version>found.version?row:found,{id:plan.id,version:plan.version,reason:plan.reason,created_at:plan.created_at,archived:!!plan.archive});
 const latest=newest.id===plan.id;
 const readOnlyReason=plan.archive?'本版已归档，生成输出与审核记录只读。':!sameScope(plan,ctx)?'日期、信息截止或绑定预测与本版不同，请先返回本版范围。':!latest?`当前显示第${plan.version}版；本方案已有第${newest.version}版，旧版保留只读。`:!currentWindow(plan)?'本版不在当前可采用时段，保存输出与审核记录只读。':'';
 return {newest,latest,readOnlyReason};
}
export function timeBlocked(plan:WorkbenchPlan,point:WorkbenchPoint){
 const cutoff=plan.simulation?.current_business_time||(plan.purpose==='intraday'?plan.cutoff_at:null);
 return point.editable===false||!!cutoff&&Date.parse(point.start)<Date.parse(cutoff);
}
export function editChanges(point:WorkbenchPoint,edit:PlanEdit){
 const validPv=edit.pv.trim()!==''&&Number.isFinite(Number(edit.pv))&&Number(edit.pv)>=0;
 const validPrice=edit.price.trim()!==''&&Number.isFinite(Number(edit.price));
 const pv=validPv&&point.pv!==null&&Number(edit.pv)!==point.pv;
 const price=validPrice&&point.price!==null&&Number(edit.price)!==point.price;
 const dirtyPv=point.pv===null?edit.pv!=='':!validPv||Number(edit.pv)!==point.pv;
 const dirtyPrice=point.price===null?edit.price!=='':!validPrice||Number(edit.price)!==point.price;
 return {valid:(point.pv===null||validPv)&&(point.price===null||validPrice),dirty:dirtyPv||dirtyPrice,pv,price};
}
export function analysisReady(plan:WorkbenchPlan){return !plan.analysis.manual_revision&&plan.analysis.mode==='llm_assisted'&&plan.analysis.status==='succeeded';}
export const fullTime=(value:string|null|undefined)=>utcLabel(value)+' UTC';
