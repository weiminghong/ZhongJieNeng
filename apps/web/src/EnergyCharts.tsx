import Chart,{baseOption,color} from './Chart';
import type {EChartsOption} from 'echarts';
import {fmt} from './api';
import type {ChartWarning} from './energyWarnings';
import './styles/energy-chart-warnings.css';

export type Line={name:string;values:(number|null)[];style?:'actual'|'reference'|'model'|'human'|'residual';tone?:'power'|'price'|'update'|'spread'};
const lineRole=(line:Line)=>line.tone?'chart-'+line.tone:({actual:'chart-actual',reference:'chart-baseline',model:'chart-model',human:'chart-human',residual:'chart-residual'}[line.style||'model']);
export const hasIsolatedPoint=(values:(number|null)[])=>values.some((v,index)=>typeof v==='number'&&Number.isFinite(v)&&(index===0||values[index-1]===null)&&(index===values.length-1||values[index+1]===null));
const finitePoint=(value:number|null|undefined)=>typeof value==='number'&&Number.isFinite(value);
const tooltipText=(text:string)=>text.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!));
const warningTooltip=(warning:ChartWarning,time:string)=>{
 const [name,...details]=warning.text.split(/\r?\n/);
 const meanings:Record<string,[string,string][]>= {
  '出力下调且价格上行':[['出力下调','当前功率参考低于同一时段的日前功率基线。'],['价格上行','当前价格参考高于所用的日前价格基准；不是与实际实时价格比较。']],
  '出力上调且价格下行':[['出力上调','当前功率参考高于同一时段的日前功率基线。'],['价格下行','当前价格参考低于所用的日前价格基准；不是与实际实时价格比较。']],
  '两种价格加回参考不同':[['原模型参考','日前预测价＋预测价差。'],['业务参考','已知日前出清价＋预测价差。基准不同，不直接表示模型冲突。']],
  '正出力对应负向价差':[['正出力','同一时段的功率参考大于零。'],['负向价差','预测的“实时价减日前价”小于零。']],
 };
 const explanation=meanings[name]?.map(([term,text])=>'<b>'+tooltipText(term)+'</b>：'+tooltipText(text)).join('<br/>')||tooltipText(details.slice(1).join(' '));
 return tooltipText(time)+' UTC<br/><b>'+tooltipText(name)+'</b><br/>'+explanation+'<br/>'+warning.count+'个时段符合条件，图标为合并代表点。<br/>这是条件提醒，不代表已发生损失。点击定位查看依据。';
};
export function EnergyLine({labels,lines,unit,selected,onPoint,onWarning,height=270,label,warnings=[],cutoff}:{labels:string[];lines:Line[];unit:string;selected:string;onPoint:(index:number)=>void;onWarning?:(index:number)=>void;height?:number;label:string;warnings?:ChartWarning[];cutoff?:string}){
 const plotted=warnings.filter(w=>w.value!==null&&Number.isFinite(w.value));
 const chooseWarning=onWarning||onPoint;
 return <div className="energy-line-with-warnings"><div className="energy-line-legend" aria-label={label+'图例'}>{lines.map(l=><span key={l.name} data-style={l.style||'model'} style={{color:'var(--ce-color-'+lineRole(l)+')'}}><i aria-hidden="true"/>{l.name}</span>)}</div><div className="energy-chart" style={{height}}><Chart label={label} theme="standard-light" onPoint={onPoint} onDatum={(index,series)=>{if(series===lines.length&&plotted[index]){chooseWarning(plotted[index].index);return true;}}} option={()=>({
  ...baseOption(),
  legend:{show:false},
  grid:{left:56,right:22,top:26,bottom:30},
  tooltip:{...baseOption().tooltip,renderMode:'html',confine:true,enterable:false,transitionDuration:0,extraCssText:`max-width:min(22rem,calc(100% - 16px));box-sizing:border-box;white-space:normal;overflow-wrap:anywhere;border-radius:10px;box-shadow:0 8px 24px -6px ${color('scrim')};`,valueFormatter:(v:unknown)=>v==null?'—':typeof v==='number'?fmt(v)+' '+unit:String(v),axisPointer:{type:'line',lineStyle:{color:color('chart-baseline'),width:1,type:'dashed'}}},
  xAxis:{type:'category',boundaryGap:false,data:labels,axisLine:{lineStyle:{color:color('outline')}},axisTick:{show:false},axisLabel:{hideOverlap:true,showMinLabel:true,showMaxLabel:true,color:color('on-surface-variant'),fontSize:11,margin:10}},
  yAxis:{type:'value',name:unit,nameTextStyle:{align:'left',color:color('on-surface-variant'),fontSize:11,padding:[0,0,4,0]},axisLabel:{color:color('on-surface-variant'),fontSize:11},axisLine:{show:false},axisTick:{show:false},splitLine:{lineStyle:{color:color('chart-grid'),type:'dashed',width:1}}},
  series:[...lines.map((l,i)=>({
   name:l.name,type:'line',data:l.values,color:color(lineRole(l)),connectNulls:false,showSymbol:true,symbol:l.style==='actual'?'rect':l.style==='reference'?'triangle':l.style==='human'?'diamond':'circle',symbolSize:(_value:unknown,params:{dataIndex:number})=>{
    const at=params.dataIndex;
    if(!finitePoint(l.values[at]))return 0;
    return labels[at]===selected?8:l.style==='human'||hasIsolatedPoint([l.values[at-1]??null,l.values[at],l.values[at+1]??null])?6:0;
   },
   itemStyle:{color:color(lineRole(l))},
   lineStyle:{color:color(lineRole(l)),width:l.style==='model'||l.style==='human'?2.2:1.6,type:l.style==='reference'?'dotted':l.style==='actual'?'dashed':'solid'},
   areaStyle:l.style==='model'?{opacity:0.07}:undefined,
   emphasis:{focus:'none',lineStyle:{width:2.8}},
   markLine:i===0?{symbol:'none',silent:true,label:{show:false},data:[{yAxis:0,lineStyle:{color:color('outline'),width:1,type:'solid'}},...(labels.includes(selected)?[{xAxis:selected,lineStyle:{color:color('primary'),width:1.2,type:'dashed'}}]:[]),...(cutoff&&labels.includes(cutoff)?[{xAxis:cutoff,lineStyle:{color:color('on-surface-variant'),width:1,type:'dashed'},label:{show:true,formatter:'截至 '+cutoff,color:color('on-surface-variant'),fontSize:11,position:'insideEndTop' as const}}]:[])]}:undefined,
  })),...(plotted.length?[{name:'风险标记',type:'scatter',z:8,clip:false,symbolSize:16,tooltip:{trigger:'item',formatter:(p:{dataIndex:number})=>warningTooltip(plotted[p.dataIndex],labels[plotted[p.dataIndex].index])},data:plotted.map(w=>({value:[labels[w.index],w.value],symbol:w.state==='attention'?'circle':w.state==='missing'?'emptyCircle':'diamond',label:{show:w.state==='attention',formatter:'i',fontSize:11,fontWeight:'bold',color:color('surface')},itemStyle:{color:color(w.state==='attention'?'warning':w.state==='missing'?'data':'success'),borderColor:color(w.state==='missing'?'data':'surface'),borderWidth:1.5}}))}]:[])],
 } as EChartsOption)}/></div></div>;
}

