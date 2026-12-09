import {useEffect,useRef,type KeyboardEvent} from 'react';
import * as echarts from 'echarts/core';
import type {EChartsOption} from 'echarts';
import {baseOption,color} from './Chart';
import {bindChartClickTooltip} from './chartTooltipPolicy';
import {fmt} from './api';
import type {SimReviewPoint} from './simulationTypes';
import type {Theme} from './types';
import './styles/simulation-review-charts.css';

export type ReviewScatterPoint={slot:number;time:string;actual:number;reference:number;absoluteError:number};
export type ReviewHour={hour:number;label:string;mae:number;n:number;slot:number;slots:number[]};
export type ReviewChartData={points:ReviewScatterPoint[];hours:ReviewHour[];range:[number,number]|null;excluded:number;problem:string};
const finite=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value);
const unitKey=(value:string)=>value.replace('CNY','元').trim();

/** Shared samples come only from the supplied saved review, never another source. */
export function buildReviewChartData(rows:SimReviewPoint[],unit:string):ReviewChartData{
 const points:ReviewScatterPoint[]=[],seen=new Set<string>();let excluded=0;
 const scopes=new Set<string>();
 for(const row of rows){
  const time=row.target_start?.match(/^(\d{4}-\d{2}-\d{2})T([01]\d|2[0-3]):([0-5]\d)/);
  const error=finite(row.reference_value)&&finite(row.actual)?Math.abs(row.reference_value-row.actual):NaN;
  if(!time||!finite(Date.parse(row.target_start))||!finite(row.prediction)||!finite(row.actual)||!finite(row.reference_value)||!finite(error)||!Number.isInteger(row.slot)||row.slot<0||row.slot>95||unitKey(row.unit)!==unitKey(unit)||seen.has(row.point_id)){excluded++;continue;}
  seen.add(row.point_id);scopes.add(row.task_id+'|'+time[1]);
  points.push({slot:row.slot,time:row.target_start,actual:row.actual,reference:row.reference_value,absoluteError:error});
 }
 if(scopes.size>1)return {points:[],hours:[],range:null,excluded:rows.length,problem:'请先选择同一任务、同一日期的保存复盘。'};
 points.sort((a,b)=>a.time.localeCompare(b.time)||a.slot-b.slot);
 const groups=new Map<number,ReviewScatterPoint[]>();
 for(const point of points){const hour=Number(point.time.slice(11,13));groups.set(hour,[...(groups.get(hour)||[]),point]);}
 const hours=[...groups].sort((a,b)=>a[0]-b[0]).map(([hour,group])=>{
  const maximum=group.reduce((a,b)=>b.absoluteError>a.absoluteError?b:a);
  const scale=Math.max(...group.map(p=>p.absoluteError));
  // Scaling avoids overflowing a finite error mean when summing large values.
  const mae=scale===0?0:group.reduce((sum,p)=>sum+p.absoluteError/scale,0)/group.length*scale;
  return {hour,label:String(hour).padStart(2,'0')+':00',mae,n:group.length,slot:maximum.slot,slots:group.map(p=>p.slot)};
 });
 let range:ReviewChartData['range']=null;
 if(points.length){
  const values=points.flatMap(p=>[p.actual,p.reference]),low=Math.min(...values),high=Math.max(...values),span=high-low;
  if(Number.isFinite(span)){
   const padding=span===0?Math.max(Math.abs(low)*.1,1):span*.05;
   const min=Math.max(-Number.MAX_VALUE,low-padding),max=Math.min(Number.MAX_VALUE,high+padding);
   if(Number.isFinite(min)&&Number.isFinite(max)&&Number.isFinite(max-min)&&max>min)range=[min,max];
  }
 }
 return {points,hours,range,excluded,problem:points.length&&!range?'当前数值范围过大，暂不能可靠绘制坐标。':''};
}

/** Index mappings are shared by the real chart click and keyboard controls. */
export const reviewScatterSlot=(data:ReviewChartData,index:number)=>Number.isInteger(index)?data.points[index]?.slot:undefined;
export const reviewHourSlot=(data:ReviewChartData,index:number)=>Number.isInteger(index)?data.hours[index]?.slot:undefined;

