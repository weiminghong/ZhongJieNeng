import {useState} from 'react';
import type {EChartsOption,LineSeriesOption} from 'echarts';
import Chart,{baseOption,color} from './Chart';
import {fmt} from './api';
import type {EContext} from './energyTypes';
import {homeClock,homeSameTime,homeSeries,type HomeLine} from './energyHomeOverview';

function option(ctx:EContext,lines:HomeLine[],selected:string,unit:string):EChartsOption{
 const index=ctx.points.findIndex(p=>homeSameTime(p.start,selected)),all=lines.flatMap(l=>l.values).filter((v):v is number=>v!==null),future=ctx.points.findIndex(p=>Date.parse(p.start)>=Date.parse(ctx.cutoff));
 return {...baseOption(),animation:false,legend:{show:false},grid:{left:54,right:20,top:16,bottom:32},
  tooltip:{trigger:'axis',confine:true,renderMode:'richText',valueFormatter:(v:unknown)=>typeof v==='number'?fmt(v)+' '+unit:'缺项'},
  xAxis:{type:'category',data:ctx.points.map(p=>homeClock(p.start)),boundaryGap:false,axisLine:{lineStyle:{color:color('outline')}},axisTick:{show:false},axisLabel:{fontSize:12,color:color('on-surface-variant'),interval:Math.max(0,Math.floor(ctx.points.length/5)-1),showMaxLabel:true}},
  yAxis:{type:'value',min:all.length?Math.min(0,...all):0,max:all.length?Math.max(0,...all)||1:1,splitNumber:4,axisLabel:{fontSize:12,color:color('on-surface-variant'),formatter:(v:number)=>v.toLocaleString('zh-CN',{maximumFractionDigits:2})},splitLine:{lineStyle:{color:color('chart-grid'),width:.7}}},
  series:lines.map((line,i):LineSeriesOption=>({name:line.name,type:'line',data:line.values,connectNulls:false,showSymbol:line.values.some((v,j)=>v!==null&&line.values[j-1]==null&&line.values[j+1]==null),symbolSize:6,symbol:'circle',lineStyle:{width:line.dash==='dotted'?1.5:2.3,type:line.dash??'solid'},itemStyle:{color:color(line.tone)},
   ...(index>=0&&line.values[index]!==null?{markPoint:{silent:true,symbol:'circle',symbolSize:8,label:{show:false},itemStyle:{color:color('surface'),borderColor:color(line.tone),borderWidth:2},data:[{name:line.name,coord:[index,line.values[index]!]}]}}:{}),
   ...(i===0&&future>=0&&future<ctx.points.length-1?{markArea:{silent:true,itemStyle:{color:color('surface-container')},label:{show:true,position:'insideTopRight',fontSize:11,color:color('on-surface-variant')},data:[[{name:'未结束区间',xAxis:future},{xAxis:ctx.points.length-1}]]}}:{}),
   ...(i===0?{markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{color:color('outline'),type:'dashed',width:1},data:[{yAxis:0},...(index>=0?[{xAxis:index,lineStyle:{color:color('primary'),type:'dashed' as const,width:1}}]:[])]}}:{})})),
 };
}

function Plot({ctx,selected,choose,kind,sourceVisible,intraday=false}:{ctx:EContext;selected:string;choose:(start:string)=>void;kind:'power'|'price'|'spread';sourceVisible?:boolean;intraday?:boolean}){
 const lines=homeSeries(ctx,kind,sourceVisible,intraday).filter(line=>line.values.some(v=>v!==null)),unit=kind==='power'?'MW':'美元/MWh',hasData=lines.some(l=>l.values.some(v=>v!==null));
 return <><div className="home-plot-legend">{lines.map(l=><span key={l.name}><i className={l.dash??'solid'} style={{backgroundColor:l.dash==='dashed'?'transparent':'var(--ce-color-'+l.tone+')',borderColor:'var(--ce-color-'+l.tone+')'}}/>{l.name}</span>)}</div>
  {hasData?<div className="energy-chart"><Chart theme="standard-light" label={kind==='power'?'出力参考与已揭示实绩':kind==='spread'?'日内价差与同目标实际':intraday?'实时价格参考与同目标实际':'日前电价与出清实际'} option={()=>option(ctx,lines,selected,unit)} onPoint={i=>{const p=ctx.points[i];if(p)choose(p.start);}}/></div>:<div className="home-plot-empty" role="status">此范围暂无可绘制数值，缺项保留为空。</div>}
 </>;
}

export default function EnergyHomeCharts({ctx,selected,choose,intraday,priceMeasure='level',setPriceMeasure}:{ctx:EContext;selected:string;choose:(start:string)=>void;intraday:boolean;priceMeasure?:'level'|'spread';setPriceMeasure:(view:'level'|'spread')=>void}){
 const [sourceVisible,setSourceVisible]=useState(true);
 return <section className="home-chart-surface" aria-label="量价同步核对"><header className="home-section-heading"><div><h2>量价时序</h2><p>两张图共用所选小时，分别保留单位与数值范围。</p></div><span>点击曲线定位同一小时</span></header>
  <div className="home-chart-columns energy-linked-charts"><section aria-label="功率联动图" className="home-chart-pane"><header><h3>光伏出力 <small>MW</small></h3><label className="home-source-check"><input type="checkbox" checked={sourceVisible} onChange={e=>setSourceVisible(e.target.checked)}/>源预报参考</label></header><Plot ctx={ctx} selected={selected} choose={choose} kind="power" sourceVisible={sourceVisible}/></section>
   <section aria-label="价格联动图" className="home-chart-pane"><header><h3>{priceMeasure==='spread'?'日内价差':intraday?'实时价格参考':'日前电价'} <small>美元/MWh</small></h3><nav aria-label="价格图内容">{(['level','spread'] as const).map(view=><button type="button" key={view} aria-pressed={priceMeasure===view} onClick={()=>setPriceMeasure(view)}>{view==='level'?(intraday?'实时价':'电价'):'价差'}</button>)}</nav></header><Plot ctx={ctx} selected={selected} choose={choose} kind={priceMeasure==='spread'?'spread':'price'} intraday={intraday}/></section></div>
  <p className="home-chart-caption">横轴为原始 UTC 小时。源预报、保存预测与已揭示实绩分别呈现，空白不补零。</p>
 </section>;
}
