import {useEffect,useRef,useState} from 'react';
import {map as createMap,tileLayer,marker,divIcon,layerGroup,latLngBounds,type Map as PlantMap} from 'leaflet';
import {Building2,LocateFixed,MapPinned,ArrowUpRight,Layers} from 'lucide-react';
import {useResource} from './api';
import {Pages} from './EnergyDetail';
import EnergyPlantIcon,{plantSymbol} from './EnergyPlantIcon';
import 'leaflet/dist/leaflet.css';
import './styles/energy-business-framework.css';

type Site={id:string;name:string;company:string;region:string;capacity_mw:number;market:string;data_status:string;capacity_note:string;location:{latitude:number;longitude:number;precision:'verified'|'area_reference';label:string}};
type Directory={sites:Site[];count:number;default_site:string};
export default function EnergySites({openBusiness}:{openBusiness:()=>void}){
 const resource=useResource<Directory>('/api/v1/energy/sites'),[chosen,setChosen]=useState(''),[mapError,setMapError]=useState(false),[loaded,setLoaded]=useState(false),[search,setSearch]=useState(''),[page,setPage]=useState(0);
 const element=useRef<HTMLDivElement>(null),map=useRef<PlantMap|null>(null),current=useRef<Site|undefined>(undefined);
 const sites=resource.data?.sites||[],site=sites.find(s=>s.id===chosen)||sites[0];current.current=site;
 const filtered=sites.filter(s=>(s.name+s.region+s.company).includes(search.trim())),pages=Math.max(1,Math.ceil(filtered.length/5));
 useEffect(()=>setPage(p=>Math.min(p,pages-1)),[pages]);
 useEffect(()=>{if(!element.current||!sites.length)return;const s=current.current!;const m=createMap(element.current,{scrollWheelZoom:false}).setView([s.location.latitude,s.location.longitude],12);map.current=m;setLoaded(false);setMapError(false);
  const layer=tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',{maxZoom:18,attribution:'Tiles &copy; Esri — Sources: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom',referrerPolicy:'strict-origin-when-cross-origin'}).addTo(m);
  layer.on('tileerror',()=>setMapError(true));layer.on('load',()=>setLoaded(true));const pins=layerGroup().addTo(m);
  sites.forEach(s=>{const icon=divIcon({className:'energy-plant-marker',html:plantSymbol,iconSize:[48,48],iconAnchor:[24,40]});const pin=marker([s.location.latitude,s.location.longitude],{icon,title:s.name,alt:s.name,keyboard:true}).addTo(pins);const label=document.createElement('span');label.textContent=s.name+(s.location.precision==='area_reference'?' · 示意位置':'');pin.bindTooltip(label,{permanent:true,direction:'bottom',offset:[0,12],className:'energy-plant-label'});pin.on('click',()=>setChosen(s.id));});
  if(sites.length>1)m.fitBounds(latLngBounds(sites.map(s=>[s.location.latitude,s.location.longitude])),{padding:[50,50],maxZoom:12});
  const resize=new ResizeObserver(()=>m.invalidateSize());resize.observe(element.current);return()=>{resize.disconnect();m.remove();map.current=null;};
 },[resource.data]);
 useEffect(()=>{if(site&&map.current)map.current.panTo([site.location.latitude,site.location.longitude]);},[site?.id]);
 const locate=()=>{if(site&&map.current)map.current.setView([site.location.latitude,site.location.longitude],12);};
 return <section className="energy-sites" aria-label="电厂地图与档案">
  <div className="energy-site-summary" aria-label="电厂资产摘要"><div><Building2 size={19}/><span>登记电厂<strong>{sites.length}<small>座</small></strong></span></div><div><EnergyPlantIcon/><span>登记装机<strong>{sites.reduce((sum,s)=>sum+s.capacity_mw,0).toLocaleString('zh-CN')}<small>MW</small></strong></span></div><div><MapPinned size={19}/><span>位置核验<strong>{sites.filter(s=>s.location.precision==='verified').length}<small>已核验 · 其余为区域示意</small></strong></span></div></div>
  {resource.error?<p className="energy-error" role="alert">{resource.error}</p>:!resource.data?<p role="status">正在读取电厂档案…</p>:!sites.length?<section className="energy-empty-page"><h2>暂无登记电厂</h2><p>完成电厂档案登记后，地图将显示其已核验位置或区域示意。</p></section>:<div className="energy-site-layout">
   <aside className="energy-site-directory" aria-label="电厂目录"><header><h2>电厂目录</h2><span>{sites.length} 座</span></header>{sites.length>5&&<input type="search" aria-label="搜索电厂" placeholder="搜索电厂或地区" value={search} onChange={e=>{setSearch(e.target.value);setPage(0);}}/>}<div className="energy-site-directory-items">{filtered.slice(page*5,page*5+5).map(s=><button type="button" key={s.id} aria-pressed={site?.id===s.id} onClick={()=>setChosen(s.id)}><EnergyPlantIcon/><strong>{s.name}</strong><span>{s.region}</span><small>{s.capacity_mw} MW · {s.location.precision==='area_reference'?'区域示意':'位置已核验'}</small></button>)}</div>{!filtered.length&&<p className="energy-muted">没有匹配的电厂。</p>}{filtered.length>5&&<Pages page={page} pages={pages} total={filtered.length} set={setPage}/>}<footer><span>档案与地图联动</span><p>点选目录或地图图标，查看同一电厂的登记资料。</p></footer></aside>
   <section className="energy-site-map-panel" aria-label="电厂空间分布"><header className="energy-map-toolbar"><div><Layers size={16}/><h2>电厂空间分布</h2></div><button type="button" onClick={locate}><LocateFixed size={16}/>定位所选电厂</button></header><div className="energy-site-map-stage"><div ref={element} className="energy-site-map" aria-label="电厂分布交互地图"/><div className="energy-map-key"><i/><span>光伏电厂</span><small>{loaded?'街道底图': '底图加载中'}</small></div></div>{mapError&&<p className="energy-map-problem" role="status">底图暂未完整加载，电厂档案仍可查看；可缩放地图重新加载可见区域。</p>}<footer><span>{site?.location.precision==='area_reference'?'区域示意 · 精确位置待核验':'已登记电厂位置'}</span><span>Esri 街道地图</span></footer></section>
   <aside className="energy-site-profile" aria-label="所选电厂档案"><header className="energy-site-profile-heading"><h2>电厂档案</h2><span>登记资料</span></header><div className="energy-site-title"><EnergyPlantIcon/><div><span>首期示范电厂</span><h3>{site?.name}</h3></div></div><dl><div><dt>装机规模</dt><dd>{site?.capacity_mw} <small>MW</small><span>{site?.capacity_note}</span></dd></div><div><dt>所在地区</dt><dd>{site?.region}</dd></div><div><dt>所属单位</dt><dd>{site?.company}</dd></div><div><dt>交易市场</dt><dd>{site?.market}</dd></div><div><dt>数据接入</dt><dd>{site?.data_status}</dd></div></dl><button type="button" className="primary-button" onClick={openBusiness}>进入业务工作台<ArrowUpRight size={16}/></button><p className="energy-muted">当前预测使用公开市场研究资料，尚未与本电厂经营数据关联。</p></aside>
  </div>}
 </section>;
}
