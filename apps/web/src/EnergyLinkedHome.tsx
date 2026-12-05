import {ChevronLeft,ChevronRight,ArrowUpRight,Layers,CheckCheck} from 'lucide-react';
import {fmt} from './api';
import {businessText} from './presentation';
import EnergyHomeCharts from './EnergyHomeCharts';
import EnergyHomeRecords from './EnergyHomeRecords';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext,Module} from './energyTypes';
import {currentRecordWarnings,isHistoricalRecord} from './energyRecordScope';
import {homeClock,homeCoverage,homeFacts,homePoint,homeReading,homeSelectedReading,homeSameTime,homeTasks} from './energyHomeOverview';
import './styles/energy-home-overview.css';

type Props={ctx:EContext;activeModule:Module;priceMeasure?:'level'|'spread';selected:string;choose:(start:string)=>void;selectTask:(module:Module,measure?:'level'|'spread')=>void;navigate:(page:'data'|'day'|'intraday'|'plan'|'review')=>void;openPlan:(id:string,view?:'plan'|'review')=>void;dayWarnings:AdoptedWarning[];intradayWarnings:AdoptedWarning[]};
const display=(value:number|null)=>value===null?'—':fmt(value);
const signed=(value:number|null)=>value===null?'—':(value>0?'+':'')+fmt(value);

function SelectedHour({ctx,module,selected,choose,enter,openPlan,planId,priceMeasure}:{ctx:EContext;module:Module;priceMeasure:'level'|'spread';selected:string;choose:Props['choose'];enter:()=>void;openPlan:Props['openPlan'];planId?:string}){
 const point=homePoint(ctx,selected),task=homeTasks.find(t=>t.key===module)!,reading=homeSelectedReading(point,module,priceMeasure),index=ctx.points.findIndex(p=>homeSameTime(p.start,selected));
 const actualName=module.startsWith('pv')?'同目标出力实绩':module==='price_day'?'日前出清价':priceMeasure==='spread'?'实际实时减日前价差':'实时实际价';
 const state=reading.actual!==null?'已揭示':reading.state==='not_revealed'?'尚未揭示':'原始实际缺项';
 return <section className="home-hour-strip" aria-label="选中小时详情"><div className="home-hour-heading"><span>同一小时核对 <small>UTC</small></span><strong>{homeClock(point?.start)}<i>–</i>{homeClock(point?.end)}</strong><div className="home-hour-arrows"><button type="button" aria-label="上一个核对小时" disabled={index<=0} onClick={()=>{if(index>0)choose(ctx.points[index-1].start);}}><ChevronLeft size={18}/></button><button type="button" aria-label="下一个核对小时" disabled={index<0||index+1>=ctx.points.length} onClick={()=>{if(index>=0&&ctx.points[index+1])choose(ctx.points[index+1].start);}}><ChevronRight size={18}/></button></div></div>
  <dl className="home-hour-readings"><div><dt>{module==='price_update'&&priceMeasure==='level'?'实时价格参考':task.short+'预测'} <small>{task.unit}</small></dt><dd className="home-hour-model">{display(reading.value)}</dd></div><div><dt>{actualName} <small>{task.unit}</small></dt><dd>{display(reading.actual)}<span>{state}</span></dd></div><div><dt>预测减实际 <small>{task.unit}</small></dt><dd>{signed(reading.error)}<span>{reading.error===null?'未配对':'同目标差值'}</span></dd></div></dl>
  <div className="home-hour-actions"><button type="button" className="primary-button" onClick={enter}>进入当前任务</button>{planId&&<button type="button" onClick={()=>openPlan(planId)}>查看对应方案</button>}</div>
 </section>;
}

export default function EnergyLinkedHome({ctx,activeModule,selected,choose,selectTask,navigate,openPlan,dayWarnings,intradayWarnings,priceMeasure='level'}:Props){
 const point=homePoint(ctx,selected),facts=homeFacts(ctx),historical=isHistoricalRecord(ctx);
 const warnings=currentRecordWarnings(ctx,activeModule.endsWith('update')?intradayWarnings:dayWarnings);
 const currentPlan=ctx.plans.find(p=>p.id===ctx.simulation?.plan_id)||ctx.plans.find(p=>p.purpose===(activeModule.endsWith('update')?'intraday':'day_ahead'));
 const enter=()=>{navigate(activeModule.endsWith('update')?'intraday':'day');selectTask(activeModule,activeModule==='price_update'?'spread':'level');};
 const title=historical?'历史预测与实绩对照':ctx.day_ahead_baseline?'固定日前基线，逐时核对日内变化':facts.complete===4?'四项预测已有完整保存结果':'预测结果尚未全部保存';
 const basis=ctx.day_ahead_baseline?.name||ctx.display_reference?.name;
 return <section className="energy-home-overview" aria-label="当日预测与业务接续" data-home-design="task-overview">
  <header className="home-brief"><div><span className="home-brief-kicker"><Layers size={16}/>{historical?'历史资料核对':'数据与预测进展'}</span><h2>{title}</h2><p><span>完整保存 <b>{facts.complete}/{facts.loaded}</b> 项</span><span>原区间已结束 <b>{facts.elapsed}/{facts.total}</b> 小时</span><span>{ctx.day_ahead_baseline?'日内方案需另行查看':<>方案已归档 <b>{facts.archived}</b> 份</>}</span></p></div><div className="home-brief-actions"><button type="button" onClick={()=>navigate('data')}>查看基础数据 <ArrowUpRight size={15}/></button>{currentPlan?<button type="button" className="home-brief-main" onClick={()=>openPlan(currentPlan.id)}>核对保存方案 <CheckCheck size={16}/></button>:<button type="button" className="home-brief-main" onClick={enter}>查看当前预测 <ArrowUpRight size={15}/></button>}</div></header>
  <nav className="home-result-grid" aria-label="四项核心功能">{homeTasks.map(task=>{const coverage=homeCoverage(ctx,task.key),reading=homeReading(point,task.key);return <button type="button" key={task.key} data-function={task.key} data-tone={task.tone} aria-pressed={activeModule===task.key} onClick={()=>selectTask(task.key,task.key==='price_update'?'spread':'level')}><span className="home-result-name"><i/>{task.name}</span><strong>{coverage.unloaded?'切换查看':display(reading.value)}<small>{task.unit}</small></strong><span className="home-result-coverage">{coverage.unloaded?'日内滚动结果在对应功能读取':<>{historical?'历史保存':ctx.day_ahead_baseline&&task.key.endsWith('day')?'固定基线':'保存覆盖'} <b>{coverage.count}/{coverage.expected}</b> 小时</>}</span><span className="home-result-track" aria-hidden="true"><i style={{width:coverage.ratio*100+'%'}}/></span></button>;})}</nav>
  {basis&&<p className="home-basis-note">{businessText(basis)}。保存输出与新执行分别保留，实绩按对应时点揭示。</p>}
  <EnergyHomeCharts intraday={activeModule.endsWith('update')} ctx={ctx} selected={selected} choose={choose} priceMeasure={priceMeasure} setPriceMeasure={value=>selectTask(activeModule,value)}/>
  <SelectedHour priceMeasure={priceMeasure} ctx={ctx} module={activeModule} selected={selected} choose={choose} enter={enter} openPlan={openPlan} planId={currentPlan?.id}/>
  <EnergyHomeRecords openPlans={()=>navigate('plan')} ctx={ctx} warnings={warnings} choose={choose} openPlan={openPlan}/>
 </section>;
}
