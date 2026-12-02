import {useState} from 'react';
import {ArrowUpRight} from 'lucide-react';
import Chart,{baseOption,color} from './Chart';
import {fmt,stamp} from './api';
import type {Theme} from './types';
import {simTime,simTaskName,type SimContext,type SimPlan} from './simulationTypes';

export default function SimulationOverview({data,theme,navigate,choosePlan}:{data:SimContext;theme:Theme;navigate:(page:string,task?:string,slot?:number)=>void;choosePlan:(plan:SimPlan)=>void}){
 const [chartTask,setChartTask]=useState('pv_day_ahead_reference');
 const task=data.tasks.find(t=>t.id===chartTask);
 const pending=data.plans.filter(p=>p.is_latest&&!p.archived);
 const waiting=data.plans.filter(p=>p.archived&&!p.reviews);
 const recent=data.plans.filter(p=>p.is_latest).slice(0,4);
 return <div className="simulation-overview">
  <dl className="simulation-summary-line">
   <div><dt>预计电量 <small>研究估算</small></dt><dd>{fmt(data.summary.estimated_energy,1)} <small>MWh</small></dd></div>
   <div><dt>日前均价</dt><dd>{fmt(data.summary.mean_da,2)} <small>元/MWh</small></dd></div>
   <div><dt>申报前平均价差</dt><dd>{fmt(data.summary.mean_spread,2)} <small>元/MWh</small></dd></div>
  </dl>
  <div className="simulation-overview-main">
   <section className="simulation-flat-section" aria-label="所选日量价走势">
    <header className="simulation-section-heading"><h2>量价走势</h2><button className="simulation-text-button" onClick={()=>navigate('forecast',chartTask)}>查看预测<ArrowUpRight size={14}/></button></header>
    <nav className="simulation-inline-tabs" aria-label="总览曲线">{[['pv_day_ahead_reference','光伏出力'],['da_price_reference','日前价格'],['prebid_spread_reference','申报前价差']].map(([id,name])=><button key={id} aria-pressed={chartTask===id} onClick={()=>setChartTask(id)}>{name}</button>)}</nav>
    {task?.points.length?<Chart theme={theme} label="总览量价预测与实际" onPoint={i=>{const p=task.points[i];if(p)navigate('forecast',task.id,p.slot);}} option={()=>({...baseOption(),grid:{left:64,right:20,top:45,bottom:32},legend:{top:0,left:55,textStyle:{color:color('on-surface-variant')}},xAxis:{type:'category',boundaryGap:false,data:task.points.map(simTime)},yAxis:{type:'value',name:task.unit,scale:true,splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series:[{name:'模型预测',type:'line',showSymbol:false,lineStyle:{width:2.5,color:color('primary')},itemStyle:{color:color('primary')},data:task.points.map(p=>p.prediction)},{name:'可见实际',type:'line',showSymbol:false,lineStyle:{type:'dashed',color:color('warning')},itemStyle:{color:color('warning')},data:task.points.map(p=>p.actual)}]})}/>:<p className="simulation-empty">当前任务尚无保存预测。</p>}
   </section>
   <aside className="simulation-inbox" aria-label="当天待办">
    <h2>待处理</h2>
    <button onClick={()=>navigate('forecast')}><span>预测缺项</span><strong>{data.tasks.filter(t=>t.points.length<t.expected).length}项<ArrowUpRight size={15}/></strong></button>
    <button onClick={()=>pending[0]?choosePlan(pending[0]):navigate('plan')}><span>方案待确认</span><strong>{pending.length}份<ArrowUpRight size={15}/></strong></button>
    <button onClick={()=>waiting[0]?choosePlan(waiting[0]):navigate('review')}><span>归档待复盘</span><strong>{waiting.length}份<ArrowUpRight size={15}/></strong></button>
    <div className="simulation-recent-plans"><h3>最近方案</h3>{recent.length?recent.map(p=><button key={p.id} onClick={()=>choosePlan(p)}><span><b>第{p.version}版 · {p.archived?'已归档':'待确认'}</b><small>{stamp(p.created_at)}</small></span><ArrowUpRight size={14}/></button>):<p>尚未形成方案</p>}</div>
   </aside>
  </div>
  <section className="simulation-flat-section" aria-label="六项预测与关注时段"><header className="simulation-section-heading"><h2>预测与关注时段</h2><span>{data.tasks.filter(t=>t.points.length).length}/6项有结果</span></header>
   <div className="table-wrap"><table><thead><tr><th>预测任务</th><th>覆盖</th><th>配对时段</th><th>平均绝对误差</th><th>最大偏差时段</th><th>操作</th></tr></thead><tbody>{data.tasks.map(t=>{const a=data.attention.find(a=>a.task===t.id);return <tr key={t.id}><td>{simTaskName(t.id)}</td><td>{t.points.length}/{t.expected}{t.revision?' · 修订'+t.revision.revised_points:undefined}</td><td>{t.paired}</td><td>{fmt(t.mae,2)} {t.unit}</td><td>{a?`${a.time} · ${fmt(a.value,2)} ${a.unit}`:'—'}</td><td><button className="simulation-text-button" onClick={()=>navigate(t.id.includes('intraday')?'intraday':'forecast',t.id,a?.slot)}>核对<ArrowUpRight size={14}/></button></td></tr>;})}</tbody></table></div>
  </section>
 </div>;
}