function ReviewCanvas({option,theme,label,onIndex}:{option:()=>EChartsOption;theme:Theme;label:string;onIndex:(index:number)=>void}){
 const element=useRef<HTMLDivElement>(null),instance=useRef<ReturnType<typeof echarts.init>|null>(null),latest=useRef(option),selection=useRef(onIndex);
 const tooltipPolicy=useRef<ReturnType<typeof bindChartClickTooltip>|null>(null);
 latest.current=option;selection.current=onIndex;
 useEffect(()=>{
  const chart=echarts.init(element.current!);instance.current=chart;const policy=bindChartClickTooltip(chart,element.current);tooltipPolicy.current=policy;policy.setOption(latest.current());
  chart.on('click',event=>{if((event.seriesType==='scatter'||event.seriesType==='bar')&&typeof event.dataIndex==='number')selection.current(event.dataIndex);});
  const observer=new ResizeObserver(()=>{chart.resize();policy.afterLayout();});observer.observe(element.current!);
  return()=>{observer.disconnect();policy.dispose();tooltipPolicy.current=null;chart.dispose();instance.current=null;};
 },[theme]);
 useEffect(()=>{tooltipPolicy.current?.setOption(option(),{notMerge:true});},[option,theme]);
 return <div ref={element} className="simulation-review-canvas" role="img" aria-label={label} tabIndex={0} aria-keyshortcuts="Enter Space" data-chart-interaction="independent"/>;
}

function PointNavigation({label,index,length,text,select}:{label:string;index:number;length:number;text:string;select:(index:number)=>void}){
 function key(event:KeyboardEvent<HTMLDivElement>){
  let next:number|undefined;
  if(event.key==='ArrowRight'||event.key==='ArrowDown')next=index<0?0:Math.min(length-1,index+1);
  if(event.key==='ArrowLeft'||event.key==='ArrowUp')next=index<0?0:Math.max(0,index-1);
  if(event.key==='Home')next=0;if(event.key==='End')next=length-1;
  if((event.key==='Enter'||event.key===' ')&&index>=0)next=index;
  if(next!==undefined&&length){event.preventDefault();select(next);}
 }
 return <div className="simulation-review-chart-navigation" role="group" aria-label={label} aria-keyshortcuts="ArrowLeft ArrowRight Home End" title="聚焦后用左右方向键定位时段" tabIndex={0} onKeyDown={key}><button type="button" aria-label={label+'上一项'} disabled={!length||index===0} onClick={()=>select(index<0?0:Math.max(0,index-1))}>上一项</button><span aria-live="polite">{text||'选择图中时段'}</span><button type="button" aria-label={label+'下一项'} disabled={!length||index===length-1} onClick={()=>select(index<0?0:index+1)}>下一项</button></div>;
}

