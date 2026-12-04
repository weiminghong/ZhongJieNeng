import type {EPlan,PlanPoint,EContext,Module} from './energyTypes';
import {utcInstant,utcLabel} from './energyTimePresentation';

export type WorkbenchPoint=PlanPoint&{editable?:boolean;price_anchor?:{business_value?:number|null;name?:string}};
export type WorkbenchPlan=EPlan&{points:WorkbenchPoint[];parent_id?:string;runs?:Partial<Record<Module,string|null>>;actor_name?:string;created_by_name?:string;modified_by_name?:string;archive:(EPlan['archive']&{actor_name?:string;reviewer_name?:string})|null};
export type PlanWorkbenchProps={ctx:EContext;planId:string;setPlanId:(id:string)=>void;selected:string;choose:(start:string)=>void;revision:number;changed:()=>void;openPrediction?:(module:Module,start:string)=>void};
export type PlanTask={state:string;message:string;plan_id?:string;scope?:{source_id:string;day:string;cutoff:string;mode:string}};
export type PlanEdit={pv:string;price:string;reason:string};
export type PlanDetail='evidence'|'risk'|'records'|'inputs'|'advice'|'changes'|'trace'|'support'|null;
export const isNumber=(n:unknown):n is number=>typeof n==='number'&&Number.isFinite(n);
export function hour(value:string){return utcInstant(value)?.toISOString().slice(11,16)||'未记录';}
export function slot(point:Pick<PlanPoint,'start'|'end'>){return hour(point.start)+'—'+(hour(point.end)==='00:00'?'次日00:00':hour(point.end));}
export function sameScope(plan:WorkbenchPlan,ctx:EContext){return plan.source_id===ctx.source_id&&plan.day===ctx.day&&Date.parse(plan.cutoff_at)===Date.parse(ctx.cutoff)&&plan.mode===ctx.mode&&(!ctx.bundle_id||plan.bundle_id===ctx.bundle_id);}
export function currentWindow(plan:WorkbenchPlan){return !!plan.simulation&&Date.parse(plan.simulation.current_business_time)<Date.parse(plan.coverage_end);}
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
