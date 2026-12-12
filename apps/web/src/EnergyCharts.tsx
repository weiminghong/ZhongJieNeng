import ChartZoom,{ChartGroup,PlotCaption} from './ChartZoom';
import {useRef,useState} from 'react';
import Chart,{baseOption,color,type ChartInstance} from './Chart';
import type {EChartsOption} from 'echarts';
import {fmt} from './api';
import type {ChartWarning} from './energyWarnings';
import EnergyChartNotices,{noticeKey,type NoticePosition} from './EnergyChartNotices';
import './styles/energy-chart-warnings.css';
import {comparisonPair,plotColor,profileRows,type ChartView} from './energyChartDisplay';
import {differenceBand,lineWash,movementBars} from './energyChartLayers';
import EnergyChartProfiles from './EnergyChartProfiles';
import './styles/energy-chart-system.css';

export type Line={name:string;values:(number|null)[];style?:'actual'|'reference'|'model'|'human'|'residual';tone?:'power'|'price'|'update'|'spread'};
export const hasIsolatedPoint=(values:(number|null)[])=>values.some((v,index)=>typeof v==='number'&&Number.isFinite(v)&&(index===0||values[index-1]===null)&&(index===values.length-1||values[index+1]===null));
const finitePoint=(value:number|null|undefined)=>typeof value==='number'&&Number.isFinite(value);
type LineProps={view?:ChartView;intraday?:boolean;spread?:boolean;overview?:'top'|'bottom';signedBars?:boolean;labels:string[];lines:Line[];unit:string;selected:string;onPoint:(index:number)=>void;height?:number;label:string;warnings?:ChartWarning[];cutoff?:string;warningScope?:string};
export function EnergyLine(props:LineProps){
 const {labels,lines,unit,selected,onPoint,height=270,label,warnings=[],cutoff,warningScope,signedBars=false,overview,view,intraday=false,spread=false}=props;
 const night=view==='night',steps=view==='step';
 const seriesColor=(line:Line)=>color(plotColor(line,view));
 const pair=view==='band'||night?comparisonPair(lines,intraday,spread):null;
 const layers=()=>pair?[night?movementBars(pair):differenceBand(pair)]:[];
 const axisInk=()=>color(night?'chart-night-text':'on-surface-variant');
 const gridInk=()=>color(night?'chart-night-grid':'chart-grid');
 const markerInk=()=>color(night?'chart-rise':'primary');
 const fillInk=()=>color(night?'chart-night':'surface');
 const columns=signedBars&&!steps;
 const categoryGap=columns||steps||night;
 const positive=night?'chart-rise':'primary',negative=night?'chart-fall':'warning';
 const index=labels.indexOf(selected);
 const plotted=warnings.filter(w=>w.value!==null&&Number.isFinite(w.value)&&w.index>=0&&w.index<labels.length);
 const host=useRef<HTMLDivElement>(null);
 const [layout,setLayout]=useState<{width:number;height:number;positions:NoticePosition[]}>({width:0,height,positions:[]});
 function positionNotices(chart:ChartInstance){
  if(!host.current)return;
  const frame=host.current.getBoundingClientRect(),surface=(chart.getDom().querySelector('canvas')||chart.getDom()).getBoundingClientRect(),offsetX=surface.left-frame.left-host.current.clientLeft,offsetY=surface.top-frame.top-host.current.clientTop;
  const positions=plotted.flatMap(w=>{const pixel=chart.convertToPixel({gridIndex:0},[w.index,w.value!]);return Array.isArray(pixel)&&pixel.length===2&&pixel.every(Number.isFinite)?[{key:noticeKey(w),x:pixel[0]+offsetX,y:pixel[1]+offsetY}]:[];}),next={width:frame.width,height:frame.height,positions};
  setLayout(previous=>JSON.stringify(previous)===JSON.stringify(next)?previous:next);
 }
 if(view==='heat'||view==='tracks'||view==='distance'){
  return <EnergyChartProfiles key={warningScope} rows={profileRows(lines)} label={label} labels={labels} view={view} unit={unit} selected={index} choose={onPoint} warnings={plotted} cutoff={cutoff}/>;
 }
 return <div className="energy-line-with-warnings" data-plot-view={view}>
  {!overview&&<div className="energy-line-legend" aria-label={label+'图例'}>
   {lines.map(l=><span key={l.name} data-style={l.style||'model'} style={{color:'var(--ce-color-'+(columns&&(l.style==='model'||l.style==='residual')?positive:plotColor(l,view))+')'}}>
    <i aria-hidden="true"/>{l.name}{columns&&(l.style==='model'||l.style==='residual')&&'（正）'}
   </span>)}
   {columns&&lines.some(l=>l.style==='model'||l.style==='residual')&&<span style={{color:'var(--ce-color-'+negative+')'}}><i aria-hidden="true"/>{spread?'预测价差':'误差'}（负）</span>}
   {night&&pair&&<><span className="series-increase">{intraday?'上调':'实绩偏高'}</span><span className="series-decrease">{intraday?'下调':'实绩偏低'}</span></>}
   <ChartZoom label={label} render={()=><><PlotCaption scope={unit} items={[]}/><EnergyLine {...props}/></>}/>
  </div>}
  <div ref={host} className="energy-chart" style={{height}}>{overview&&index>=0&&labels.length>1&&<div aria-hidden="true" className="overview-band" data-plot={overview}><i style={{left:(categoryGap?(index+.5)/labels.length:index/(labels.length-1))*100+'%',width:100/(categoryGap?labels.length:labels.length-1)+'%'}}/></div>}<ChartGroup><Chart label={label} theme="standard-light" onPoint={onPoint} onLayout={plotted.length?positionNotices:undefined} option={()=>({
  ...baseOption(),
  legend:{show:false},
  grid:{left:52,right:20,top:16,bottom:overview==='top'?9:28},
  tooltip:{...baseOption().tooltip,renderMode:'html',confine:true,enterable:false,transitionDuration:0,extraCssText:`max-width:min(22rem,calc(100% - 16px));box-sizing:border-box;white-space:normal;overflow-wrap:anywhere;border-radius:10px;box-shadow:0 8px 24px -6px ${color('scrim')};`,valueFormatter:(v:unknown)=>v==null?'—':typeof v==='number'?fmt(v)+' '+unit:String(v),axisPointer:{type:'line',lineStyle:{color:color('chart-baseline'),width:1,type:'dashed'}}},
  xAxis:{type:'category',boundaryGap:categoryGap,data:labels,axisLine:{lineStyle:{color:gridInk()}},axisTick:{show:false},axisLabel:{show:overview!=='top',...(overview?{interval:3}:{}),hideOverlap:true,showMinLabel:true,showMaxLabel:true,color:axisInk(),fontSize:12,margin:10}},
  yAxis:{type:'value',splitNumber:4,axisLabel:{hideOverlap:true,color:axisInk(),fontSize:12},axisLine:{show:false},axisTick:{show:false},splitLine:{lineStyle:{color:gridInk(),type:'solid',width:1}}},
  series:[...lines.map((l,i)=>({
   name:l.name,type:columns&&(l.style==='model'||l.style==='residual')?'bar':steps&&l.style==='actual'?'scatter':'line',barMaxWidth:32,barWidth:'55%',step:steps&&l.style!=='actual'?'middle':false,z:3+i,data:l.values,color:seriesColor(l),connectNulls:false,showSymbol:true,symbol:view?'circle':l.style==='actual'?'rect':l.style==='reference'?'triangle':l.style==='human'?'diamond':'circle',symbolSize:(_value:unknown,params:{dataIndex:number})=>{
    const at=params.dataIndex;
    if(!finitePoint(l.values[at]))return 0;
    return labels[at]===selected?9:steps&&l.style==='actual'?6:l.style==='human'||hasIsolatedPoint([l.values[at-1]??null,l.values[at],l.values[at+1]??null])?6:0;
   },
   itemStyle:columns&&(l.style==='model'||l.style==='residual')?
    {color:({value}:{value:number})=>value<0?color(negative):color(positive),borderRadius:2}:
    view?{color:steps&&l.style==='actual'?seriesColor(l):fillInk(),borderWidth:steps&&l.style==='actual'?1.3:2,borderColor:steps&&l.style==='actual'?fillInk():seriesColor(l)}:{color:seriesColor(l)},
   lineStyle:{color:seriesColor(l),width:l.style==='reference'?1.75:l.style==='actual'?2.1:2.5,type:l.style==='reference'?'dashed':'solid',cap:'round',join:'round'},
   areaStyle:!night&&!columns&&!pair&&l.style==='model'?lineWash(plotColor(l,view)):undefined,
   emphasis:{focus:'none',lineStyle:{width:2.8}},
   markLine:i===0?{symbol:'none',silent:true,label:{show:false},data:[{yAxis:0,lineStyle:{color:night?axisInk():color('outline'),width:1,type:'solid'}},...(labels.includes(selected)?[{xAxis:selected,lineStyle:{color:markerInk(),width:1.2,type:'dashed'}}]:[]),...(cutoff&&labels.includes(cutoff)?[{xAxis:cutoff,lineStyle:{color:axisInk(),width:1,type:'dashed'},label:{show:true,formatter:'截至 '+cutoff,color:axisInk(),fontSize:12,position:'end' as const,distance:4}}]:[])]}:undefined,
  })),...layers(),...(plotted.length?[{type:'scatter',silent:true,symbolSize:0,tooltip:{show:false,trigger: "none"},data:plotted.map(w=>[labels[w.index],w.value])}]:[])],
 } as EChartsOption)}/></ChartGroup><EnergyChartNotices key={warningScope??label+labels.join('|')} warnings={plotted} positions={layout.positions} width={layout.width} height={layout.height} labels={labels} choose={onPoint}/></div></div>;
}

