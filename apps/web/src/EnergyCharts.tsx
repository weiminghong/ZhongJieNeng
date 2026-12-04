import Chart,{baseOption,color} from './Chart';
import type {EChartsOption} from 'echarts';
import {fmt} from './api';
import type {ChartWarning} from './energyWarnings';
import './styles/energy-chart-warnings.css';

export type Line={name:string;values:(number|null)[];style?:'actual'|'reference'|'model'|'human'|'residual';tone?:'power'|'price'|'update'|'spread'};
const lineRole=(line:Line)=>line.tone?'chart-'+line.tone:({actual:'chart-actual',reference:'chart-baseline',model:'chart-model',human:'chart-human',residual:'chart-residual'}[line.style||'model']);
export function EnergyLine({labels,lines,unit,selected,onPoint,onWarning,height=270,label,warnings=[]}:{labels:string[];lines:Line[];unit:string;selected:string;onPoint:(index:number)=>void;onWarning?:(index:number)=>void;height?:number;label:string;warnings?:ChartWarning[]}){
 const plotted=warnings.filter(w=>w.value!==null&&Number.isFinite(w.value));
 const chooseWarning=onWarning||onPoint;
 return <div className="energy-line-with-warnings"><div className="energy-chart" style={{height}}><Chart label={label} theme="standard-light" onPoint={onPoint} onDatum={(index,series)=>{if(series===lines.length&&plotted[index])chooseWarning(plotted[index].index);}} option={()=>({
  ...baseOption(),
  legend:{top:6,left:12,data:lines.map(l=>l.name),itemGap:18,itemWidth:22,itemHeight:8,textStyle:{color:color('on-surface-variant'),fontSize:11}},
  grid:{left:57,right:20,top:50,bottom:34},
  tooltip:{...baseOption().tooltip,valueFormatter:(v:unknown)=>v==null?'—':typeof v==='number'?fmt(v)+' '+unit:String(v),axisPointer:{type:'line',lineStyle:{color:color('chart-baseline'),width:1,type:'dashed'}}},
  xAxis:{type:'category',boundaryGap:false,data:labels,axisLine:{lineStyle:{color:color('outline')}},axisTick:{show:false},axisLabel:{hideOverlap:true,showMinLabel:true,showMaxLabel:true,color:color('on-surface-variant')}},
  yAxis:{type:'value',name:unit,nameTextStyle:{align:'left',color:color('on-surface-variant'),fontSize:10},axisLabel:{color:color('on-surface-variant')},axisLine:{show:false},axisTick:{show:false},splitLine:{lineStyle:{color:color('chart-grid'),type:'solid',width:1}}},
  series:[...lines.map((l,i)=>({
   name:l.name,type:'line',data:l.values,color:color(lineRole(l)),connectNulls:false,showSymbol:false,symbol:l.style==='actual'?'rect':l.style==='reference'?'triangle':'circle',symbolSize:5,
   itemStyle:{color:color(lineRole(l))},
   lineStyle:{color:color(lineRole(l)),width:l.style==='model'||l.style==='human'?2:1.5,type:l.style==='reference'?'dotted':l.style==='actual'?'dashed':'solid'},
   emphasis:{focus:'series',lineStyle:{width:2.5}},
   markLine:i===0?{symbol:'none',silent:true,label:{show:false},data:[{yAxis:0,lineStyle:{color:color('outline'),width:1,type:'solid'}},...(labels.includes(selected)?[{xAxis:selected,lineStyle:{color:color('chart-baseline'),width:1,type:'dashed'}}]:[])]}:undefined,
  })),...(plotted.length?[{name:'风险标记',type:'scatter',z:8,clip:false,symbolSize:15,tooltip:{trigger:'item',renderMode:'richText',formatter:(p:{dataIndex:number})=>labels[plotted[p.dataIndex].index]+' UTC\n'+plotted[p.dataIndex].text},data:plotted.map(w=>({value:[labels[w.index],w.value],symbol:w.state==='attention'?'triangle':w.state==='missing'?'emptyCircle':'diamond',itemStyle:{color:color(w.state==='attention'?'warning':w.state==='missing'?'data':'success'),borderColor:color(w.state==='missing'?'data':'surface'),borderWidth:1.5}}))}]:[])],
 } as EChartsOption)}/></div>{warnings.length>0&&<><div className="energy-chart-warning-band" aria-label={label+'风险时段'}>{warnings.map(w=><button key={w.index} type="button" data-state={w.state} data-hour={labels[w.index]} aria-pressed={selected===labels[w.index]} title={labels[w.index]+' UTC · '+w.text} aria-label={labels[w.index]+' '+(w.state==='attention'?'风险警告':w.state==='missing'?'资料缺项':'触发条件已解除')+'，'+w.count+'项'} style={{left:(labels.length>1?w.index/(labels.length-1)*100:0)+'%'}} onClick={()=>chooseWarning(w.index)}><b aria-hidden="true">{w.state==='attention'?'!':w.state==='missing'?'?':'✓'}</b><span>{labels[w.index]}</span></button>)}</div><div className="energy-chart-warning-key"><span>△ 风险警告</span><span>○ 资料缺项</span><span>◆ 本版已解除</span><span>点标记定位同一小时</span></div></>}</div>;
}

export function EnergyScatter({samples,choose,unit}:{samples:{start:string;actual:number|null;model:number|null;human:number|null}[];choose:(start:string)=>void;unit:string}){
 const usable=samples.filter(x=>x.actual!==null&&x.model!==null),human=usable.filter(x=>x.human!==x.model);return <div className="energy-chart" style={{height:255}}><Chart label="同样本预测与实际散点" theme="standard-light" onDatum={(i,series)=>{const p=(series===1?human:usable)[i];if(p)choose(p.start);}} option={()=>({...baseOption(),grid:{left:55,right:22,top:52,bottom:43},xAxis:{type:'value',name:'实际值 / '+unit,nameLocation:'middle',nameGap:26},yAxis:{type:'value',name:'预测 / 参考 · '+unit,nameTextStyle:{align:'left'}},tooltip:{trigger:'item',confine:true,formatter:(p:unknown)=>{const x=p as {dataIndex:number;seriesIndex:number};const r=(x.seriesIndex===1?human:usable)[x.dataIndex];return r?`${r.start.slice(11,16)}　实际 ${fmt(r.actual)}<br/>模型 ${fmt(r.model)}　参考 ${fmt(r.human)}`:'';}},series:[{type:'scatter',name:'模型',data:usable.map(x=>[x.actual,x.model]),itemStyle:{color:color('chart-model')},symbolSize:7},{type:'scatter',name:'人工参考',data:human.map(x=>[x.actual,x.human]),itemStyle:{color:color('chart-human')},symbol:'diamond',symbolSize:9}]} as EChartsOption)}/></div>;
}