export function EnergyScatter({samples,choose,unit}:{samples:{start:string;actual:number|null;model:number|null;human:number|null}[];choose:(start:string)=>void;unit:string}){
 const usable=samples.filter(x=>x.actual!==null&&x.model!==null),human=usable.filter(x=>x.human!==x.model);return <div className="energy-chart" style={{height:255}}><Chart label="同样本预测与实际散点" theme="standard-light" onDatum={(i,series)=>{const p=(series===1?human:usable)[i];if(p)choose(p.start);}} option={()=>({...baseOption(),grid:{left:55,right:22,top:52,bottom:43},xAxis:{type:'value',name:'实际值 / '+unit,nameLocation:'middle',nameGap:26},yAxis:{type:'value',name:'预测 / 参考 · '+unit,nameTextStyle:{align:'left'}},tooltip:{trigger:'item',confine:true,formatter:(p:unknown)=>{const x=p as {dataIndex:number;seriesIndex:number};const r=(x.seriesIndex===1?human:usable)[x.dataIndex];return r?`${r.start.slice(11,16)}　实际 ${fmt(r.actual)}<br/>模型 ${fmt(r.model)}　参考 ${fmt(r.human)}`:'';}},series:[{type:'scatter',name:'模型',data:usable.map(x=>[x.actual,x.model]),itemStyle:{color:color('chart-model')},symbolSize:7},{type:'scatter',name:'人工参考',data:human.map(x=>[x.actual,x.human]),itemStyle:{color:color('chart-human')},symbol:'diamond',symbolSize:9}]} as EChartsOption)}/></div>;
}
