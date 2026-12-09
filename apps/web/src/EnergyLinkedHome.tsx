import {useState} from 'react';
import EnergyPanel from './EnergyPanel';
import {fmt} from './api';
import {forecastReading,forecastUnit} from './energyForecastPresentation';
import {forecastErrorSummary} from './energyForecastErrors';
import './styles/energy-forecast-errors.css';
import type {EnergyPage} from './energyNavigation';
import {useResource} from './api';
import EnergyDetail from './EnergyPointDetail';
import EnergyLinkedForecast from './EnergyLinkedForecast';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module} from './energyTypes';
import {isIntraday} from './energyLinkedPresentation';
import {currentRecordWarnings} from './energyRecordScope';
import EnergyReplaySummary from './EnergyReplaySummary';
import './styles/energy-home-workflow.css';

type Props = {
  ctx: EContext; activeModule: Module; priceMeasure?:'level'|'spread'; selected: string; choose: (start: string) => void;
  selectTask: (module: Module, measure?: 'level' | 'spread') => void;
  navigate: (page: EnergyPage) => void;
  openPlan: (id: string, view?: 'plan' | 'review') => void; dayWarnings: AdoptedWarning[]; intradayWarnings: AdoptedWarning[];
};
const definitions: {module: Module; name: string}[] = [
  {module:'pv_day',name:'日前出力预测'}, {module:'pv_update',name:'日内出力修正'},
  {module:'price_day',name:'日前电价预测'}, {module:'price_update',name:'日前—实时价差'},
];

export default function EnergyLinkedHome(props: Props) {
  const {ctx, activeModule, selected, choose, selectTask, navigate,priceMeasure} = props;
  const [riskFocus,setRiskFocus] = useState(0);
  const intraday=isIntraday(activeModule),warnings=currentRecordWarnings(ctx,intraday?props.intradayWarnings:props.dayWarnings);
  const independentUpdates=!!ctx.day_ahead_baseline&&!ctx.history_view&&!ctx.bundle_id;
  const peerPath=independentUpdates?'/api/v1/energy/context?'+new URLSearchParams({source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode}):null;
  const peer=useResource<EContext>(peerPath,ctx.context_key,5000);
  const peerReady=peer.data?.source_id===ctx.source_id&&peer.data.day===ctx.day&&peer.data.mode===ctx.mode&&Date.parse(peer.data.cutoff)===Date.parse(ctx.cutoff);
  const currentPlan=ctx.plans.find(plan=>plan.id===ctx.simulation?.plan_id)||ctx.plans.find(plan=>plan.purpose===(intraday?'intraday':'day_ahead'));
  return <section className="energy-home-flow" aria-label="当日预测与业务接续">
    {peer.error&&<p className="energy-error" role="alert">日内预测读取失败，请稍后重试。</p>}
    <header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      const taskContext=independentUpdates&&definition.module.endsWith('update')?(peerReady?peer.data:undefined):ctx,point=taskContext?.points.find(p=>p.start===selected)||taskContext?.points[0],value=point?forecastReading(point,definition.module).current:null;
      const errors=taskContext?forecastErrorSummary(taskContext,definition.module):null;
      const pending=errors?.pending||(peer.error?'读取失败':'读取中…');
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong><b>{fmt(value)}<small>{forecastUnit(definition.module)}</small></b><span className="energy-home-error-summary" aria-label="当日已配对预测误差">{([['MAE','平均绝对误差',errors?.mae],['RMSE','均方根误差',errors?.rmse]] as const).map(([label,name,metric])=><span key={label} title={name+' · '+forecastUnit(definition.module)+' · 按当前已揭示实绩配对计算'}><abbr aria-label={name} title={name}>{label}</abbr><b>{metric===null||metric===undefined?pending:fmt(metric)}</b></span>)}</span></button>;
    })}</nav></header>
    {!ctx.history_view&&!ctx.bundle_id&&(ctx.simulation?.wall_clock||ctx.day_ahead_baseline?.wall_clock)&&<EnergyReplaySummary ctx={ctx} layout="overview"/>}
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} onWarning={start=>{choose(start);setRiskFocus(value=>value+1);}} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} choose={choose} warnings={warnings} riskFocus={riskFocus} openRelated={()=>navigate('data')} openPlan={currentPlan?()=>props.openPlan(currentPlan.id):undefined}/></div>
    <div className="business-home-continuation"><EnergyPanel title={ctx.history_view?'保存方案':'方案接续'}><div className="business-saved-plan-list">{ctx.plans.length?ctx.plans.slice(0,3).map(plan=><button type="button" key={plan.id} onClick={()=>props.openPlan(plan.id)}><strong>{plan.purpose==='day_ahead'?'日前量价':'日内调整'} · 第{plan.version}版</strong><span>{plan.archived_at?'已归档':'已保存草稿'}<small>{plan.created_at?plan.created_at.slice(0,16).replace('T',' ')+' UTC':'保存时间未记录'}</small></span></button>):<p>当前日期没有保存方案。预测与实际对照仍可独立查看。</p>}</div></EnergyPanel>{warnings.length>0&&<EnergyPanel title="风险提示"><div className="business-home-attention">{[...new Set(warnings.map(w=>w.name))].map(name=><p key={name}>{name}</p>)}</div></EnergyPanel>}</div>
  </section>;
}
