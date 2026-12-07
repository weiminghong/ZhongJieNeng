import {useState} from 'react';
import EnergyBusinessFlow from './EnergyBusinessFlow';
import type {EnergyPage} from './energyNavigation';
import {useResource} from './api';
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
  const peerPath=ctx.history_view?null:ctx.day_ahead_baseline?'/api/v1/energy/context?'+new URLSearchParams({source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode}):null;
  const peer=useResource<EContext>(peerPath,ctx.context_key,5000);
  const peerReady=peer.data?.source_id===ctx.source_id&&peer.data.day===ctx.day&&peer.data.mode===ctx.mode;
  const currentPlan=ctx.plans.find(plan=>plan.id===ctx.simulation?.plan_id)||ctx.plans.find(plan=>plan.purpose===(intraday?'intraday':'day_ahead'));
  return <section className="energy-home-flow" aria-label="当日预测与业务接续">
    <EnergyBusinessFlow navigate={navigate}/><header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      const coverage=(ctx.day_ahead_baseline&&definition.module.endsWith('update')?(peerReady?peer.data?.coverage:undefined):ctx.coverage)?.find(item=>item.key===definition.module);
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong><span>{coverage?coverage.count+'/'+coverage.expected+'小时':peer.error?'覆盖读取失败':'读取中…'}</span></button>;
    })}</nav></header>
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} onWarning={start=>{choose(start);setRiskFocus(value=>value+1);}} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} choose={choose} warnings={warnings} riskFocus={riskFocus} openRelated={()=>navigate('data')} openPlan={currentPlan?()=>props.openPlan(currentPlan.id):undefined}/></div>
  </section>;
}
