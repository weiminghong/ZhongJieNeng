import {useState} from 'react';
import EnergyPanel from './EnergyPanel';
import type {EnergyPage} from './energyNavigation';
import EnergyDetail from './EnergyPointDetail';
import EnergyLinkedForecast from './EnergyLinkedForecast';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module} from './energyTypes';
import {isIntraday} from './energyLinkedPresentation';
import {currentRecordWarnings} from './energyRecordScope';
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
  const currentPlan=ctx.plans.find(plan=>plan.id===ctx.simulation?.plan_id)||ctx.plans.find(plan=>plan.purpose===(intraday?'intraday':'day_ahead'));
  return <section className="energy-home-flow" aria-label="当日预测与业务接续">
    <header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong></button>;
    })}</nav></header>
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} onWarning={start=>{choose(start);setRiskFocus(value=>value+1);}} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} choose={choose} warnings={warnings} riskFocus={riskFocus} openRelated={()=>navigate('data')} openPlan={currentPlan?()=>props.openPlan(currentPlan.id):undefined}/></div>
    {(ctx.plans.length>0||warnings.length>0)&&<div className="business-home-continuation">{ctx.plans.length>0&&<EnergyPanel title="保存方案"><div className="business-saved-plan-list">{ctx.plans.slice(0,3).map(plan=><button type="button" key={plan.id} onClick={()=>props.openPlan(plan.id)}><strong>{plan.purpose==='day_ahead'?'日前量价':'日内调整'} · 第{plan.version}版</strong><span>{plan.archived_at?'已归档':'草稿'}<small>{plan.created_at?plan.created_at.slice(0,16).replace('T',' ')+' UTC':''}</small></span></button>)}</div></EnergyPanel>}{warnings.length>0&&<EnergyPanel title="风险提示"><div className="business-home-attention">{[...new Set(warnings.map(w=>w.name))].map(name=><p key={name}>{name}</p>)}</div></EnergyPanel>}</div>}
  </section>;
}
