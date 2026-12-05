import {ChevronLeft,ChevronRight} from 'lucide-react';
import {fmt} from './api';
import {businessText} from './presentation';
import EnergyDisclosure from './EnergyDisclosure';
import EnergyHomeCharts from './EnergyHomeCharts';
import EnergyHomeRecords from './EnergyHomeRecords';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext,Module} from './energyTypes';
import {currentRecordWarnings} from './energyRecordScope';
import {homeClock,homeCoverage,homePoint,homeSelectedReading,homeSameTime,homeTasks} from './energyHomeOverview';
import './styles/energy-home-overview.css';

type Props={ctx:EContext;activeModule:Module;priceMeasure?:'level'|'spread';selected:string;choose:(start:string)=>void;selectTask:(module:Module,measure?:'level'|'spread')=>void;navigate:(page:'data'|'day'|'intraday'|'plan'|'review')=>void;openPlan:(id:string,view?:'plan'|'review')=>void;dayWarnings:AdoptedWarning[];intradayWarnings:AdoptedWarning[]};
const display=(value:number|null)=>value===null?'—':fmt(value);
function SelectedHour({ctx,module,selected,choose,priceMeasure}:{ctx:EContext;module:Module;priceMeasure:'level'|'spread';selected:string;choose:Props['choose']}){
 const point=homePoint(ctx,selected),task=homeTasks.find(t=>t.key===module)!,reading=homeSelectedReading(point,module,priceMeasure),index=ctx.points.findIndex(p=>homeSameTime(p.start,selected));
 const actualName=module.startsWith('pv')?'出力实绩':module==='price_day'?'日前出清价':priceMeasure==='spread'?'实际价差':'实时实际价';
 return <section className="home-hour-strip" aria-label="选中小时详情"><div className="home-hour-heading"><span>同一小时核对 <small>{ctx.simulation?.wall_clock||ctx.day_ahead_baseline?.wall_clock?'北京时间（回放）':'UTC'}</small></span><strong>{homeClock(point?.start)}<i>–</i>{homeClock(point?.end)}</strong><div className="home-hour-arrows"><button type="button" aria-label="上一个核对小时" disabled={index<=0} onClick={()=>{if(index>0)choose(ctx.points[index-1].start);}}><ChevronLeft size={18}/></button><button type="button" aria-label="下一个核对小时" disabled={index<0||index+1>=ctx.points.length} onClick={()=>{if(index>=0&&ctx.points[index+1])choose(ctx.points[index+1].start);}}><ChevronRight size={18}/></button></div></div>
  <dl className="home-hour-readings"><div><dt>{module==='price_update'&&priceMeasure==='level'?'实时价格参考':task.short+'预测'} <small>{task.unit}</small></dt><dd className="home-hour-model">{reading.value===null?<span>暂无保存结果</span>:display(reading.value)}</dd></div><div><dt>{actualName} <small>{task.unit}</small></dt><dd>{reading.actual===null?<span>{reading.state==='not_revealed'?'尚未揭示':'原值缺项'}</span>:display(reading.actual)}</dd></div>{reading.error!==null&&<div><dt>预测减实际 <small>{task.unit}</small></dt><dd>{reading.error>0?'+':''}{display(reading.error)}</dd></div>}</dl>
 </section>;
}
export default function EnergyLinkedHome({ctx,activeModule,selected,choose,selectTask,navigate,openPlan,dayWarnings,intradayWarnings,priceMeasure='level'}:Props){
 const coverage=homeCoverage(ctx,activeModule),warnings=currentRecordWarnings(ctx,activeModule.endsWith('update')?intradayWarnings:dayWarnings);
 const enter=()=>{navigate(activeModule.endsWith('update')?'intraday':'day');selectTask(activeModule,activeModule==='price_update'?'spread':'level');};
 return <section className="energy-home-overview" aria-label="当日预测与业务接续" data-home-design="task-overview" data-record-kind={ctx.day_ahead_baseline?"saved-baseline":ctx.simulation?"simulation":"history"}><div className="home-work-surface">
  <header className="home-workbar"><nav className="home-task-nav" aria-label="四项核心功能">{homeTasks.map(task=><button type="button" key={task.key} data-function={task.key} aria-pressed={activeModule===task.key} onClick={()=>selectTask(task.key,task.key==='price_update'?'spread':'level')}>{task.name}</button>)}</nav><div className="home-work-actions"><button type="button" onClick={()=>navigate('plan')}>量价方案</button><button type="button" className="primary-button" onClick={enter}>进入当前任务</button></div></header>
  <div className="home-reading-scope"><span>{ctx.day_ahead_baseline?businessText(ctx.day_ahead_baseline.name):ctx.simulation?'本轮保存结果':'历史保存结果'}</span><span>{coverage.unloaded?'切换任务读取滚动结果':coverage.expected>0?'保存覆盖 '+coverage.count+'/'+coverage.expected+' 小时':'覆盖尚未返回'}</span>{coverage.count===0&&!coverage.unloaded&&<strong>暂无本项模型结果</strong>}{!coverage.complete&&!coverage.unloaded&&coverage.reason&&<EnergyDisclosure title="运行条件"><p>{businessText(coverage.reason)}</p></EnergyDisclosure>}</div>
  <EnergyHomeCharts intraday={activeModule.endsWith('update')} ctx={ctx} selected={selected} choose={choose} priceMeasure={priceMeasure} setPriceMeasure={value=>selectTask(activeModule,value)}/>
  <SelectedHour priceMeasure={priceMeasure} ctx={ctx} module={activeModule} selected={selected} choose={choose}/>
  {(warnings.length>0||ctx.plans.length>0)&&<EnergyHomeRecords openPlans={()=>navigate('plan')} ctx={ctx} warnings={warnings} choose={choose} openPlan={openPlan}/>}
 </div></section>;
}
