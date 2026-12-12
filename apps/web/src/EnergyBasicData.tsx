import {PlotCaption} from './ChartZoom';
import {lineWash} from './energyChartLayers';
import {useEffect,useMemo,useState,type CSSProperties} from 'react';
import type {EChartsOption} from 'echarts';
import Chart,{baseOption,color} from './Chart';
import {fmt,useResource} from './api';
import './styles/energy-basic-data.css';
import EnergyDataManagement from './EnergyDataManagement';
import EnergyPartnerIntake from './EnergyPartnerIntake';

type Topic='weather'|'renewables'|'load'|'forecasts'|'prices';
type Row={start:string;end:string;values:Record<string,number|null>;hidden:string[]};
type History={start:string;end:string;available_start:string;available_end:string;observed_until:string;rows:Row[]};
type ViewState={start:string;end:string;topic:Topic;entity:'solar'|'wind';part:string;selected:string};
type Props={sourceId:string;startDay?:string;endDay?:string;focus?:{start:string;group:string};back?:()=>void};
const topics:[Topic,string][]=[['weather','天气'],['renewables','光伏与风电'],['load','系统负荷'],['forecasts','源预报'],['prices','价格分项']];
const products=[['da','日前源预报'],['hasp','小时前源预报'],['rtd','实时调度源预报'],['rtpd','短时调度源预报']];
const parts=[['','总价'],['_energy','能量'],['_congestion','拥塞'],['_loss','损耗'],['_ghg','温室气体']];
const names:Record<string,[string,string]>={temperature_2m:['气温','°C'],cloud_cover:['云量','%'],shortwave_radiation:['总短波辐射','W/m²'],direct_radiation:['直接辐射','W/m²'],diffuse_radiation:['散射辐射','W/m²'],wind_speed_10m:['风速','km/h'],solar_actual_mw:['光伏功率','MW'],wind_actual_mw:['风电功率','MW'],load_actual_mw:['系统负荷','MW'],load_da_forecast_mw:['日前负荷源预报','MW']};
for(const entity of ['solar','wind'])for(const [key,name]of products)names[entity+'_'+key+'_forecast_mw']=[name,'MW'];
for(const [suffix,name]of parts){names['dam_lmp'+suffix]=['日前'+name,'美元/MWh'];names['rt_lmp'+suffix]=['实时'+name+'均价','美元/MWh'];}
const titles:Record<Topic,string>={weather:'历史天气',renewables:'光伏与风电历史',load:'系统负荷历史',forecasts:'各类源预报历史',prices:'价格与分项历史'};
const dayOffset=(day:string,offset:number)=>{const value=new Date(day+'T00:00:00Z');value.setUTCDate(value.getUTCDate()+offset);return value.toISOString().slice(0,10)};
const validDay=(day:unknown):day is string=>typeof day==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(day)&&Number.isFinite(Date.parse(day));
const initialTopic=(group:string):Topic=>/天气|气象|weather/.test(group)?'weather':/负荷|load/.test(group)?'load':/价格|price/.test(group)?'prices':/预报|forecast/.test(group)?'forecasts':/光伏|风电|power/.test(group)?'renewables':'weather';
function initial({sourceId,startDay,endDay,focus}:Props):ViewState{
 const end=focus?.start.slice(0,10)||(endDay?([startDay||endDay,dayOffset(endDay,-1)].sort().at(-1)!):'');
 const start=focus?end:end?([startDay||dayOffset(end,-6),dayOffset(end,-6)].sort().at(-1)!):'';
 const fallback:ViewState={start,end,topic:initialTopic(focus?.group||''),entity:'solar',part:'',selected:focus?.start||''};
 if(focus||typeof window==='undefined')return fallback;
 try{const saved=JSON.parse(sessionStorage.getItem('energy-basic-data:'+sourceId)||'null');if(saved&&validDay(saved.start)&&validDay(saved.end)&&topics.some(([key])=>key===saved.topic)&&['solar','wind'].includes(saved.entity)&&parts.some(([key])=>key===saved.part))return {...fallback,...saved};}catch{/* Local view preferences are optional. */}
 return fallback;
}
const timeLabel=(value:string)=>value.slice(5,16).replace('T',' ');

