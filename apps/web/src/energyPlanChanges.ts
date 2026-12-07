import {fmt} from './api';
import {isNumber,type WorkbenchPlan,type WorkbenchPoint} from './energyPlanWorkbenchState';
export type PlanVariable='pv'|'price';
export type ChangeComparison='adoption'|'model';
export const changeLabels={same:'维持',up:'上调',down:'下调',missing:'缺项'} as const;
export function finiteValue(value:unknown):number|null{return isNumber(value)?value:null;}
export function planChange(point:WorkbenchPoint,variable:PlanVariable,comparison:ChangeComparison){
 const baseline=finiteValue(point[variable==='pv'?'baseline_pv':'baseline_price']),model=finiteValue(point[variable==='pv'?'model_pv':'model_price']),adopted=finiteValue(point[variable]);
 const before=comparison==='model'?baseline:model,after=comparison==='model'?model:adopted,delta=before===null||after===null?null:after-before;
 const state=delta===null?'missing':delta===0?'same':delta>0?'up':'down';
 return {baseline,model,adopted,before,after,delta,state,label:changeLabels[state]};
}
export function preciseValue(value:number|null|undefined,other?:number|null){
 if(!isNumber(value))return '—';
 if(isNumber(other)&&value!==other&&fmt(value)===fmt(other))return String(value);
 if(value!==0&&Math.abs(value)<0.0001)return value.toExponential(3);
 return fmt(value);
}
export function deltaValue(value:number|null){return value===null?'—':value===0?'0':(value>0?'+':'')+(Math.abs(value)<0.01?value.toExponential(2):fmt(value));}
export function adoptionOrigin(point:WorkbenchPoint,variable:PlanVariable){
 const manual=point.manual?.[variable];
 if(manual&&isNumber(manual.value)&&isNumber(manual.original))return 'manual' as const;
 if(variable==='price'&&isNumber(point.price_anchor?.business_value)&&isNumber(point.price)&&point.price===point.price_anchor.business_value)return 'automatic' as const;
 const change=planChange(point,variable,'adoption');return change.state==='same'?'same' as const:change.state==='missing'?'missing' as const:'unknown' as const;
}
export function planSeries(plan:WorkbenchPlan,variable:PlanVariable){
 return [{name:'日前基线',role:'chart-baseline',style:'dotted' as const,values:plan.points.map(p=>finiteValue(p[variable==='pv'?'baseline_pv':'baseline_price']))},{name:'保存模型',role:'chart-model',style:'solid' as const,values:plan.points.map(p=>finiteValue(p[variable==='pv'?'model_pv':'model_price']))},{name:'本版采用',role:'chart-human',style:'solid' as const,values:plan.points.map(p=>finiteValue(p[variable]))}];
}
export function linkedOpinionStarts(plan:WorkbenchPlan,ids:readonly string[]|undefined){
 const known=new Set(ids||[]),valid=new Map(plan.points.filter(p=>Number.isFinite(Date.parse(p.start))).map(p=>[Date.parse(p.start),p.start]));return [...new Set(plan.evidence.filter(f=>known.has(f.id)&&!!f.start&&valid.has(Date.parse(f.start))).map(f=>valid.get(Date.parse(f.start!))!))];
}