export function EnergyScatter({samples,choose,unit}:{samples:{start:string;actual:number|null;model:number|null;human:number|null}[];choose:(start:string)=>void;unit:string}){
 const usable=samples.filter(x=>x.actual!==null&&x.model!==null),human=usable.filter(x=>x.human!==x.model);return <div className="energy-chart" style={{height:255}}><Chart label="同样本预测与实际散点" theme="standard-light" onDatum={(i,series)=>{const p=(series===1?human:usable)[i];if(p)choose(p.start);}} option={()=>({...baseOption(),grid:{left:55,right:22,top:52,bottom:43},xAxis:{type:'value',name:'实际值 / '+unit,nameLocation:'middle',nameGap:26},yAxis:{type:'value',name:'预测 / 参考 · '+unit,nameTextStyle:{align:'left'}},tooltip:{trigger:'item',confine:true,formatter:(p:unknown)=>{const x=p as {dataIndex:number;seriesIndex:number};const r=(x.seriesIndex===1?human:usable)[x.dataIndex];return r?`${r.start.slice(11,16)}　实际 ${fmt(r.actual)}<br/>模型 ${fmt(r.model)}　参考 ${fmt(r.human)}`:'';}},series:[{type:'scatter',name:'模型',data:usable.map(x=>[x.actual,x.model]),itemStyle:{color:color('chart-model')},symbolSize:7},{type:'scatter',name:'人工参考',data:human.map(x=>[x.actual,x.human]),itemStyle:{color:color('chart-human')},symbol:'diamond',symbolSize:9}]} as EChartsOption)}/></div>;
}
