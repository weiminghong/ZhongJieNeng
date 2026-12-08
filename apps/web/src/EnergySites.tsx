import {useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {map as createMap,popup as createPopup,tileLayer,marker,divIcon,layerGroup,latLngBounds,type Map as PlantMap,type Popup,type Marker} from 'leaflet';
import {LocateFixed,ArrowUpRight,FileText,X} from 'lucide-react';
import {createPortal} from 'react-dom';
import {useResource} from './api';
import BusinessSelect from './BusinessSelect';
import EnergyPlantIcon,{plantSymbol} from './EnergyPlantIcon';
import 'leaflet/dist/leaflet.css';
import './styles/energy-business-framework.css';
import './styles/energy-sites.css';

type Site={id:string;name:string;company:string;region:string;capacity_mw:number;market:string;data_status:string;capacity_note:string;location:{latitude:number;longitude:number;precision:'verified'|'area_reference';label:string}};
type Directory={sites:Site[];count:number;default_site:string};

function SiteInformation({site,showProfile,close}:{site:Site;showProfile:(site:Site)=>void;close:()=>void}){
 const [tab,setTab]=useState('overview'),id=useId(),tabs=useRef<(HTMLButtonElement|null)[]>([]);
 const choices=[['overview','概况'],['access','接入']];
 return <article className="energy-site-information energy-site-hover-card" aria-label="电厂信息">
  <header><h3>{site.name}</h3><button type="button" aria-label="关闭电厂信息" onClick={close}><X size={16}/></button></header>
  <div className="energy-site-info-tabs" role="tablist" aria-label="电厂信息分类">{choices.map(([key,name],index)=><button type="button" key={key} ref={element=>{tabs.current[index]=element;}} role="tab" id={id+'-'+key} aria-controls={id+'-panel'} aria-selected={tab===key} tabIndex={tab===key?0:-1} onClick={()=>setTab(key)} onKeyDown={event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?choices.length-1:(index+(event.key==='ArrowRight'?1:-1)+choices.length)%choices.length;setTab(choices[next][0]);tabs.current[next]?.focus();}}>{name}</button>)}</div>
  <div role="tabpanel" id={id+'-panel'} aria-labelledby={id+'-'+tab} tabIndex={0}><dl>{tab==='overview'?<><div><dt>装机</dt><dd>{site.capacity_mw} <small>MW</small></dd></div><div><dt>地区</dt><dd>{site.region}</dd></div><div><dt>位置</dt><dd>{site.location.precision==='area_reference'?'区域示意 · 待核验':'已登记位置'}</dd></div></>:<><div><dt>市场</dt><dd>{site.market}</dd></div><div><dt>接入</dt><dd>{site.data_status}</dd></div></>}</dl></div>
  <button type="button" className="energy-site-info-profile" onClick={()=>showProfile(site)}>查看完整档案<ArrowUpRight size={14}/></button>
 </article>;
}

