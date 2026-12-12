import {PlotCaption} from './ChartZoom';
import {useState} from 'react';
import type {EChartsOption} from 'echarts';
import Chart,{baseOption,color} from './Chart';
import EnergyChartProfiles from './EnergyChartProfiles';
import {axisRange,priceSteps,type SeriesRow} from './energyChartDisplay';
import {preciseValue} from './energyPlanChanges';

type Amount={quantity:number|string;price:number|string};
type QuoteProps={parts:Amount[];currency?:string;start:string;editing:boolean;select?:()=>void};
export function QuoteSteps({parts,currency,start,editing,select}:QuoteProps){
 const curve=priceSteps(parts.map(p=>({quantity:p.quantity==null?'':String(p.quantity),price:p.price==null?'':String(p.price)})));
 if(!curve)return null;
 const unit=currency==='USD'?'美元/MWh':currency==='CNY'?'元/MWh':'币种待定';
 return <div className="chart-business-preview">
  <div className="chart-business-head">
   <h3>{editing?'编辑预览':'已保存分段报价'} · {start.slice(11,16)} UTC</h3>
   <span>累计电量 MWh　/　{unit}</span>
   {select&&<button type="button" className="energy-text-button" onClick={select}>查看此时段</button>}
  </div>
  <div className="quote-segments">
   <Chart theme="standard-light" label="分段报价阶梯图" zoomCaption={<PlotCaption scope={start.slice(0,16).replace('T',' ')+' UTC'} items={[{name:'累计电量',value:preciseValue(curve.total)+' MWh'},{name:editing?'编辑预览':'已保存报价',value:unit}]}/>} option={()=>({
    ...baseOption(),legend:{show:false},grid:{left:56,right:30,top:16,bottom:35},
    tooltip:{...baseOption().tooltip,trigger:'item',formatter:(p:unknown)=>{
     const item=p as {value:[number,number]};
     return '累计电量 '+preciseValue(item.value[0])+' MWh<br/>报价 '+preciseValue(item.value[1])+' '+unit;
    }},
    xAxis:{type:'value',min:0,max:curve.total,splitNumber:5,axisTick:{show:false},splitLine:{show:false},axisLabel:{hideOverlap:true,formatter:(v:number)=>preciseValue(v),color:color('on-surface-variant')}},
    yAxis:{type:'value',splitNumber:4,axisLabel:{hideOverlap:true,color:color('on-surface-variant')},splitLine:{lineStyle:{color:color('chart-grid')}}},
    series:[{type:'line',name:'分段报价',data:curve.values,connectNulls:false,showSymbol:true,symbol:'circle',symbolSize:6,
     lineStyle:{width:2.6,color:color('chart-step')},itemStyle:{color:color('surface'),borderWidth:2,borderColor:color('chart-step')},
     areaStyle:{color:color('chart-step'),opacity:.08,origin:0},markLine:{symbol:'none',silent:true,label:{show:false},lineStyle:{color:color('data'),width:1},data:[{yAxis:0}]}}]
   } as EChartsOption)}/>
  </div>
  <div className="quote-price-steps">{parts.map((part,i)=><span key={i}>第{i+1}段　{preciseValue(Number(part.quantity))} MWh　<strong>{preciseValue(Number(part.price))} {unit}</strong></span>)}</div>
 </div>;
}

type Measure={row:{start:string};before:number;after:number;actual:number};
type SetData={key:string;name:string;unit:string;data:Measure[];revision:boolean};
const hh=(n:number)=>String(n).padStart(2,'0')+':00';
const labels=Array.from({length:24},(_,n)=>hh(n));

export function ReportHeatmap({targets}:{targets:SetData[]}){
 const [metric,setMetric]=useState(''),[date,setDate]=useState(''),[selected,choose]=useState<number|null>(null);
 const available=targets.filter(t=>t.data.length>0);
 const target=available.find(t=>t.key===metric)??available.find(t=>t.revision)??available[0];
 if(!target)return null;
 const samples=target.data.flatMap(sample=>{
  const time=new Date(sample.row.start);
  return Number.isFinite(time.getTime())?[{day:time.toISOString().slice(0,10),hour:time.getUTCHours(),sample}]:[];
 });
 const days=[...new Set(samples.map(s=>s.day))].sort();
 const index=Math.max(0,days.indexOf(date));
 const hours=samples.filter(s=>s.day===days[index]);
 if(!hours.length||new Set(hours.map(s=>s.hour)).size!==hours.length)return null;
 const track=(key:'before'|'after'|'actual')=>labels.map((_,h)=>hours.find(s=>s.hour===h)?.sample[key]??null);
 const before:SeriesRow={name:target.revision?'日前基线':'原值',role:'chart-baseline',symbol:'ring',values:track('before')};
 const revised:SeriesRow={name:'修订值',role:'chart-model',symbol:'dot',values:track('after')};
 const actual:SeriesRow={name:'同目标实际',role:'chart-actual',symbol:'diamond',values:track('actual')};
 const rows=target.revision?[before,revised,actual]:[before,actual];
 const move=(n:number)=>{setDate(days[n]);choose(null);};
 return <div className="chart-business-preview">
  <div className="chart-business-head">
   <h3>已配对时段 · {hours.length} / 24 小时</h3>
   <div><select aria-label="热力图评价对象" value={target.key} onChange={e=>{setMetric(e.target.value);setDate('');choose(null);}}>{available.map(t=><option key={t.key} value={t.key}>{t.name}</option>)}</select>
   <div className="series-day">
    {days.length>1&&<button type="button" disabled={!index} onClick={()=>move(index-1)}>前一日</button>}
    {days[index]} UTC
    {days.length>1&&<button type="button" disabled={index+1>=days.length} onClick={()=>move(index+1)}>后一日</button>}
   </div></div>
  </div>
  <EnergyChartProfiles key={target.key+days[index]} view="heat" rows={rows} label="本报告已配对时段热力图" labels={labels} unit={target.unit} coverage={labels.map((_,i)=>hours.some(h=>h.hour===i))} absentName="未配对" selected={selected??hours[0].hour} choose={choose}/>
 </div>;
}
type ExecutionRow={start:string;planned_quantity:number|null;submitted_quantity:number|null;day_ahead_cleared_quantity:number|null;metered_quantity:number|null};
export function ExecutionPlot({items}:{items:ExecutionRow[]}){
 const [selected,choose]=useState<number|null>(null);
 const points=labels.map(label=>items.find(row=>row.start.slice(11,16)===label));
 const rows:SeriesRow[]=[
  {name:'计划电量',values:points.map(p=>p?.planned_quantity??null),role:'chart-baseline',symbol:'ring'},
  {name:'申报电量',values:points.map(p=>p?.submitted_quantity??null),role:'chart-model',symbol:'dot'},
  {name:'日前出清',values:points.map(p=>p?.day_ahead_cleared_quantity??null),role:'chart-price',symbol:'square'},
  {name:'计量电量',values:points.map(p=>p?.metered_quantity??null),role:'chart-actual',symbol:'diamond'},
 ];
 if(!items.length||!axisRange(rows)||new Set(items.map(r=>r.start.slice(0,10))).size!==1||points.filter(Boolean).length!==items.length)return null;
 return <div className="chart-business-preview"><div className="chart-business-head"><h3>分时电量核对</h3><span>{items[0].start.slice(0,10)} UTC</span></div>
  <EnergyChartProfiles view="heat" label="执行电量热力图" rows={rows} labels={labels} unit="MWh" coverage={points.map(Boolean)} selected={selected??points.findIndex(Boolean)} choose={choose}/>
 </div>;
}
