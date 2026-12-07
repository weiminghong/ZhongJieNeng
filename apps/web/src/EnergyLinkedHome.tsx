import {useState} from 'react';
import EnergyPanel from './EnergyPanel';
import {fmt} from './api';
import {forecastReading,forecastUnit} from './energyForecastPresentation';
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
    <header className="business-home-heading"><div><span>量价结果概览</span><h2>{ctx.day} 的保存预测与业务接续</h2></div><p>{ctx.history_view?'历史保存结果':ctx.day_ahead_baseline?'固定日前参考':'当前保存范围'} · {ctx.source_name}</p></header><header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      const coverage=(ctx.day_ahead_baseline&&definition.module.endsWith('update')?(peerReady?peer.data?.coverage:undefined):ctx.coverage)?.find(item=>item.key===definition.module);
      const taskContext=ctx.day_ahead_baseline&&definition.module.endsWith('update')?(peerReady?peer.data:undefined):ctx,point=taskContext?.points.find(p=>p.start===selected)||taskContext?.points[0],value=point?forecastReading(point,definition.module).current:null;
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong><b>{fmt(value)}<small>{forecastUnit(definition.module)}</small></b><span>{selected.slice(11,16)} UTC · {coverage?coverage.count+'/'+coverage.expected+'小时已保存':peer.error?'覆盖读取失败':'读取中…'}</span></button>;
    })}</nav></header>
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} onWarning={start=>{choose(start);setRiskFocus(value=>value+1);}} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} choose={choose} warnings={warnings} riskFocus={riskFocus} openRelated={()=>navigate('data')} openPlan={currentPlan?()=>props.openPlan(currentPlan.id):undefined}/></div>
    <div className="business-home-continuation"><EnergyPanel title={ctx.history_view?'保存方案':'方案接续'} description="按原范围查看保存版本"><div className="business-saved-plan-list">{ctx.plans.length?ctx.plans.slice(0,3).map(plan=><button type="button" key={plan.id} onClick={()=>props.openPlan(plan.id)}><strong>{plan.purpose==='day_ahead'?'日前量价':'日内调整'} · 第{plan.version}版</strong><span>{plan.archived_at?'已归档':'已保存草稿'}<small>{plan.created_at?plan.created_at.slice(0,16).replace('T',' ')+' UTC':'保存时间未记录'}</small></span></button>):<p>当前日期没有保存方案。预测与实际对照仍可独立查看。</p>}</div></EnergyPanel><EnergyPanel title={ctx.history_view?'历史观察说明':'当前风险与缺项'} actions={<button type="button" onClick={()=>navigate('data')}>查看基础数据</button>}><div className="business-home-attention">{warnings.length?<><strong>{warnings.length} 项当前范围提示</strong>{warnings.slice(0,3).map((w,i)=><p key={i}>{w.name}</p>)}</>:<p>{ctx.history_view?'历史偏差仅供回看，不计为当前待办。':'当前范围未显示风险提示，资料完整性需单独核对。'}</p>}{!!ctx.gaps?.length&&<p className="energy-muted">资料缺项：{ctx.gaps.join('、')}</p>}</div></EnergyPanel></div>
  </section>;
}
