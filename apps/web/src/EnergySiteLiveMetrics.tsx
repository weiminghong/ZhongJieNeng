import {fmt,useResource} from './api';
import type {EContext} from './energyTypes';
import {siteLiveSummary} from './energySiteLiveSummary';

type Weather={site_id:string;status:'ready'|'stale'|'unavailable';provider:string;license_url:string;valid_at:string|null;condition:string|null;temperature_c:number|null;wind_speed_ms:number|null;message?:string|null};
const localTime=(value:string)=>new Date(value).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hour12:false});
const replayTime=(value:string)=>value.slice(11,16);

export default function EnergySiteLiveMetrics({siteId,capacity,sourceId}:{siteId:string;capacity:number;sourceId:string}){
 const session=useResource<{session_id:string|null}>(sourceId?'/api/v1/energy/simulations/current?'+new URLSearchParams({source_id:sourceId}):null,0,5000);
 const context=useResource<EContext>(session.data?.session_id?'/api/v1/energy/simulations/'+encodeURIComponent(session.data.session_id)+'/context':null,0,5000);
 const ctx=context.data?.source_id===sourceId?context.data:null,live=siteLiveSummary(ctx);
 const weather=useResource<Weather>('/api/v1/energy/sites/'+encodeURIComponent(siteId)+'/weather',0,300000),received=weather.data?.site_id===siteId?weather.data:null;
 const expired=!!received?.valid_at&&Date.now()-Date.parse(received.valid_at)>90*60000,w=expired?null:received;
 const unavailable=expired||w?.status==='unavailable'||weather.error,pending=unavailable?'暂不可用':w?'资料缺失':'读取中';
 const metric=(name:string,value:number|null,unit:string,pending:string,digits=2)=> <div><dt>{name}</dt><dd className={value===null?'energy-site-unavailable':undefined}>{value===null?pending:<>{fmt(value,digits)} <span>{unit}</span></>}</dd></div>;
 return <>
  <div className="energy-site-live-scope"><strong>本轮模拟</strong><time>{live.asOf?'截至 '+replayTime(live.asOf):'准备中'}</time></div>
  <dl className="energy-site-key-metrics" aria-label="电厂关键指标">{metric('装机容量',capacity,'MW','—',0)}{metric('已揭示出力',live.power,'MW',live.pending)}{metric('累计估算电量',live.energy,'MWh',live.pending)}</dl>
  {(session.error||context.error)&&<p className="energy-site-data-error" role="alert">本轮数据暂不可用，系统将自动重试。</p>}
  <div className="energy-site-live-scope"><strong>当地天气预报</strong><time>{w?.valid_at?localTime(w.valid_at):unavailable?'暂不可用':'读取中'}</time></div>
  <dl className="energy-site-key-metrics" aria-label="电厂所在地天气"><div><dt>天气</dt><dd className="energy-site-condition">{w?.condition||pending}</dd></div>{metric('气温',w?.temperature_c??null,'°C',pending)}{metric('风速',w?.wind_speed_ms??null,'m/s',pending)}</dl>
  <div className="energy-site-weather-source"><a href="https://api.met.no/doc/License" target="_blank" rel="noreferrer">MET Norway · CC BY 4.0</a>{(w?.status==='stale'||!!weather.error)&&<span>更新暂缓</span>}</div>
  {unavailable&&<p className="energy-site-data-error" role="alert">当地天气暂不可用，系统将自动重试。</p>}
 </>;
}
