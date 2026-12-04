import {useState} from 'react';
import EnergyDetail from './EnergyPointDetail';
import EnergyDialog from './EnergyDialog';
import EnergyLinkedForecast from './EnergyLinkedForecast';
import EnergyWarningSummary from './EnergyWarningSummary';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module, PlanSummary} from './energyTypes';
import {isIntraday} from './energyLinkedPresentation';
import {warningGroups} from './energyWarnings';
import {isHistoricalRecord,currentRecordWarnings} from './energyRecordScope';
import './styles/energy-home-workflow.css';

type Props = {
  ctx: EContext; activeModule: Module; priceMeasure?:'level'|'spread'; selected: string; choose: (start: string) => void;
  selectTask: (module: Module, measure?: 'level' | 'spread') => void;
  navigate: (page: 'data' | 'day' | 'intraday' | 'plan' | 'review') => void;
  openPlan: (id: string, view?: 'plan' | 'review') => void; dayWarnings: AdoptedWarning[]; intradayWarnings: AdoptedWarning[];
};
const definitions: {module: Module; name: string}[] = [
  {module:'pv_day',name:'日前出力预测'}, {module:'pv_update',name:'日内出力修正'},
  {module:'price_day',name:'日前电价预测'}, {module:'price_update',name:'日前—实时价差'},
];

export default function EnergyLinkedHome(props: Props) {
  const {ctx, activeModule, selected, choose, selectTask, openPlan, navigate,priceMeasure} = props;
  const [list, setList] = useState<'pending'|'review'|null>(null), [page, setPage] = useState(0), [risksOpen,setRisksOpen] = useState(false);
  const families=new Map<string,PlanSummary>();
  for(const plan of ctx.plans)if(!families.has(plan.family_id)||families.get(plan.family_id)!.version<plan.version)families.set(plan.family_id,plan);
  const historical=isHistoricalRecord(ctx);
  const latest=[...families.values()],pending=historical?[]:latest.filter(plan=>!plan.archived_at),review=latest.filter(plan=>plan.archived_at&&!plan.reviews);
  const entries=list==='pending'?pending:review,pages=Math.max(1,Math.ceil(entries.length/5)),current=Math.min(page,pages-1);
  const intraday=isIntraday(activeModule),warnings=currentRecordWarnings(ctx,intraday?props.intradayWarnings:props.dayWarnings),groups=warningGroups(ctx.points,warnings);
  const riskCount=groups.filter(g=>g.state==='attention').length,gapCount=groups.filter(g=>g.state==='missing').length;
  const activeCoverage=ctx.coverage.find(c=>c.key===activeModule);
  return <section className="energy-home-flow" aria-label="当日预测与业务接续">
    <header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      const coverage=ctx.coverage.find(item=>item.key===definition.module);
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong><span>{coverage?definition.module.endsWith('update')?'本轮更新 '+coverage.count+'个时段':coverage.count+'/'+coverage.expected+'小时':'暂无结果'}</span></button>;
    })}</nav><div className="energy-home-flow-actions">{historical?<span className="energy-home-queue-state">历史预测与实绩记录</span>:<span className="energy-home-risk-count" aria-label="本轮风险与缺项统计">风险 {riskCount}类 · 缺项 {gapCount}类</span>}{pending.length>0&&<button onClick={()=>{setList('pending');setPage(0);}}>待核对 {pending.length}</button>}{review.length>0&&<button onClick={()=>{setList('review');setPage(0);}}>待复盘 {review.length}</button>}{!historical&&!pending.length&&!review.length&&<span className="energy-home-queue-state">无方案待办</span>}</div></header>
    {!historical&&risksOpen&&<section id="home-risk-detail" className="energy-home-risk-detail" aria-label="首页风险核对"><header><h3>本轮风险与缺项</h3><button onClick={()=>setRisksOpen(false)}>返回预测结果</button></header><EnergyWarningSummary expanded points={ctx.points} warnings={warnings} selected={selected} choose={choose}/>{warnings.filter(warning=>warning.start===selected).slice(0,2).map(warning=><article key={warning.key}><h4>{warning.name}</h4><p>{warning.text}</p></article>)}{!groups.length&&<p className="energy-muted">本轮没有已记录的触发条件；这不代表输入资格、权重或经营资料已经齐备。</p>}</section>}
    {activeCoverage?.count===0&&<p className="energy-home-result-gap">本轮该项尚未生成。{activeCoverage.reason} 已有基础数据和其他任务仍可查看。</p>}
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast hourlyDetails ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} warnings={warnings} openRelated={()=>navigate('data')} openRisk={historical?undefined:()=>setRisksOpen(true)}/></div>
    {list&&<EnergyDialog title={list==='pending'?'待核对方案':'待复盘方案'} close={()=>setList(null)}><div className="energy-linked-plan-list">{entries.slice(current*5,current*5+5).map(plan=><button key={plan.id} onClick={()=>{setList(null);openPlan(plan.id,list==='review'?'review':'plan');}}><span>{plan.purpose==='day_ahead'?'日前':'日内'}方案 · 第{plan.version}版</span><small>{plan.created_at.slice(0,16).replace('T',' ')} UTC</small></button>)}</div><nav className="energy-pages" aria-label="方案列表翻页"><button disabled={!current} onClick={()=>setPage(current-1)}>上一页</button><span>{current+1}/{pages}</span><button disabled={current+1>=pages} onClick={()=>setPage(current+1)}>下一页</button></nav></EnergyDialog>}
  </section>;
}
