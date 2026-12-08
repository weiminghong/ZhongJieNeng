import {useEffect,useRef,useState} from 'react';
import {map as createMap,control,tileLayer,marker,divIcon,latLngBounds,type Map as PlantMap,type Marker} from 'leaflet';
import {LocateFixed,ArrowUpRight,Plus,Minus,MapPinned} from 'lucide-react';
import {useResource} from './api';
import EnergyPlantIcon,{plantSymbol} from './EnergyPlantIcon';
import 'leaflet/dist/leaflet.css';
import './styles/energy-business-framework.css';
import './styles/energy-sites.css';

type Site={id:string;name:string;company:string;region:string;capacity_mw:number;market:string;data_status:string;capacity_note:string;location:{latitude:number;longitude:number;precision:'verified'|'area_reference';label:string}};
type Directory={sites:Site[];count:number;default_site:string};
const initialZoom=12,minZoom=2,maxZoom=18;

export default function EnergySites({openBusiness}:{openBusiness:()=>void}){
 const resource=useResource<Directory>('/api/v1/energy/sites'),[chosen,setChosen]=useState(''),[mapError,setMapError]=useState(false),[loaded,setLoaded]=useState(false),[zoom,setZoom]=useState(initialZoom);
 const element=useRef<HTMLDivElement>(null),map=useRef<PlantMap|null>(null),pins=useRef(new Map<string,Marker>()),current=useRef<Site|undefined>(undefined);
 const sites=resource.data?.sites||[],site=sites.find(item=>item.id===chosen)||sites.find(item=>item.id===resource.data?.default_site)||sites[0];current.current=site;
 const totalCapacity=sites.reduce((sum,item)=>sum+item.capacity_mw,0),regions=new Set(sites.map(item=>item.region)).size;
 useEffect(()=>{
  if(!element.current||!sites.length)return;
  const selected=current.current!,container=element.current;
  const m=createMap(container,{scrollWheelZoom:true,touchZoom:true,keyboard:true,zoomControl:false,minZoom,maxZoom}).setView([selected.location.latitude,selected.location.longitude],initialZoom);
  map.current=m;setLoaded(false);setMapError(false);
  const layer=tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',{minZoom,maxZoom,attribution:'Tiles &copy; Esri — Sources: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom',referrerPolicy:'strict-origin-when-cross-origin'}).addTo(m);
  layer.on('tileerror',()=>setMapError(true));layer.on('load',()=>setLoaded(true));
  control.scale({position:'bottomleft',imperial:false}).addTo(m);
  const track=()=>{setZoom(m.getZoom());container.dataset.mapZoom=String(m.getZoom());container.dataset.mapBounds=m.getBounds().toBBoxString();};
  m.on('zoomend moveend resize',track);track();
  const releases:(()=>void)[]=[];
  sites.forEach(item=>{
   const icon=divIcon({className:'energy-plant-marker'+(item.id===selected.id?' is-selected':''),html:plantSymbol,iconSize:[48,48],iconAnchor:[24,24]});
   const pin=marker([item.location.latitude,item.location.longitude],{icon,title:item.name,alt:item.name,keyboard:true}).addTo(m);
   const label=document.createElement('span');label.textContent=item.name+(item.location.precision==='area_reference'?' · 示意位置':'');
   pin.bindTooltip(label,{direction:'top',offset:[0,-20],className:'energy-plant-label'});
   const select=()=>setChosen(item.id);pin.on('click',select);
   const button=pin.getElement();button?.setAttribute('aria-label',item.name+'：查看信息');button?.setAttribute('aria-pressed',String(item.id===selected.id));
   const activate=(event:KeyboardEvent)=>{if(event.key===' '){event.preventDefault();event.stopPropagation();select();}};
   button?.addEventListener('keydown',activate);releases.push(()=>button?.removeEventListener('keydown',activate));pins.current.set(item.id,pin);
  });
  const resize=new ResizeObserver(()=>m.invalidateSize({pan:false}));resize.observe(container);
  return()=>{resize.disconnect();releases.forEach(release=>release());m.remove();map.current=null;pins.current.clear();};
 },[resource.data]);
 useEffect(()=>{pins.current.forEach((pin,id)=>{const selected=id===site?.id;pin.getElement()?.classList.toggle('is-selected',selected);pin.getElement()?.setAttribute('aria-pressed',String(selected));pin.setZIndexOffset(selected?500:0);});},[site?.id,resource.data]);
 const locate=()=>{if(site&&map.current)map.current.setView([site.location.latitude,site.location.longitude],initialZoom);};
 const showAll=()=>{if(map.current&&sites.length)map.current.fitBounds(latLngBounds(sites.map(item=>[item.location.latitude,item.location.longitude])),{padding:[48,48],maxZoom:initialZoom});};
 return <section className="energy-sites energy-map-workspace" aria-label="电厂地图与档案">
  {resource.error?<p className="energy-error" role="alert">{resource.error}</p>:!resource.data?<p role="status">正在读取电厂档案…</p>:!site?<section className="energy-empty-page"><h2>暂无登记电厂</h2><p>完成电厂档案登记后，地图将显示其已核验位置或区域示意。</p></section>:<>
   <section className="energy-site-fixed-information" aria-label="所选电厂信息">
    <header className="energy-site-commandbar"><div className="energy-site-heading"><EnergyPlantIcon/><div><h2>{site.name}</h2><p className="energy-site-aggregate" aria-label="电厂资产汇总"><span><b>{sites.length}</b> 座电厂</span><span>总装机 <b>{totalCapacity.toLocaleString('zh-CN')}</b> MW</span><span>覆盖 <b>{regions}</b> 个地区</span></p></div></div><div className="energy-site-command-actions">{sites.length>1&&<button type="button" onClick={showAll}><MapPinned size={16}/>全部电厂</button>}<button type="button" onClick={locate}><LocateFixed size={16}/>定位电厂</button><button type="button" className="primary-button" onClick={openBusiness}>进入业务<ArrowUpRight size={16}/></button></div></header>
    <dl className="energy-site-field-grid"><div><dt>装机规模</dt><dd>{site.capacity_mw} <small>MW</small></dd></div><div><dt>所在地区</dt><dd>{site.region}</dd></div><div><dt>所属单位</dt><dd>{site.company}</dd></div><div><dt>交易市场</dt><dd>{site.market}</dd></div><div><dt>数据接入</dt><dd>{site.data_status}</dd></div><div><dt>位置说明</dt><dd>{site.location.label}<small>{site.location.precision==='area_reference'?'区域示意，精确位置待核验':'已登记电厂位置'}</small></dd></div></dl>
   </section>
   <section className="energy-site-map-panel" aria-label="电厂空间分布"><div className="energy-site-map-stage"><div ref={element} className="energy-site-map" aria-label="电厂分布交互地图"/><div className="energy-map-zoom-controls" role="group" aria-label="地图缩放"><button type="button" aria-label="放大地图" title="放大地图" disabled={zoom>=maxZoom} onClick={()=>map.current?.zoomIn()}><Plus size={20}/></button><button type="button" aria-label="缩小地图" title="缩小地图" disabled={zoom<=minZoom} onClick={()=>map.current?.zoomOut()}><Minus size={20}/></button></div><div className="energy-map-key"><i/><span>光伏电厂</span><small>{loaded?'街道底图':'底图加载中'}</small></div></div>
    {mapError&&<p className="energy-map-problem" role="status">底图暂未完整加载，电厂信息仍可查看；可缩放地图重新加载可见区域。</p>}<footer><span>{site.location.precision==='area_reference'?'区域示意 · 精确位置待核验':'已登记电厂位置'} · 场站经营数据尚未关联当前预测</span><span>Esri 街道地图</span></footer></section>
  </>}
 </section>;
}