export default function SimulationReviewCharts({rows,slot,selectSlot,theme,unit}:{rows:SimReviewPoint[];slot:number|null;selectSlot:(slot:number)=>void;theme:Theme;unit:string}){
 const data=buildReviewChartData(rows,unit),selected=data.points.findIndex(p=>p.slot===slot),selectedHour=data.hours.findIndex(h=>slot!==null&&h.slots.includes(slot));
 const pickScatter=(index:number)=>{const value=reviewScatterSlot(data,index);if(value!==undefined)selectSlot(value);};
 const pickHour=(index:number)=>{const value=reviewHourSlot(data,index);if(value!==undefined)selectSlot(value);};
 const point=data.points[selected],hour=data.hours[selectedHour];
 if(!data.points.length||!data.range)return <section className="simulation-review-charts-empty" role="status"><h3>采用参考与实际对照</h3><p>{data.problem||'当前范围没有共同有效样本，暂不绘制散点和小时误差。'}</p></section>;
 const bounds=data.range;
 return <section className="simulation-review-charts" aria-label="共同样本复盘图表">
  <section className="simulation-review-chart-pane" aria-label="采用参考与实际散点工作区"><header><h3>采用参考与实际配对</h3><span>{data.points.length}个共同样本</span></header>
   <ReviewCanvas theme={theme} label="采用参考与实际散点图" onIndex={pickScatter} option={()=>({...baseOption(),legend:{show:false},grid:{left:72,right:24,top:44,bottom:58},tooltip:{...baseOption().tooltip,trigger:'item',formatter:params=>{const value=Array.isArray(params)?params[0]:params;const p=data.points[value.dataIndex];return p?`${p.time.slice(11,16)}<br/>实际 ${fmt(p.actual,2)} ${unit}<br/>采用参考 ${fmt(p.reference,2)} ${unit}`:'';}},xAxis:{type:'value',min:bounds[0],max:bounds[1],name:'实际 / '+unit,nameLocation:'middle',nameGap:34,axisLabel:{formatter:value=>fmt(value,0)},splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},yAxis:{type:'value',min:bounds[0],max:bounds[1],name:'采用参考 / '+unit,axisLabel:{formatter:value=>fmt(value,0)},splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series:[{name:'等值参考',type:'line',silent:true,showSymbol:false,tooltip:{show:false},data:[[bounds[0],bounds[0]],[bounds[1],bounds[1]]],lineStyle:{color:color('on-surface-variant'),type:'dashed',width:1}},{name:'采用参考与实际',type:'scatter',data:data.points.map(p=>({value:[p.actual,p.reference],symbolSize:p.slot===slot?13:7,itemStyle:{color:color(p.slot===slot?'warning':'primary'),opacity:p.slot===slot?1:.7}}))}]})}/>
   <p className="simulation-review-chart-note">虚线表示两者相等；点选散点核对对应时段。</p><PointNavigation label="散点键盘定位" index={selected} length={data.points.length} text={point?point.time.slice(11,16)+' · 偏差 '+fmt(point.reference-point.actual,2)+' '+unit:''} select={pickScatter}/>
  </section>
  <section className="simulation-review-chart-pane" aria-label="小时误差工作区"><header><h3>分小时平均绝对误差</h3><span>缺少样本的小时不补零</span></header>
   <ReviewCanvas theme={theme} label="分小时平均绝对误差柱图" onIndex={pickHour} option={()=>({...baseOption(),legend:{show:false},grid:{left:72,right:24,top:44,bottom:58},tooltip:{...baseOption().tooltip,trigger:'item',formatter:params=>{const value=Array.isArray(params)?params[0]:params;const h=data.hours[value.dataIndex];return h?`${h.label}—${h.hour===23?'24:00':String(h.hour+1).padStart(2,'0')+':00'}<br/>平均绝对误差 ${fmt(h.mae,2)} ${unit}<br/>共同样本 ${h.n}个`:'';}},xAxis:{type:'category',data:data.hours.map(h=>h.label),axisLabel:{interval:'auto'},axisTick:{alignWithLabel:true}},yAxis:{type:'value',min:0,...(data.hours.every(h=>h.mae===0)?{max:1}:{}),name:unit,splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series:[{name:'平均绝对误差',type:'bar',barMaxWidth:28,data:data.hours.map(h=>({value:h.mae,itemStyle:{color:color(slot!==null&&h.slots.includes(slot)?'warning':'primary')}}))},{name:'零误差',type:'scatter',symbolSize:7,data:data.hours.map(h=>h.mae===0?[h.label,0]:[h.label,null]),itemStyle:{color:color('primary')}}]})}/>
   <p className="simulation-review-chart-note">按采用参考与实际共同点计算；点柱定位该小时偏差最大的真实时段。</p><PointNavigation label="小时键盘定位" index={selectedHour} length={data.hours.length} text={hour?hour.label+' · '+hour.n+'个样本 · '+fmt(hour.mae,2)+' '+unit:''} select={pickHour}/>
  </section>
  {data.excluded>0&&<p className="simulation-review-chart-exclusions">{data.excluded}条缺失、无效或不属于本单位的记录未参与图表。</p>}
 </section>;
}
