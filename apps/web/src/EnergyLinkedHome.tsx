import {useState} from 'react';
import EnergyDetail from './EnergyPointDetail';
import EnergyLinkedForecast from './EnergyLinkedForecast';
import EnergyWarningSummary from './EnergyWarningSummary';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module} from './energyTypes';
import {businessText} from './presentation';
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
  const {ctx, activeModule, selected, choose, selectTask, navigate,priceMeasure} = props;
  const [risksOpen,setRisksOpen] = useState(false);
  const historical=isHistoricalRecord(ctx);
  const intraday=isIntraday(activeModule),warnings=currentRecordWarnings(ctx,intraday?props.intradayWarnings:props.dayWarnings),groups=warningGroups(ctx.points,warnings);
  const riskCount=groups.filter(g=>g.state==='attention').length,gapCount=groups.filter(g=>g.state==='missing').length;
  const activeCoverage=ctx.coverage.find(c=>c.key===activeModule);
  return <section className="energy-home-flow" aria-label="当日预测与业务接续">
    <header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      const coverage=ctx.coverage.find(item=>item.key===definition.module);
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong><span>{coverage?coverage.count+'/'+coverage.expected+'小时':'暂无结果'}</span></button>;
    })}</nav></header>
    {!historical&&(riskCount>0||gapCount>0)&&<div className="energy-home-attention"><button aria-expanded={risksOpen} aria-controls="home-risk-detail" onClick={()=>setRisksOpen(value=>!value)}>{[riskCount>0?riskCount+'类风险需关注':'',gapCount>0?gapCount+'类预测资料缺项':''].filter(Boolean).join('，')}<span>{risksOpen?'收起说明':'查看涉及的时段'}</span></button></div>}
    {!historical&&risksOpen&&<section id="home-risk-detail" className="energy-home-risk-detail" aria-label="首页风险核对"><header><h3>本轮风险与缺项</h3><button onClick={()=>setRisksOpen(false)}>返回预测结果</button></header><EnergyWarningSummary expanded points={ctx.points} warnings={warnings} selected={selected} choose={choose}/>{warnings.filter(warning=>warning.start===selected).slice(0,2).map(warning=><article key={warning.key}><h4>{warning.name}</h4><p>{warning.text}</p></article>)}{!groups.length&&<p className="energy-muted">本轮没有已记录的触发条件；这不代表输入资格、权重或经营资料已经齐备。</p>}</section>}
    {activeCoverage?.count===0&&<p className="energy-home-result-gap">该项预测尚未完成。{businessText(activeCoverage.reason)} 已有基础数据和其他预测仍可查看。</p>}
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast hourlyDetails ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} warnings={warnings} openRelated={()=>navigate('data')} openRisk={historical?undefined:()=>setRisksOpen(true)}/></div>
  </section>;
}