export default function EnergySites({openBusiness}:{openBusiness:()=>void}){
 const resource=useResource<Directory>('/api/v1/energy/sites'),[chosen,setChosen]=useState(''),[mapError,setMapError]=useState(false),[loaded,setLoaded]=useState(false);
 const [popupSite,setPopupSite]=useState<Site|null>(null),[popupTarget,setPopupTarget]=useState<HTMLDivElement|null>(null),[mobileInformation,setMobileInformation]=useState(false),[profileOpen,setProfileOpen]=useState(false);
 const [compactMap,setCompactMap]=useState(()=>window.matchMedia('(max-width:760px)').matches);
 const element=useRef<HTMLDivElement>(null),map=useRef<PlantMap|null>(null),information=useRef<Popup|null>(null),activePin=useRef<Marker|null>(null),current=useRef<Site|undefined>(undefined);
 const pinned=useRef(false),ignoreFocus=useRef(false),closeTimer=useRef<ReturnType<typeof setTimeout>|null>(null),profileHeading=useRef<HTMLHeadingElement>(null),profileButton=useRef<HTMLButtonElement>(null),focusProfile=useRef(false),mobileCard=useRef<HTMLDivElement>(null);
 const sites=resource.data?.sites||[],site=sites.find(item=>item.id===chosen)||sites.find(item=>item.id===resource.data?.default_site)||sites[0];current.current=site;
 const totalCapacity=sites.reduce((sum,item)=>sum+item.capacity_mw,0),regions=new Set(sites.map(item=>item.region)).size;
 function cancelClose(){if(closeTimer.current){clearTimeout(closeTimer.current);closeTimer.current=null;}}
 function closeInformation(returnFocus=false){cancelClose();pinned.current=false;information.current?.remove();setMobileInformation(false);if(returnFocus){ignoreFocus.current=true;activePin.current?.getElement()?.focus({preventScroll:true});ignoreFocus.current=false;}}
 function scheduleClose(){cancelClose();closeTimer.current=setTimeout(()=>{const popup=information.current?.getElement();if(!pinned.current&&!popup?.contains(document.activeElement)&&document.activeElement!==activePin.current?.getElement())closeInformation();},220);}
 function showProfile(selected:Site){setChosen(selected.id);closeInformation();focusProfile.current=true;setProfileOpen(true);}
 useLayoutEffect(()=>{if(profileOpen&&focusProfile.current){focusProfile.current=false;profileHeading.current?.focus({preventScroll:true});profileHeading.current?.scrollIntoView({block:'nearest'});}},[profileOpen,site?.id]);
 useLayoutEffect(()=>{if(mobileInformation)mobileCard.current?.scrollIntoView({block:'nearest'});},[mobileInformation]);
 useEffect(()=>{const query=window.matchMedia('(max-width:760px)'),changed=()=>{setCompactMap(query.matches);closeInformation();};query.addEventListener('change',changed);return()=>query.removeEventListener('change',changed);},[]);
 useEffect(()=>{if(!element.current||!sites.length)return;const selected=current.current!;const m=createMap(element.current,{scrollWheelZoom:false}).setView([selected.location.latitude,selected.location.longitude],12);map.current=m;setLoaded(false);setMapError(false);
  const layer=tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',{maxZoom:18,attribution:'Tiles &copy; Esri — Sources: Esri, DeLorme, NAVTEQ, USGS, Intermap, iPC, NRCAN, Esri Japan, METI, Esri China (Hong Kong), Esri (Thailand), TomTom',referrerPolicy:'strict-origin-when-cross-origin'}).addTo(m);
  layer.on('tileerror',()=>setMapError(true));layer.on('load',()=>setLoaded(true));const pins=layerGroup().addTo(m);
  const host=document.createElement('div'),info=createPopup({className:'energy-site-popup',maxWidth:300,minWidth:260,offset:[0,-28],closeButton:false,autoPan:false,closeOnEscapeKey:false}).setContent(host);information.current=info;setPopupTarget(host);
  host.onmouseenter=cancelClose;host.onmouseleave=scheduleClose;host.addEventListener('focusin',cancelClose);host.addEventListener('focusout',scheduleClose);
  const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'&&(m.hasLayer(info)||pinned.current)){event.preventDefault();event.stopPropagation();closeInformation(true);}};
  const mapElement=element.current;mapElement.addEventListener('keydown',escape);
  const releases:(()=>void)[]=[];
  sites.forEach(item=>{const icon=divIcon({className:'energy-plant-marker',html:plantSymbol,iconSize:[48,48],iconAnchor:[24,24]});const pin=marker([item.location.latitude,item.location.longitude],{icon,title:item.name,alt:item.name,keyboard:true}).addTo(pins);
   const label=document.createElement('span');label.textContent=item.name+(item.location.precision==='area_reference'?' · 示意位置':'');pin.bindTooltip(label,{permanent:true,direction:'bottom',offset:[0,22],className:'energy-plant-label'});
   const show=(keep=false)=>{cancelClose();pinned.current=keep;activePin.current=pin;setChosen(item.id);setPopupSite(item);if(window.matchMedia('(max-width:760px)').matches){setMobileInformation(true);return;}info.setLatLng(pin.getLatLng()).openOn(m);requestAnimationFrame(()=>{info.update();if(keep)host.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')?.focus({preventScroll:true});});};
   pin.on('mouseover',()=>show());pin.on('mouseout',scheduleClose);pin.on('click',()=>show(true));const button=pin.getElement();button?.setAttribute('aria-label',item.name+'：查看电厂信息');
   const focus=()=>{if(!ignoreFocus.current)show();},blur=()=>scheduleClose(),activate=(event:KeyboardEvent)=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();event.stopPropagation();show(true);}};
   button?.addEventListener('focus',focus);button?.addEventListener('blur',blur);button?.addEventListener('keydown',activate);releases.push(()=>{button?.removeEventListener('focus',focus);button?.removeEventListener('blur',blur);button?.removeEventListener('keydown',activate);});
  });
  m.on('click',()=>closeInformation());
  if(sites.length>1)m.fitBounds(latLngBounds(sites.map(item=>[item.location.latitude,item.location.longitude])),{padding:[64,64],maxZoom:12});
  const resize=new ResizeObserver(()=>{m.invalidateSize({pan:false});if(m.hasLayer(info))info.update();});resize.observe(mapElement);
  return()=>{cancelClose();resize.disconnect();releases.forEach(release=>release());mapElement.removeEventListener('keydown',escape);host.onmouseenter=null;host.onmouseleave=null;host.removeEventListener('focusin',cancelClose);host.removeEventListener('focusout',scheduleClose);m.remove();map.current=null;information.current=null;activePin.current=null;};
 },[resource.data]);
 useEffect(()=>{const frame=requestAnimationFrame(()=>information.current?.update());return()=>cancelAnimationFrame(frame);},[popupSite]);
 const locate=()=>{if(site&&map.current){closeInformation();map.current.setView([site.location.latitude,site.location.longitude],12);}};
 const selectSite=(id:string)=>{setChosen(id);closeInformation();const selected=sites.find(item=>item.id===id);if(selected)map.current?.setView([selected.location.latitude,selected.location.longitude],12);};
 return <section className="energy-sites energy-map-workspace" aria-label="电厂地图与档案">
  {resource.error?<p className="energy-error" role="alert">{resource.error}</p>:!resource.data?<p role="status">正在读取电厂档案…</p>:!site?<section className="energy-empty-page"><h2>暂无登记电厂</h2><p>完成电厂档案登记后，地图将显示其已核验位置或区域示意。</p></section>:<>
   <header className="energy-site-commandbar"><div className="energy-site-heading"><EnergyPlantIcon/><div>{sites.length>1?<BusinessSelect aria-label="选择电厂" value={site.id} onChange={event=>selectSite(event.target.value)}>{sites.map(item=><option value={item.id} key={item.id}>{item.name}</option>)}</BusinessSelect>:<h2>{site.name}</h2>}<p className="energy-site-aggregate" aria-label="电厂资产汇总"><span><b>{sites.length}</b> 座电厂</span><span>总装机 <b>{totalCapacity.toLocaleString('zh-CN')}</b> MW</span><span>覆盖 <b>{regions}</b> 个地区</span></p></div></div><div className="energy-site-command-actions"><button type="button" ref={profileButton} aria-expanded={profileOpen} aria-controls="energy-site-top-profile" onClick={()=>{if(profileOpen)setProfileOpen(false);else showProfile(site);}}><FileText size={16}/>电厂档案</button><button type="button" onClick={locate}><LocateFixed size={16}/>定位电厂</button><button type="button" className="primary-button" onClick={openBusiness}>进入业务<ArrowUpRight size={16}/></button></div></header>
   {profileOpen&&<section id="energy-site-top-profile" className="energy-site-top-profile" aria-label="电厂完整档案" onKeyDown={event=>{if(event.key==='Escape'){setProfileOpen(false);profileButton.current?.focus({preventScroll:true});}}}><header><h3 ref={profileHeading} tabIndex={-1}>电厂档案 · {site.name}</h3><button type="button" aria-label="收起电厂档案" onClick={()=>{setProfileOpen(false);profileButton.current?.focus({preventScroll:true});}}><X size={16}/></button></header><dl><div><dt>装机规模</dt><dd>{site.capacity_mw} MW<small>{site.capacity_note}</small></dd></div><div><dt>所在地区</dt><dd>{site.region}</dd></div><div><dt>所属单位</dt><dd>{site.company}</dd></div><div><dt>交易市场</dt><dd>{site.market}</dd></div><div><dt>数据接入</dt><dd>{site.data_status}</dd></div><div><dt>位置说明</dt><dd>{site.location.label}<small>{site.location.precision==='area_reference'?'项目区域示意，厂区精确位置待确认':'已登记电厂位置'}</small></dd></div></dl><p>当前量价预测、方案与复盘使用公开市场研究资料，尚未与本电厂经营数据关联。</p></section>}
   <section className="energy-site-map-panel" aria-label="电厂空间分布"><div className="energy-site-map-stage"><div ref={element} className="energy-site-map" aria-label="电厂分布交互地图"/><div className="energy-map-key"><i/><span>光伏电厂</span><small>{loaded?'街道底图':'底图加载中'}</small></div></div>
    {compactMap&&mobileInformation&&popupSite&&<div ref={mobileCard} className="energy-site-mobile-information" onKeyDown={event=>{if(event.key==='Escape'){event.preventDefault();closeInformation(true);}}}><SiteInformation key={popupSite.id} site={popupSite} showProfile={showProfile} close={()=>closeInformation(true)}/></div>}
    {mapError&&<p className="energy-map-problem" role="status">底图暂未完整加载，电厂档案仍可查看；可缩放地图重新加载可见区域。</p>}<footer><span>{site.location.precision==='area_reference'?'区域示意 · 精确位置待核验':'已登记电厂位置'}</span><span>Esri 街道地图</span></footer></section>
  </>}
  {popupTarget&&popupSite&&!compactMap&&createPortal(<SiteInformation key={popupSite.id} site={popupSite} showProfile={showProfile} close={()=>closeInformation(true)}/>,popupTarget)}
 </section>;
}
