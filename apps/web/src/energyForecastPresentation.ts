import type {EContext, Module} from './energyTypes';
import {numberValue} from './energyLinkedPresentation';

type Point = EContext['points'][number];
export const forecastTitle = (module:Module) => ({pv_day:'日前出力预测',pv_update:'日内出力修正',price_day:'日前电价预测',price_update:'日前—实时价差预测'}[module]);
export const forecastUnit = (module:Module) => module.startsWith('pv')?'MW':'美元/MWh';
export function forecastReading(point:Point,module:Module){
  const prediction=point.predictions[module],power=module.startsWith('pv'),spread=module==='price_update';
  const baseline=point.predictions[power?'pv_day':'price_day']?.value??null;
  return {
    baseline,
    current:spread?prediction?.correction??null:prediction?.value??null,
    correction:prediction?.correction??null,
    actual:point.actual_visible?power?point.pv_comparison:numberValue(point.observation_values?.[spread?'rt_minus_da_lmp':module==='price_day'?'dam_lmp':'rt_lmp']):null,
  };
}

export function actualAvailability(point:Point,field:string):'not_revealed'|'missing'|'available'{
 const qualified=point.field_availability?.[field]?.available??point.actual_visible;
 if(!qualified)return 'not_revealed';
 const value=field==='solar_actual_mw'?point.pv_comparison:numberValue(point.observation_values?.[field]);
 return value===null?'missing':'available';
}
