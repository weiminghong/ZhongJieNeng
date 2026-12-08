import type {EContext, EPoint, Module} from './energyTypes';
import {forecastReading, actualAvailability} from './energyForecastPresentation';
import {numberValue} from './energyLinkedPresentation';
import {errorMetrics} from './energyErrorMetrics';

export type ErrorTarget=Module|'rt_price';

export function forecastErrorTarget(module:Module,quantity:'power'|'price'|'spread'):ErrorTarget {
 if(quantity==='power')return module.endsWith('update')?'pv_update':'pv_day';
 if(!module.endsWith('update'))return 'price_day';
 return quantity==='spread'?'price_update':'rt_price';
}

export function revealedActual(ctx:EContext,point:EPoint,target:ErrorTarget):number|null {
 const field=target.startsWith('pv')?'solar_actual_mw':target==='price_day'?'dam_lmp':target==='price_update'?'rt_minus_da_lmp':'rt_lmp';
 if(!point.actual_visible||actualAvailability(point,field)!=='available')return null;
 if(field!=='dam_lmp'&&(ctx.simulation||ctx.day_ahead_baseline?.wall_clock)){
  const end=Date.parse(point.end),cutoff=Date.parse(ctx.cutoff);
  if(!Number.isFinite(end)||!Number.isFinite(cutoff)||end>cutoff)return null;
 }
 return numberValue(field==='solar_actual_mw'?point.pv_comparison:point.observation_values?.[field]);
}

export function forecastErrorRows(ctx:EContext,target:ErrorTarget){
 return ctx.points.map(point=>({
  predicted:numberValue(target==='rt_price'?point.predictions.price_update?.value:forecastReading(point,target).current),
  actual:revealedActual(ctx,point,target),
  baseline:target==='pv_update'?numberValue(point.predictions.pv_day?.value):target==='rt_price'?numberValue(point.predictions.price_day?.value):null,
 }));
}

export function forecastErrorSummary(ctx:EContext,target:ErrorTarget){
 const rows=forecastErrorRows(ctx,target);
 return {...errorMetrics(rows),pending:rows.some(row=>row.predicted!==null)?'待实绩':'待预测'};
}

export function forecastPointError(ctx:EContext,target:ErrorTarget,start:string){
 const row=forecastErrorRows(ctx,target)[ctx.points.findIndex(point=>point.start===start)];
 const error=row&&row.predicted!==null&&row.actual!==null?row.predicted-row.actual:null;
 return {error,absoluteError:error===null?null:Math.abs(error),pending:row?.predicted===null||!row?'待预测':'待实绩'};
}
