import {useState} from 'react';
import EnergyDetail from './EnergyPointDetail';
import EnergyLinkedForecast from './EnergyLinkedForecast';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module} from './energyTypes';
import {businessText} from './presentation';
import {isIntraday} from './energyLinkedPresentation';
import {forecastRiskGroups} from './energyForecastRiskPresentation';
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
  const {ctx, activeModule, selected, choose, selectTask, navigate,priceMeasure} = props;
  const [riskFocus,setRiskFocus] = useState(0);
  const historical=isHistoricalRecord(ctx);
  const intraday=isIntraday(activeModule),warnings=currentRecordWarnings(ctx,intraday?props.intradayWarnings:props.dayWarnings),groups=forecastRiskGroups(ctx,warnings);
  const riskCount=groups.filter(g=>g.state==='attention').length,gapCount=groups.filter(g=>g.state==='missing').length;
  const activeCoverage=ctx.coverage.find(c=>c.key===activeModule);
  const currentPlan=ctx.plans.find(plan=>plan.id===ctx.simulation?.plan_id)||ctx.plans.find(plan=>plan.purpose===(intraday?'intraday':'day_ahead'));
  return <section className="energy-home-flow" aria-label="当日预测与业务接续">
    <header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      const coverage=ctx.coverage.find(item=>item.key===definition.module);
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong><span>{coverage?coverage.count+'/'+coverage.expected+'小时':'暂无结果'}</span></button>;
    })}</nav></header>
    {!historical&&(riskCount>0||gapCount>0)&&<p className="energy-home-risk-status" role="status">{[riskCount>0?riskCount+'类风险需关注':'',gapCount>0?gapCount+'类预测资料缺项':''].filter(Boolean).join('，')} · 详情在所选时段右栏查看</p>}
    {activeCoverage?.count===0&&<p className="energy-home-result-gap">该项预测尚未完成。{businessText(activeCoverage.reason)} 已有基础数据和其他预测仍可查看。</p>}
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast hourlyDetails ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} onWarning={start=>{choose(start);setRiskFocus(value=>value+1);}} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} choose={choose} warnings={warnings} riskFocus={riskFocus} openRelated={()=>navigate('data')} openPlan={currentPlan?()=>props.openPlan(currentPlan.id):undefined}/></div>
  </section>;
}
