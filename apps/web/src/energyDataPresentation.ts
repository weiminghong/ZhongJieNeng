import type {EContext,Module} from './energyTypes';

export type DataTopic='renewables'|'load'|'forecasts'|'prices'|'weather';
export type Entity='solar'|'wind';
export type PricePart='total'|'energy'|'congestion'|'loss'|'ghg';
export const topics:{key:DataTopic;name:string}[]=[
 {key:'renewables',name:'新能源出力'},
 {key:'load',name:'系统负荷'},
 {key:'forecasts',name:'源预报对照'},
 {key:'prices',name:'价格与分项'},
 {key:'weather',name:'气象背景'},
];
export const priceParts:{key:PricePart;name:string}[]=[{key:'total',name:'总价'},{key:'energy',name:'电能'},{key:'congestion',name:'阻塞'},{key:'loss',name:'网损'},{key:'ghg',name:'温室气体'}];
export const forecastProducts=[{suffix:'da',name:'日前源预报'},{suffix:'hasp',name:'小时前源预报'},{suffix:'rtd',name:'实时调度源预报'},{suffix:'rtpd',name:'短时调度源预报'}];
export const valueOf=(p:EContext['points'][number]|undefined,key:string):number|null=>{
 const v=p?.values[key];return typeof v==='number'&&Number.isFinite(v)?v:null;
};
export function priceField(part:PricePart,market:'da'|'rt',stat='mean'):string|null{
 if(market==='rt'&&part==='ghg')return null;
 const stem=(market==='da'?'dam_lmp':'rt_lmp')+(part==='total'?'':'_'+part);
 return market==='rt'&&stat!=='mean'?stem+'_'+stat:stem;
}
export function netLoadReference(p:EContext['points'][number],kind:'actual'|'da'):number|null{
 const fields=kind==='actual'?['load_actual_mw','solar_actual_mw','wind_actual_mw']:['load_da_forecast_mw','solar_da_forecast_mw','wind_da_forecast_mw'];
 const values=fields.map(f=>valueOf(p,f));return values.every(v=>v!==null)?values[0]!-values[1]!-values[2]!:null;
}
export function relatedTopics(module?:Module):DataTopic[]{
 if(!module)return topics.map(t=>t.key);
 return module==='pv_day'?['forecasts','load','weather','renewables','prices']:module==='pv_update'?['forecasts','load','weather','prices','renewables']:module==='price_day'?['load','forecasts','prices','weather','renewables']:['prices','load','forecasts','weather','renewables'];
}
export function groupForTopic(topic:DataTopic):string{return topic==='load'?'系统负荷':topic==='prices'?'市场价格':topic==='weather'?'气象背景':'光伏与风电';}
