import {useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {map as createMap,popup as createPopup,control,tileLayer,marker,divIcon,latLngBounds,type Map as PlantMap,type Marker,type Popup} from 'leaflet';
import {LocateFixed,ArrowUpRight,Plus,Minus,MapPinned,Search,Loader2,X} from 'lucide-react';
import {useResource} from './api';
import EnergyPlantIcon,{plantSymbol} from './EnergyPlantIcon';
import EnergySiteLiveMetrics,{type SiteDataStatus} from './EnergySiteLiveMetrics';
import {Pages} from './EnergyDetail';
import 'leaflet/dist/leaflet.css';
import './styles/energy-business-framework.css';
import './styles/energy-sites.css';

type Site={id:string;name:string;company:string;region:string;capacity_mw:number;market:string;data_status:string;capacity_note:string;source_mode?:'project_reference'|'synthetic';location:{latitude:number;longitude:number;precision:'verified'|'area_reference';label:string}};
type Directory={sites:Site[];count:number;default_site:string};
const initialZoom=12,minZoom=2,maxZoom=18;
// 省域概览视图留出边距，覆盖浙江陆地及舟山等岛屿；不是行政边界数据。
const zhejiangViewBounds:[[number,number],[number,number]]=[[26.9,117.9],[31.6,123.4]];

function MarkerCard({site,status,close,layout}:{site:Site;status:SiteDataStatus|null;close:()=>void;layout:()=>void}){
 const [tab,setTab]=useState('overview'),id=useId(),tabs=useRef<(HTMLButtonElement|null)[]>([]),choices=[['overview','概况'],['access','数据']];
 useLayoutEffect(()=>layout(),[tab,site.id,layout]);
 return <article className="energy-marker-card" aria-label="地图电厂卡片" onKeyDown={event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}}}><header><h3>{site.name}</h3><button type="button" aria-label="关闭地图卡片" onClick={close}><X size={16}/></button></header><div role="tablist" aria-label="地图卡片内容">{choices.map(([key,name],index)=><button type="button" role="tab" key={key} id={id+'-'+key} aria-controls={id+'-content'} aria-selected={tab===key} tabIndex={tab===key?0:-1} ref={element=>{tabs.current[index]=element;}} onClick={()=>setTab(key)} onKeyDown={event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?1:1-index;setTab(choices[next][0]);tabs.current[next]?.focus();}}>{name}</button>)}</div><dl role="tabpanel" id={id+'-content'} aria-labelledby={id+'-'+tab}>{tab==='overview'?<><div><dt>装机</dt><dd>{site.capacity_mw} MW</dd></div><div><dt>地区</dt><dd>{site.region}</dd></div></>:<><div><dt>业务</dt><dd>{status?.business||'读取中'}</dd></div><div><dt>天气</dt><dd>{status?.weather||'读取中'}</dd></div></>}</dl></article>;
}

