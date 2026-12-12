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
  const intraday=isIntraday(activeModule),warnings=currentRecordWarnings(ctx,intraday?props.intradayWarnings:props.dayWarnings);
  const independentUpdates=!!ctx.day_ahead_baseline&&!ctx.site_binding&&!ctx.history_view&&!ctx.bundle_id;
  const peerPath=independentUpdates?'/api/v1/energy/context?'+new URLSearchParams({source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode}):null;
  const peer=useResource<EContext>(peerPath,ctx.context_key,5000);
  const peerReady=peer.data?.source_id===ctx.source_id&&peer.data.day===ctx.day&&peer.data.mode===ctx.mode&&Date.parse(peer.data.cutoff)===Date.parse(ctx.cutoff);
  const currentPlan=ctx.plans.find(plan=>plan.id===ctx.simulation?.plan_id)||ctx.plans.find(plan=>plan.purpose===(intraday?'intraday':'day_ahead'));
  return <section className="energy-home-flow" aria-label="当日预测与业务接续">
    {peer.error&&<p className="energy-error" role="alert">日内预测读取失败，请稍后重试。</p>}
    <section className="mq-home-lead" aria-label="当前业务">
      <div>
       <h2>{currentPlan?(currentPlan.purpose==='day_ahead'?'日前量价方案':'日内调整方案')+' · 第'+currentPlan.version+'版'+(currentPlan.archived_at?'已归档':'已保存'):definitions.find(d=>d.module===activeModule)?.name}</h2>
       <p>{ctx.day}　{currentPlan?.coverage_start&&currentPlan.coverage_end?currentPlan.coverage_start.slice(11,16)+'–'+(currentPlan.coverage_end.slice(11,16)==='00:00'?'次日 00:00':currentPlan.coverage_end.slice(11,16))+' UTC':(ctx.history_view?'保存预测与实绩':'当日量价联动')}{warnings.length>0?'　'+new Set(warnings.map(w=>w.name)).size+' 类风险提示':''}</p>
      </div>
      {currentPlan?<button type="button" onClick={()=>props.openPlan(currentPlan.id)}>查看方案</button>:<button type="button" onClick={()=>navigate('data')}>查看基础数据</button>}
    </section>
    <header className="energy-home-flow-toolbar"><nav className="energy-home-core-tabs" aria-label="四项核心功能">{definitions.map(definition=>{
      const taskContext=independentUpdates&&definition.module.endsWith('update')?(peerReady?peer.data:undefined):ctx,point=taskContext?.points.find(p=>p.start===selected)||taskContext?.points[0],value=point?forecastReading(point,definition.module).current:null;
      const errors=taskContext?forecastErrorSummary(taskContext,definition.module):null;
      const pending=errors?.pending||(peer.error?'读取失败':'读取中…');
      return <button key={definition.module} data-function={definition.module} aria-pressed={activeModule===definition.module} onClick={()=>selectTask(definition.module,definition.module==='price_update'?'spread':'level')}><strong>{definition.name}</strong><b>{fmt(value)}<small>{forecastUnit(definition.module)}</small></b><span className="energy-home-error-summary" aria-label="当日已配对预测误差">{([['MAE','平均绝对误差',errors?.mae],['RMSE','均方根误差',errors?.rmse]] as const).map(([label,name,metric])=><span key={label} title={name+'（'+forecastUnit(definition.module)+'）'}><abbr aria-label={name} title={name}>{label}</abbr><b>{metric===null||metric===undefined?pending:fmt(metric)}</b></span>)}</span></button>;
    })}</nav></header>
    <div className="energy-forecast-grid energy-linked-home-grid"><EnergyLinkedForecast ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/><EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} choose={choose} warnings={warnings} openRelated={()=>navigate('data')} openPlan={currentPlan?()=>props.openPlan(currentPlan.id):undefined}/></div>
    {(ctx.plans.length>0||warnings.length>0)&&<div className="business-home-continuation">{ctx.plans.length>0&&<EnergyPanel title="保存方案"><div className="business-saved-plan-list">{ctx.plans.slice(0,3).map(plan=><button type="button" key={plan.id} onClick={()=>props.openPlan(plan.id)}><strong>{plan.purpose==='day_ahead'?'日前量价':'日内调整'} · 第{plan.version}版</strong><span>{plan.archived_at?'已归档':'已保存草稿'}<small>{plan.created_at?plan.created_at.slice(0,16).replace('T',' ')+' UTC':'保存时间未记录'}</small></span></button>)}</div></EnergyPanel>}{warnings.length>0&&<EnergyPanel title="风险提示"><div className="business-home-attention">{[...new Set(warnings.map(w=>w.name))].map(name=><p key={name}>{name}</p>)}</div></EnergyPanel>}</div>}
  </section>;
}