export default function EnergyBasicData(props:Props){
 const [section,setSection]=useState<'charts'|'management'|'partner'>('charts');
 const [view,setView]=useState<ViewState>(()=>initial(props));
 const query=new URLSearchParams({source_id:props.sourceId,...(view.start?{start:view.start}:{}),...(view.end?{end:view.end}:{})});
 const resource=useResource<History>(props.sourceId&&section==='charts'?'/api/v1/energy/source-history?'+query:null,0,view.end===props.endDay?30000:0);
 const rows=resource.error?[]:resource.data?.rows||[];
 const point=rows.find(row=>row.start===view.selected)||rows.find(row=>row.start.slice(0,10)===view.end&&row.start.slice(11,16)==='20:00')||rows.at(-1);
 useEffect(()=>{if(point&&view.selected!==point.start)setView(current=>({...current,selected:point.start}));},[point?.start]);
 useEffect(()=>{try{if(props.sourceId)sessionStorage.setItem('energy-basic-data:'+props.sourceId,JSON.stringify(view));}catch{/* Browsing works without saved preferences. */}},[props.sourceId,view]);
 const keys=useMemo(()=>view.topic==='weather'?['temperature_2m','cloud_cover','shortwave_radiation','direct_radiation','diffuse_radiation','wind_speed_10m']:view.topic==='load'?['load_actual_mw','load_da_forecast_mw']:view.topic==='prices'?['dam_lmp'+view.part,'rt_lmp'+view.part]:[view.entity+'_actual_mw',...(view.topic==='forecasts'?products:[products[0]]).map(([key])=>view.entity+'_'+key+'_forecast_mw')],[view.topic,view.entity,view.part]);
 const plots:[string,string[],string][]=view.topic==='weather'?[['辐射',['shortwave_radiation','direct_radiation','diffuse_radiation'],'W/m²'],['气温',['temperature_2m'],'°C'],['云量',['cloud_cover'],'%'],['风速',['wind_speed_10m'],'km/h']]:[[view.topic==='load'?'系统负荷与日前源预报':view.topic==='prices'?'日前与实时价格':view.entity==='solar'?'光伏功率与源预报':'风电功率与源预报',keys,view.topic==='prices'?'美元/MWh':'MW']];
 const choose=(index:number)=>{if(rows[index])setView(current=>({...current,selected:rows[index].start}))};
 const options=(series:string[],unit:string):EChartsOption=>({
  ...baseOption(),animation:false,color:['chart-model','chart-price','chart-actual','chart-human','chart-spread'].map(color),
  grid:{left:48,right:16,top:14,bottom:36},legend:{show:false},
  tooltip:{...baseOption().tooltip,trigger:'axis',valueFormatter:value=>typeof value==='number'?fmt(value)+' '+unit:'—'},
  xAxis:{type:'category',data:rows.map(row=>timeLabel(row.start)),boundaryGap:false,axisTick:{show:false},axisLine:{lineStyle:{color:color('outline')}},axisLabel:{hideOverlap:true,formatter:value=>String(value).replace(' ','\n'),color:color('on-surface-variant'),fontSize:11}},
  yAxis:{type:'value',min:series[0]==='cloud_cover'?0:undefined,max:series[0]==='cloud_cover'?100:undefined,scale:view.topic==='prices',splitNumber:3,axisLabel:{hideOverlap:true,fontSize:11,color:color('on-surface-variant')},splitLine:{lineStyle:{color:color('chart-grid'),type:'solid'}}},
  series:series.map((key,index)=>({type:'line',name:names[key][0],data:rows.map(row=>row.values[key]??null),connectNulls:false,showSymbol:true,symbol:'circle',symbolSize:(_v:unknown,p:{dataIndex:number})=>rows[p.dataIndex]?.start===point?.start?7:((rows[p.dataIndex-1]?.values[key]??null)===null&&(rows[p.dataIndex+1]?.values[key]??null)===null?5:0),lineStyle:{width:index===0?2.45:1.85,type:key.includes('actual')?'dashed':'solid'},areaStyle:index===0&&series.length===1?lineWash('chart-model'):undefined,markLine:index===0&&point?{silent:true,symbol:'none',label:{show:false},lineStyle:{color:color('primary'),width:1.2,type:'dashed'},data:[{xAxis:timeLabel(point.start)}]}:undefined})),
 });
 const displayed=(key:string)=>point?.hidden.includes(key)?'尚未揭示':point?.values[key]===null||point?.values[key]===undefined?'—':fmt(point.values[key],2);
 const period=(days:number)=>{const end=view.end||resource.data?.end;if(end)setView(current=>({...current,end,start:[props.startDay||dayOffset(end,1-days),dayOffset(end,1-days)].sort().at(-1)!}))};
 return <section className="energy-basic-data" data-section={section} aria-label="基础数据图表">
  {props.back&&<button className="energy-text-button" onClick={props.back}>返回原分析位置</button>}
  <nav className="energy-tabs energy-data-sections" aria-label="运行数据内容"><button aria-current={section==='charts'?'page':undefined} onClick={()=>setSection('charts')}>数据图表</button><button aria-current={section==='management'?'page':undefined} onClick={()=>setSection('management')}>历史管理</button><button aria-current={section==='partner'?'page':undefined} onClick={()=>setSection('partner')}>合作方接入</button></nav>{section!=='partner'&&<div className="energy-basic-toolbar business-data-controls">{section==='charts'&&<nav aria-label="数据类别">{topics.map(([key,name])=><button key={key} aria-pressed={view.topic===key} onClick={()=>setView(current=>({...current,topic:key}))}>{name}</button>)}</nav>}<div className="energy-basic-range"><span>{section==='charts'?'查看范围':'管理日期'}</span>{section==='charts'&&<><input aria-label="历史范围开始日期" type="date" min={props.startDay} max={props.endDay} value={view.start} onChange={event=>setView(current=>({...current,start:event.target.value}))}/><span>至</span></>}<input aria-label="历史范围结束日期" type="date" min={props.startDay} max={props.endDay} value={view.end} onChange={event=>setView(current=>({...current,end:event.target.value,start:current.start>event.target.value?event.target.value:current.start}))}/>{section==='charts'&&[1,7,30].map(days=><button key={days} aria-pressed={validDay(view.start)&&validDay(view.end)&&Date.parse(view.end)-Date.parse(view.start)===(days-1)*86400000} onClick={()=>period(days)}>{days}天</button>)}</div></div>}
  {section==='charts'&&resource.error&&<p role="alert" className="energy-error">{resource.error}</p>}
  {section==='partner'?<EnergyPartnerIntake/>:section==='management'?view.end&&props.sourceId?<EnergyDataManagement key={props.sourceId+view.end} ctx={{source_id:props.sourceId,day:view.end}} openRaw={start=>{setView(current=>({...current,start:start.slice(0,10),end:start.slice(0,10),selected:start}));setSection('charts');}}/>:<p className="energy-empty">请选择来源和有效业务日期。</p>:<section className="energy-basic-panel"><header><h2>{titles[view.topic]}</h2><nav aria-label="图表对象">{(view.topic==='renewables'||view.topic==='forecasts')&&(['solar','wind'] as const).map(key=><button key={key} aria-pressed={view.entity===key} onClick={()=>setView(current=>({...current,entity:key}))}>{key==='solar'?'光伏':'风电'}</button>)}{view.topic==='prices'&&parts.map(([key,name])=><button key={key} aria-pressed={view.part===key} onClick={()=>setView(current=>({...current,part:key}))}>{name}</button>)}</nav></header>
   {resource.loading?<p className="energy-basic-empty" role="status">正在读取历史数据…</p>:!rows.length?<p className="energy-basic-empty">{resource.error?'数据读取失败':'所选范围暂无数据'}</p>:<><section className={'energy-basic-point'+(keys.length<=3?' compact':'')} aria-label="所选时段数据"><div className="energy-basic-point-time"><h2>{point?timeLabel(point.start)+'—'+(point.start.slice(0,10)!==point.end.slice(0,10)?'次日':'')+point.end.slice(11,16):'选择时段'}</h2><span>UTC时段</span></div><dl style={{'--basic-metrics':keys.length} as CSSProperties}>{keys.map(key=><div key={key}><dt>{names[key][0]}</dt><dd>{displayed(key)} <small>{names[key][1]}</small></dd></div>)}</dl></section><div className="energy-basic-layout"><div className={'energy-basic-plots'+(plots.length===1?' single':'')}>{plots.map(([title,series,unit])=><section key={view.topic+title} className="energy-basic-plot"><h3 className={plots.length===1?'energy-basic-single-unit':undefined}>{plots.length===1?null:title}<small>{unit}</small></h3><div className="energy-basic-chart-legend" aria-label={title+'图例'}>{series.map((key,index)=><span key={key} style={{color:'var(--ce-color-'+['chart-model','chart-price','chart-actual','chart-human','chart-spread'][index]+')'}}><i data-actual={key.includes('actual')}/>{names[key][0]}</span>)}</div><Chart zoomCaption={<PlotCaption scope={(point?timeLabel(point.start)+' UTC · ':'')+unit} items={series.map((key,index)=>({role:['chart-model','chart-price','chart-actual','chart-human','chart-spread'][index],name:names[key][0],value:displayed(key)}))}/>} option={()=>options(series,unit)} theme="standard-light" group={'basic-'+props.sourceId} linked onPoint={choose} label={title+'历史走势图'}/></section>)}</div></div><footer><span>{resource.data?.start} 至 {resource.data?.end} · {rows.length}小时</span><span>UTC · 小时</span></footer></>}
  </section>}
 </section>;
}

