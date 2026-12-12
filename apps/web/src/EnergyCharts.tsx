import {useRef,useState} from 'react';
import Chart,{baseOption,color,type ChartInstance} from './Chart';
import type {EChartsOption} from 'echarts';
import {fmt} from './api';
import type {ChartWarning} from './energyWarnings';
import EnergyChartNotices,{noticeKey,type NoticePosition} from './EnergyChartNotices';
import './styles/energy-chart-warnings.css';

export type Line={name:string;values:(number|null)[];style?:'actual'|'reference'|'model'|'human'|'residual';tone?:'power'|'price'|'update'|'spread'};
const lineRole=(line:Line)=>line.tone?'chart-'+line.tone:({actual:'chart-actual',reference:'chart-baseline',model:'chart-model',human:'chart-human',residual:'chart-residual'}[line.style||'model']);
export const hasIsolatedPoint=(values:(number|null)[])=>values.some((v,index)=>typeof v==='number'&&Number.isFinite(v)&&(index===0||values[index-1]===null)&&(index===values.length-1||values[index+1]===null));
const finitePoint=(value:number|null|undefined)=>typeof value==='number'&&Number.isFinite(value);
export function EnergyLine({labels,lines,unit,selected,onPoint,height=270,label,warnings=[],cutoff,warningScope,signedBars=false,overview}:{overview?:'top'|'bottom';signedBars?:boolean;labels:string[];lines:Line[];unit:string;selected:string;onPoint:(index:number)=>void;height?:number;label:string;warnings?:ChartWarning[];cutoff?:string;warningScope?:string}){
 const seriesColor=(line:Line)=>color(overview&&line.style==='model'?'chart-model':lineRole(line));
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
 return <div className="energy-line-with-warnings">{!overview&&<div className="energy-line-legend" aria-label={label+'图例'}>{lines.map(l=><span key={l.name} data-style={l.style||'model'} style={{color:'var(--ce-color-'+(signedBars&&l.style==='model'?'primary':lineRole(l))+')'}}><i aria-hidden="true"/>{l.name}{signedBars&&l.style==='model'&&'（正）'}</span>)}{signedBars&&lines.some(l=>l.style==='model')&&<span style={{color:'var(--ce-color-warning)'}}><i aria-hidden="true"/>预测价差（负）</span>}</div>}<div ref={host} className="energy-chart" style={{height}}>{overview&&index>=0&&labels.length>1&&<div aria-hidden="true" className="overview-band" data-plot={overview}><i style={{left:index*100/(labels.length-1)+'%',width:100/(labels.length-1)+'%'}}/></div>}<Chart label={label} theme="standard-light" onPoint={onPoint} onLayout={plotted.length?positionNotices:undefined} option={()=>({
  ...baseOption(),
  legend:{show:false},
  grid:{left:52,right:20,top:16,bottom:overview==='top'?9:28},
  tooltip:{...baseOption().tooltip,renderMode:'html',confine:true,enterable:false,transitionDuration:0,extraCssText:`max-width:min(22rem,calc(100% - 16px));box-sizing:border-box;white-space:normal;overflow-wrap:anywhere;border-radius:10px;box-shadow:0 8px 24px -6px ${color('scrim')};`,valueFormatter:(v:unknown)=>v==null?'—':typeof v==='number'?fmt(v)+' '+unit:String(v),axisPointer:{type:'line',lineStyle:{color:color('chart-baseline'),width:1,type:'dashed'}}},
  xAxis:{type:'category',boundaryGap:signedBars,data:labels,axisLine:{lineStyle:{color:color('outline')}},axisTick:{show:false},axisLabel:{show:overview!=='top',...(overview?{interval:3}:{}),hideOverlap:true,showMinLabel:true,showMaxLabel:true,color:color('on-surface-variant'),fontSize:11,margin:10}},
  yAxis:{type:'value',splitNumber:4,axisLabel:{hideOverlap:true,color:color('on-surface-variant'),fontSize:11},axisLine:{show:false},axisTick:{show:false},splitLine:{lineStyle:{color:color('chart-grid'),type:overview?'solid':'dashed',width:1}}},
  series:[...lines.map((l,i)=>({
   name:l.name,type:signedBars&&l.style==='model'?'bar':'line',barMaxWidth:38,data:l.values,color:seriesColor(l),connectNulls:false,showSymbol:true,symbol:overview?'circle':l.style==='actual'?'rect':l.style==='reference'?'triangle':l.style==='human'?'diamond':'circle',symbolSize:(_value:unknown,params:{dataIndex:number})=>{
    const at=params.dataIndex;
    if(!finitePoint(l.values[at]))return 0;
    return labels[at]===selected?8:l.style==='human'||hasIsolatedPoint([l.values[at-1]??null,l.values[at],l.values[at+1]??null])?6:0;
   },
   itemStyle:{...(overview?{borderWidth:1.8,borderColor:seriesColor(l)}:{}),color:overview?color('surface'):signedBars&&l.style==='model'?({value}:{value:number})=>value<0?color('warning'):color('primary'):seriesColor(l)},
   lineStyle:{color:seriesColor(l),width:overview?(l.style==='reference'?1.8:2.55):l.style==='model'||l.style==='human'?2.2:1.6,type:overview?(l.style==='reference'?'dashed':'solid'):l.style==='reference'?'dotted':l.style==='actual'?'dashed':'solid'},
   areaStyle:!overview&&l.style==='model'?{opacity:0.07}:undefined,
   emphasis:{focus:'none',lineStyle:{width:2.8}},
   markLine:i===0?{symbol:'none',silent:true,label:{show:false},data:[{yAxis:0,lineStyle:{color:color('outline'),width:1,type:'solid'}},...(labels.includes(selected)?[{xAxis:selected,lineStyle:{color:color('primary'),width:1.2,type:'dashed'}}]:[]),...(cutoff&&labels.includes(cutoff)?[{xAxis:cutoff,lineStyle:{color:color('on-surface-variant'),width:1,type:'dashed'},label:{show:true,formatter:'截至 '+cutoff,color:color('on-surface-variant'),fontSize:11,position:'end' as const,distance:4}}]:[])]}:undefined,
  })),...(plotted.length?[{type:'scatter',silent:true,symbolSize:0,tooltip:{show:false,trigger: "none"},data:plotted.map(w=>[labels[w.index],w.value])}]:[])],
 } as EChartsOption)}/><EnergyChartNotices key={warningScope??label+labels.join('|')} warnings={plotted} positions={layout.positions} width={layout.width} height={layout.height} labels={labels} choose={onPoint}/></div></div>;
}

