import type {EContext,EPoint,Module} from './energyTypes';
import {actualAvailability,forecastReading} from './energyForecastPresentation';
import {numberValue} from './energyLinkedPresentation';

export const homeTasks:{key:Module;name:string;short:string;unit:string;tone:string}[]=[
 {key:'pv_day',name:'日前出力预测',short:'日前出力',unit:'MW',tone:'power'},
 {key:'pv_update',name:'日内出力修正',short:'日内修正',unit:'MW',tone:'update'},
 {key:'price_day',name:'日前电价预测',short:'日前电价',unit:'美元/MWh',tone:'price'},
 {key:'price_update',name:'日前—实时价差',short:'日内价差',unit:'美元/MWh',tone:'spread'},
];
export const homeClock=(v?:string)=>v&&Number.isFinite(Date.parse(v))?new Date(v).toISOString().slice(11,16):'—';
export const homeSameTime=(a:string,b:string)=>Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b);
function visiblePoint(ctx:EContext,p:EPoint):EPoint{
 if(!ctx.simulation||Date.parse(p.end)<=Date.parse(ctx.cutoff))return p;
 return {...p,pv_comparison:null,observation_values:{...p.observation_values,solar_actual_mw:null,rt_lmp:null,rt_minus_da_lmp:null},field_availability:{...p.field_availability,solar_actual_mw:{available:false},rt_lmp:{available:false},rt_minus_da_lmp:{available:false}}};
}
export function homePoint(ctx:EContext,selected:string){const p=ctx.points.find(p=>homeSameTime(p.start,selected));return p?visiblePoint(ctx,p):undefined;}
export function homeReading(point:EPoint|undefined,module:Module){
 if(!point)return {value:null,actual:null,error:null,state:'not_revealed' as const};
 const reading=forecastReading(point,module),value=numberValue(reading.current),actual=numberValue(reading.actual);
 const field=module.startsWith('pv')?'solar_actual_mw':module==='price_day'?'dam_lmp':'rt_minus_da_lmp';
 return {value,actual,error:value!==null&&actual!==null?value-actual:null,state:actualAvailability(point,field)};
}
export function homeSelectedReading(point:EPoint|undefined,module:Module,priceMeasure:'level'|'spread'){
 if(module!=='price_update'||priceMeasure==='spread')return homeReading(point,module);
 const value=numberValue(point?.predictions.price_update?.value),actual=point?.actual_visible?numberValue(point.observation_values?.rt_lmp):null;
 return {value,actual,error:value!==null&&actual!==null?value-actual:null,state:point?actualAvailability(point,'rt_lmp'):'not_revealed' as const};
}
export function homeCoverage(ctx:EContext,module:Module){
 const item=ctx.coverage.find(c=>c.key===module),expected=item?.expected??ctx.points.length,count=item?.count??0;
 const unloaded=!!ctx.day_ahead_baseline&&module.endsWith('update');
 return {count,expected,unloaded,complete:!unloaded&&expected>0&&count>=expected,ratio:expected>0?Math.min(1,Math.max(0,count/expected)):0,reason:item?.reason??''};
}
export function homeFacts(ctx:EContext){
 return {complete:homeTasks.filter(t=>homeCoverage(ctx,t.key).complete).length,loaded:ctx.day_ahead_baseline?2:4,
  elapsed:ctx.points.filter(p=>Number.isFinite(Date.parse(p.end))&&Date.parse(p.end)<=Date.parse(ctx.cutoff)).length,
  total:ctx.points.length,plans:ctx.plans.length,archived:ctx.plans.filter(p=>!!p.archived_at).length};
}
export function homeSourcePower(point:EPoint){
 return point.field_availability?.solar_da_forecast_mw?.available===false?null:numberValue(point.values?.solar_da_forecast_mw);
}
export type HomeLine={name:string;tone:string;dash?:'solid'|'dashed'|'dotted';values:(number|null)[]};
export function homeSeries(ctx:EContext,kind:'power'|'price'|'spread',sourceVisible=true,intraday=false):HomeLine[]{
 const values=(module:Module)=>ctx.points.map(p=>numberValue(forecastReading(p,module).current));
 const observation=(module:Module)=>ctx.points.map(p=>numberValue(forecastReading(visiblePoint(ctx,p),module).actual));
 if(kind==='power')return [
  {name:ctx.day_ahead_baseline?'固定日前预测':'日前预测',tone:'chart-power',values:values('pv_day')},
  {name:'日内修正点',tone:'chart-update',values:values('pv_update')},
  ...(sourceVisible?[{name:'源预报',tone:'chart-baseline',dash:'dotted' as const,values:ctx.points.map(homeSourcePower)}]:[]),
  {name:'已揭示实绩',tone:'chart-actual',dash:'dashed',values:observation('pv_day')},
 ];
 if(kind==='spread')return [
  {name:'预测价差',tone:'chart-spread',values:values('price_update')},
  {name:'实际价差',tone:'chart-actual',dash:'dashed',values:observation('price_update')},
 ];
 if(intraday)return [
  {name:'日前模型参考',tone:'chart-baseline',dash:'dotted',values:values('price_day')},
  {name:'日内实时参考',tone:'chart-update',values:ctx.points.map(p=>numberValue(p.predictions.price_update?.value))},
  {name:'日前出清价',tone:'chart-price',dash:'dotted',values:observation('price_day')},
  {name:'实时实际',tone:'chart-actual',dash:'dashed',values:ctx.points.map(p=>{const q=visiblePoint(ctx,p);return q.actual_visible?numberValue(q.observation_values?.rt_lmp):null;})},
 ];
 return [
  {name:ctx.day_ahead_baseline?'固定日前预测':'日前预测',tone:'chart-price',values:values('price_day')},
  {name:'日前出清',tone:'chart-actual',dash:'dashed',values:observation('price_day')},
 ];
}