export default function EnergySites({openBusiness,sourceId}:{openBusiness:()=>void;sourceId:string}){
 const resource=useResource<Directory>('/api/v1/energy/sites'),[chosen,setChosen]=useState(''),[mapError,setMapError]=useState(false),[loaded,setLoaded]=useState(false),[zoom,setZoom]=useState(initialZoom),[search,setSearch]=useState(''),[resultPage,setResultPage]=useState(0);
 const element=useRef<HTMLDivElement>(null),map=useRef<PlantMap|null>(null),pins=useRef(new Map<string,Marker>()),current=useRef<Site|undefined>(undefined);
 const [cardSite,setCardSite]=useState<Site|null>(null),[cardHost,setCardHost]=useState<HTMLDivElement|null>(null),card=useRef<Popup|null>(null),cardPin=useRef<Marker|null>(null);
 const panel=useRef<HTMLElement|null>(null),searchInput=useRef<HTMLInputElement|null>(null),cardContainer=useRef<HTMLDivElement|null>(null);
 const overview=useRef(true),fittingOverview=useRef(false);
 const [dataStatus,setDataStatus]=useState<SiteDataStatus|null>(null);
 const sites=resource.data?.sites||[],site=sites.find(item=>item.id===chosen)||sites.find(item=>item.id===resource.data?.default_site)||sites[0];current.current=site;
 const matches=sites.filter(item=>item.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())),resultPages=Math.max(1,Math.ceil(matches.length/5)),currentPage=Math.min(resultPage,resultPages-1);
 function closeCard(returnFocus=false){card.current?.remove();setCardSite(null);if(returnFocus)cardPin.current?.getElement()?.focus({preventScroll:true});}
 const panelInsets=()=>{const rect=panel.current?.getBoundingClientRect();return {narrow:window.matchMedia('(max-width:760px)').matches,right:(rect?.width||336)+32,top:(rect?.height||260)+24};};
 const layoutCard=()=>{const focused=document.activeElement as HTMLElement|null,restore=!!focused&&!!cardContainer.current?.contains(focused),m=map.current,info=card.current;if(m&&info){const insets=panelInsets();info.options.autoPanPaddingTopLeft=[12,insets.narrow?Math.min(Math.max(164,insets.top),Math.max(164,m.getSize().y-220)):164];info.options.autoPanPaddingBottomRight=[insets.narrow?12:insets.right,80];info.update();}if(restore&&focused?.isConnected)focused.focus({preventScroll:true});};
 useEffect(()=>{
  if(!element.current||!sites.length)return;
  const selected=current.current!,container=element.current;
  const m=createMap(container,{scrollWheelZoom:true,touchZoom:true,keyboard:true,zoomControl:false,zoomSnap:0.25,minZoom,maxZoom});
  overview.current=true;
  const fitProvince=()=>{const insets=panelInsets();fittingOverview.current=true;m.fitBounds(zhejiangViewBounds,{paddingTopLeft:insets.narrow?[12,Math.min(insets.top,Math.max(12,m.getSize().y-240))]:[20,20],paddingBottomRight:insets.narrow?[12,12]:[insets.right,20],animate:false});fittingOverview.current=false;};
  fitProvince();
  m.on('dragstart zoomstart',()=>{if(!fittingOverview.current)overview.current=false;});
  map.current=m;setLoaded(false);setMapError(false);
  const layer=tileLayer('https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png',{subdomains:'abc',minZoom,maxZoom,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> · <a href="https://www.hotosm.org/" target="_blank" rel="noreferrer">HOT</a>',referrerPolicy:'strict-origin-when-cross-origin'}).addTo(m);
  m.attributionControl.setPrefix(false);
  const failedTiles=new Map<HTMLImageElement,{attempts:number;timer?:number}>();let disposed=false;
  const tileStatus=()=>{if(disposed)return;setMapError([...failedTiles.values()].some(item=>item.attempts===2&&item.timer===undefined));setLoaded(!layer.isLoading()&&!failedTiles.size);};
  layer.on('loading',()=>setLoaded(false));layer.on('load',tileStatus);
  layer.on('tileerror',event=>{const tile=event.tile as HTMLImageElement,retry=failedTiles.get(tile)||{attempts:0,timer:undefined};failedTiles.set(tile,retry);setLoaded(false);if(retry.attempts<2){retry.attempts++;retry.timer=window.setTimeout(()=>{retry.timer=undefined;if(tile.isConnected&&!disposed)tile.src=layer.getTileUrl(event.coords);else failedTiles.delete(tile);},retry.attempts===1?1500:4000);}else tileStatus();});
  layer.on('tileload',event=>{const tile=event.tile as HTMLImageElement,retry=failedTiles.get(tile);if(retry?.timer)window.clearTimeout(retry.timer);failedTiles.delete(tile);tileStatus();});
  layer.on('tileunload',event=>{const tile=event.tile as HTMLImageElement,retry=failedTiles.get(tile);if(retry?.timer)window.clearTimeout(retry.timer);failedTiles.delete(tile);tileStatus();});
  control.scale({position:'bottomleft',imperial:false}).addTo(m);
  const host=document.createElement('div'),info=createPopup({className:'energy-marker-popup',minWidth:240,maxWidth:280,offset:[0,-26],closeButton:false,autoPanPaddingTopLeft:[12,164],autoPanPaddingBottomRight:[12,80],closeOnEscapeKey:false}).setContent(host);card.current=info;cardContainer.current=host;setCardHost(host);
  layoutCard();
  info.on('remove',()=>setCardSite(null));
  const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'&&m.hasLayer(info)){event.preventDefault();event.stopPropagation();closeCard(true);}};container.addEventListener('keydown',escape);
  const track=()=>{setZoom(m.getZoom());container.dataset.mapZoom=String(m.getZoom());container.dataset.mapBounds=m.getBounds().toBBoxString();};
  m.on('zoomend moveend resize',track);track();
  const releases:(()=>void)[]=[];
  sites.forEach(item=>{
   const icon=divIcon({className:'energy-plant-marker'+(item.id===selected.id?' is-selected':''),html:plantSymbol,iconSize:[48,48],iconAnchor:[24,24]});
   const pin=marker([item.location.latitude,item.location.longitude],{icon,title:item.name,alt:item.name,keyboard:true}).addTo(m);
   const label=document.createElement('span');label.textContent=item.name;
   pin.bindTooltip(label,{direction:'top',offset:[0,-20],className:'energy-plant-label'});
   const select=(focus=false)=>{overview.current=false;searchInput.current?.blur();setChosen(item.id);setSearch('');setResultPage(0);setCardSite(item);cardPin.current=pin;pins.current.forEach(other=>other.closeTooltip());info.setLatLng(pin.getLatLng()).openOn(m);requestAnimationFrame(()=>{layoutCard();if(focus)host.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')?.focus({preventScroll:true});});};pin.on('click',event=>select(event.originalEvent?.type.startsWith('key')||false));
   const button=pin.getElement();button?.setAttribute('aria-label',item.name+'：查看信息');button?.setAttribute('aria-pressed',String(item.id===selected.id));
   const activate=(event:KeyboardEvent)=>{if(event.key===' '||event.key==='Enter'){event.preventDefault();event.stopPropagation();select(true);}};
   button?.addEventListener('keydown',activate);releases.push(()=>button?.removeEventListener('keydown',activate));pins.current.set(item.id,pin);
  });
  const resize=new ResizeObserver(()=>{m.invalidateSize({pan:false});if(overview.current)fitProvince();layoutCard();});resize.observe(container);
  const panelResize=new ResizeObserver(()=>layoutCard());if(panel.current)panelResize.observe(panel.current);
  return()=>{disposed=true;failedTiles.forEach(retry=>{if(retry.timer)window.clearTimeout(retry.timer);});failedTiles.clear();resize.disconnect();panelResize.disconnect();releases.forEach(release=>release());container.removeEventListener('keydown',escape);m.remove();map.current=null;card.current=null;cardContainer.current=null;cardPin.current=null;pins.current.clear();};
 },[resource.data]);
 useEffect(()=>{pins.current.forEach((pin,id)=>{const selected=id===site?.id;pin.getElement()?.classList.toggle('is-selected',selected);pin.getElement()?.setAttribute('aria-pressed',String(selected));pin.setZIndexOffset(selected?500:0);});},[site?.id,resource.data]);
 const selectAndLocate=(item:Site)=>{overview.current=false;closeCard();searchInput.current?.blur();setChosen(item.id);setSearch('');setResultPage(0);map.current?.setView([item.location.latitude,item.location.longitude],initialZoom);};
 const locate=()=>{overview.current=false;closeCard();if(site&&map.current)map.current.setView([site.location.latitude,site.location.longitude],initialZoom);};
 const showAll=()=>{overview.current=false;closeCard();if(map.current&&sites.length)map.current.fitBounds(latLngBounds(sites.map(item=>[item.location.latitude,item.location.longitude])),{padding:[48,48],maxZoom:initialZoom});};
 return <section className="energy-sites energy-map-workspace" aria-label="电厂地图与档案">
  {resource.error?<p className="energy-error" role="alert">{resource.error}</p>:!resource.data?<p role="status">正在读取电厂档案…</p>:!site?<section className="energy-empty-page"><h2>暂无登记电厂</h2><p>暂无电厂</p></section>:<>
   <section ref={panel} className="energy-site-fixed-information" aria-label="所选电厂信息">
    <label className="energy-site-name-search"><Search size={16}/><input ref={searchInput} type="search" aria-label="搜索电厂名称" aria-controls="energy-site-search-results" placeholder="搜索电厂" value={search} onChange={event=>{closeCard();setSearch(event.target.value);setResultPage(0);}}/></label>
    {search.trim()&&<section className="energy-site-search" aria-label="电厂名称搜索"><ul id="energy-site-search-results" aria-label="电厂搜索结果">{matches.slice(currentPage*5,currentPage*5+5).map(item=><li key={item.id}><button type="button" aria-label={'选中并定位'+item.name} aria-pressed={site.id===item.id} onClick={()=>selectAndLocate(item)}><strong>{item.name}</strong><LocateFixed size={15}/></button></li>)}</ul>{!matches.length&&<p className="energy-empty" role="status">没有匹配的电厂</p>}{resultPages>1&&<Pages page={currentPage} pages={resultPages} total={matches.length} set={setResultPage}/>}</section>}
    <header className="energy-site-commandbar"><div className="energy-site-heading"><EnergyPlantIcon/><h2>{site.name}</h2></div><p className="energy-site-project-capacity">项目装机 <strong>{site.capacity_mw} MW</strong></p></header>
    <EnergySiteLiveMetrics siteId={site.id} sourceId={sourceId} displayOnly={site.source_mode==='synthetic'} onStatusChange={setDataStatus}/>
    <dl className="energy-site-field-grid"><div><dt>位置</dt><dd>{site.region} · {site.location.label}</dd></div><div><dt>所属单位</dt><dd>{site.company}</dd></div></dl>
    <div className="energy-site-command-actions">{sites.length>1&&<button type="button" onClick={showAll}><MapPinned size={16}/>全部电厂</button>}<button type="button" onClick={locate}><LocateFixed size={16}/>定位电厂</button><button type="button" className="primary-button" onClick={openBusiness}>进入业务<ArrowUpRight size={16}/></button></div>
   </section>
   <section className="energy-site-map-panel" aria-label="电厂空间分布"><div className="energy-site-map-stage"><div ref={element} className="energy-site-map" aria-label="电厂分布交互地图"/><div className="energy-map-zoom-controls" role="group" aria-label="地图缩放"><button type="button" aria-label="放大地图" title="放大地图" disabled={zoom>=maxZoom} onClick={()=>map.current?.zoomIn()}><Plus size={20}/></button><button type="button" aria-label="缩小地图" title="缩小地图" disabled={zoom<=minZoom} onClick={()=>map.current?.zoomOut()}><Minus size={20}/></button></div>{!loaded&&!mapError&&<div className="energy-map-loading" role="status" aria-label="正在加载地图"><Loader2 size={20}/></div>}</div>
    </section>
   {mapError&&<p className="energy-error" role="alert">部分地图暂不可用，请稍后再试。</p>}
  </>}
  {cardSite&&cardHost&&createPortal(<MarkerCard key={cardSite.id} site={cardSite} status={dataStatus?.siteId===cardSite.id?dataStatus:null} close={()=>closeCard(true)} layout={layoutCard}/>,cardHost)}
 </section>;
}