export function EnergyScatter({samples,choose,unit}:{samples:{start:string;actual:number|null;model:number|null;human:number|null}[];choose:(start:string)=>void;unit:string}){
 const usable=samples.filter(x=>x.actual!==null&&x.model!==null),human=usable.filter(x=>x.human!==x.model);return <div className="energy-chart" style={{height:255}}><Chart label="同样本预测与实际散点" theme="standard-light" onDatum={(i,series)=>{const p=(series===1?human:usable)[i];if(p)choose(p.start);}} option={()=>({...baseOption(),grid:{left:55,right:22,top:52,bottom:43},xAxis:{type:'value',name:'实际值 / '+unit,nameLocation:'middle',nameGap:26},yAxis:{type:'value',name:'预测 / 参考 · '+unit,nameTextStyle:{align:'left'}},tooltip:{trigger:'item',confine:true,formatter:(p:unknown)=>{const x=p as {dataIndex:number;seriesIndex:number};const r=(x.seriesIndex===1?human:usable)[x.dataIndex];return r?`${r.start.slice(11,16)}　实际 ${fmt(r.actual)}<br/>模型 ${fmt(r.model)}　参考 ${fmt(r.human)}`:'';}},series:[{type:'scatter',name:'模型',data:usable.map(x=>[x.actual,x.model]),itemStyle:{color:color('chart-model')},symbolSize:7},{type:'scatter',name:'人工参考',data:human.map(x=>[x.actual,x.human]),itemStyle:{color:color('chart-human')},symbol:'diamond',symbolSize:9}]} as EChartsOption)}/></div>;
}
