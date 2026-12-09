import {useEffect} from 'react';
import {fmt,useResource} from './api';
import type {EContext} from './energyTypes';
import EnergyReplaySummary from './EnergyReplaySummary';

type Weather={site_id:string;status:'ready'|'stale'|'unavailable';provider:string;license_url:string;valid_at:string|null;condition:string|null;temperature_c:number|null;wind_speed_ms:number|null;message?:string|null};
const localTime=(value:string)=>new Date(value).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hour12:false});
export type SiteDataStatus={siteId:string;business:string;weather:string};

export default function EnergySiteLiveMetrics({siteId,sourceId,displayOnly=false,onStatusChange}:{siteId:string;sourceId:string;displayOnly?:boolean;onStatusChange?:(status:SiteDataStatus)=>void}){
 const context=useResource<EContext>(!displayOnly&&sourceId?'/api/v1/energy/sites/'+encodeURIComponent(siteId)+'/context?'+new URLSearchParams({source_id:sourceId}):null,0,5000);
 const display=useResource<{site_id:string;values:{power:number|null;energy:number|null}}>(displayOnly?'/api/v1/energy/sites/'+encodeURIComponent(siteId)+'/display':null);
 const ctx=context.data?.source_id===sourceId&&context.data?.site_binding?.site_id===siteId?context.data:null;
 const displayValues=display.data?.site_id===siteId?display.data.values:null;
 const weather=useResource<Weather>('/api/v1/energy/sites/'+encodeURIComponent(siteId)+'/weather',0,300000),received=weather.data?.site_id===siteId?weather.data:null;
 const expired=!!received?.valid_at&&Date.now()-Date.parse(received.valid_at)>90*60000,w=expired?null:received;
 const unavailable=expired||w?.status==='unavailable'||weather.error,pending=unavailable?'暂不可用':w?'资料缺失':'读取中';
 const businessState=context.error||display.error?'暂不可用':displayValues||ctx?.simulation?.wall_clock?.is_current_cycle?'可查看':'准备中';
 const weatherState=unavailable?'暂不可用':w?.status==='stale'?'更新暂缓':w?.status==='ready'?'可查看':'读取中';
 useEffect(()=>{onStatusChange?.({siteId,business:businessState,weather:weatherState});},[siteId,businessState,weatherState,onStatusChange]);
 const metric=(name:string,value:number|null,unit:string,pending:string,digits=2)=> <div><dt>{name}</dt><dd className={value===null?'energy-site-unavailable':undefined}>{value===null?pending:<>{fmt(value,digits)} <span>{unit}</span></>}</dd></div>;
 return <>
  <EnergyReplaySummary ctx={ctx} displayValues={displayValues}/>
  {(context.error||display.error)&&<p className="energy-site-data-error" role="alert">本轮数据暂不可用，系统将自动重试。</p>}
  <dl className="energy-site-key-metrics" aria-label="电厂所在地天气"><div><dt><a href="https://api.met.no/doc/License" target="_blank" rel="noreferrer" title={'公开天气预报'+(w?.valid_at?'，资料时刻 '+localTime(w.valid_at):'')+'；查看气象资料署名与授权'}>天气</a></dt><dd className="energy-site-condition">{w?.condition||pending}</dd></div>{metric('气温',w?.temperature_c??null,'°C',pending)}{metric('风速',w?.wind_speed_ms??null,'m/s',pending)}</dl>
  {w?.status==='stale'&&!unavailable&&<p className="energy-site-data-error" role="status">天气更新暂缓</p>}
  {unavailable&&<p className="energy-site-data-error" role="alert">当地天气暂不可用，系统将自动重试。</p>}
 </>;
}
