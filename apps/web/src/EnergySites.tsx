import {useEffect,useRef,useState} from 'react';
import {map as createMap,tileLayer,marker,divIcon,layerGroup,latLngBounds,type Map as PlantMap} from 'leaflet';
import {useResource} from './api';
import BusinessSelect from './BusinessSelect';
import EnergyPlantIcon,{plantSymbol} from './EnergyPlantIcon';
import 'leaflet/dist/leaflet.css';
import './styles/energy-business-framework.css';

type Site={id:string;name:string;company:string;region:string;capacity_mw:number;market:string;data_status:string;capacity_note:string;location:{latitude:number;longitude:number;precision:'verified'|'area_reference';label:string}};
type Directory={sites:Site[];count:number;default_site:string};
export default function EnergySites({openBusiness}:{openBusiness:()=>void}){
 const resource=useResource<Directory>('/api/v1/energy/sites'),[chosen,setChosen]=useState(''),[mapError,setMapError]=useState(false);
 const element=useRef<HTMLDivElement>(null),map=useRef<PlantMap|null>(null),current=useRef<Site|undefined>(undefined);
 const sites=resource.data?.sites||[],site=sites.find(s=>s.id===chosen)||sites[0];current.current=site;
 useEffect(()=>{if(!element.current||!sites.length)return;const s=current.current!;const m=createMap(element.current,{scrollWheelZoom:false}).setView([s.location.latitude,s.location.longitude],12);map.current=m;
  const layer=tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',{maxZoom:18,attribution:'Tiles &copy; Esri — Sources: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom',referrerPolicy:'strict-origin-when-cross-origin'}).addTo(m);
  layer.on('tileerror',()=>setMapError(true));const pins=layerGroup().addTo(m);
  sites.forEach(s=>{const icon=divIcon({className:'energy-plant-marker',html:plantSymbol,iconSize:[48,48],iconAnchor:[24,40]});const pin=marker([s.location.latitude,s.location.longitude],{icon,title:s.name,alt:s.name,keyboard:true}).addTo(pins);const label=document.createElement('span');label.textContent=s.name+(s.location.precision==='area_reference'?' · 示意位置':'');pin.bindTooltip(label,{permanent:true,direction:'bottom',offset:[0,12],className:'energy-plant-label'});pin.on('click',()=>setChosen(s.id));});
  if(sites.length>1)m.fitBounds(latLngBounds(sites.map(s=>[s.location.latitude,s.location.longitude])),{padding:[50,50],maxZoom:12});
  const resize=new ResizeObserver(()=>m.invalidateSize());resize.observe(element.current);return()=>{resize.disconnect();m.remove();map.current=null;};
 },[resource.data]);
 useEffect(()=>{if(site&&map.current)map.current.panTo([site.location.latitude,site.location.longitude]);},[site?.id]);
 return <section className="energy-sites" aria-label="电厂地图与档案"><header className="energy-framework-heading"><div><h2>电厂分布</h2><p>从电厂进入预测、方案与复盘</p></div>{sites.length>1&&<label>选择电厂<BusinessSelect aria-label="选择电厂" value={site?.id||''} onChange={e=>setChosen(e.target.value)}>{sites.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</BusinessSelect></label>}<span>{resource.data?.count||0} 个电厂</span></header>
  {resource.error?<p className="energy-error" role="alert">{resource.error}</p>:!resource.data?<p role="status">正在读取电厂档案…</p>:<div className="energy-site-layout"><section className="energy-site-map-panel"><div ref={element} className="energy-site-map" aria-label="电厂分布交互地图"/>{mapError&&<p className="energy-map-problem" role="status">底图暂未完整加载，电厂档案仍可查看。</p>}<footer>{site?.location.precision==='area_reference'?'项目区域示意，厂区精确位置待确认':'已登记电厂位置'}<span>点击图标查看电厂</span></footer></section><aside className="energy-site-profile"><div className="energy-site-title"><EnergyPlantIcon/><div><span>首期示范电厂</span><h3>{site?.name}</h3></div></div><dl><div><dt>装机规模</dt><dd>{site?.capacity_mw} <small>MW</small><span>{site?.capacity_note}</span></dd></div><div><dt>所在地区</dt><dd>{site?.region}</dd></div><div><dt>所属单位</dt><dd>{site?.company}</dd></div><div><dt>交易市场</dt><dd>{site?.market}</dd></div><div><dt>数据接入</dt><dd>{site?.data_status}</dd></div></dl><button type="button" className="primary-button" onClick={openBusiness}>进入业务工作台</button><p className="energy-muted">当前工作台保留公开数据研究原型，场站接入后逐步关联。</p></aside></div>}
 </section>;
}
