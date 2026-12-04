import {fmt} from './api';
import {EnergyLine} from './EnergyCharts';
import {energyURL,cutoffControl} from './energyNavigation';
import type {EContext,Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EnergyRiskReport} from './EnergyRiskAnalysis';
import {warningGroups,warningMarkers} from './energyWarnings';
import './styles/energy-operational-risk.css';

export type OnlineBusinessState={source_id?:string;day?:string;state:string;input_cutoff?:string;processed_at?:string;runs?:Partial<Record<Module,string>>;modules?:Partial<Record<Module,{state:string;message?:string}>>;prediction_times?:Partial<Record<Module,string>>;plan_id?:string;plan_state?:string;model_execution_count?:number};

export default function EnergyOperationalRisk({ctx,module,selected,choose,report,warnings,online,onlineError,history}:{ctx:EContext;module:Module;selected:string;choose:(s:string)=>void;report:EnergyRiskReport;warnings:AdoptedWarning[];online?:OnlineBusinessState;onlineError?:string;history:React.ReactNode}){
 const intraday=module.endsWith('update'),power=module.startsWith('pv'),point=ctx.points.find(p=>p.start===selected)||ctx.points[0];
 const data=report.modules.find(m=>m.module===module),revision=report.revisions.find(r=>r.update_module===module||r.baseline_module===module);
 const pvBase=point.predictions.pv_day?.value,pvUpdated=intraday?point.predictions.pv_update?.value:undefined,priceBase=point.predictions.price_day?.value,priceUpdated=intraday?point.predictions.price_update?.value:undefined;
 const active=warnings.filter(w=>w.start===point.start&&w.state==='attention'&&w.transition!=='resolved'),missing=warningGroups(ctx.points,warnings).filter(g=>g.state==='missing');
 const currentOnline=online?.source_id===ctx.source_id&&online?.day===ctx.day?online:undefined;
 const run=ctx.coverage.find(c=>c.key===module)?.run_id,newVersion=!!run&&currentOnline?.runs?.[module]===run;
 const predictionAt=newVersion?currentOnline?.prediction_times?.[module]:undefined;
 const unit=power?'MW':'美元/MWh',target=power?'pv':'price';
 const lines=[{name:'日前基线',style:'reference' as const,values:ctx.points.map(p=>p.predictions[power?'pv_day':'price_day']?.value??null)},...(intraday?[{name:'当前日内参考',style:'model' as const,tone:power?'update' as const:'price' as const,values:ctx.points.map(p=>p.predictions[power?'pv_update':'price_update']?.value??null)}]:[]),{name:power?'已到实际功率':intraday?'已到实时价格':'已到日前价格',style:'actual' as const,values:ctx.points.map(p=>p.actual_visible?(power?p.pv_comparison:typeof p.observation_values?.[intraday?'rt_lmp':'dam_lmp']==='number'?p.observation_values[intraday?'rt_lmp':'dam_lmp'] as number:null):null)}];
 const markers=warningMarkers(ctx.points.map(p=>({start:p.start,pv:p.predictions[intraday?'pv_update':'pv_day']?.value??null,price:p.predictions[intraday?'price_update':'price_day']?.value??null})),warnings,target,i=>ctx.points[i].predictions[module]?.value??null);
 const inputURL=energyURL({page:intraday?'intraday':'day',source:ctx.source_id,day:ctx.day,cutoff:cutoffControl(ctx.cutoff),mode:ctx.mode,module,selected:point.start,plan:'',bundle:ctx.bundle_id||'',analysis:'curves'});
 const planURL=currentOnline?.plan_id?energyURL({page:'plan',source:ctx.source_id,day:ctx.day,cutoff:cutoffControl(ctx.cutoff),mode:ctx.mode,module,selected:point.start,plan:currentOnline.plan_id,bundle:'',analysis:'curves'}):null;
 const cell=(name:string,value:number|null|undefined,u:string)=><div key={name}><dt>{name}</dt><dd>{fmt(value)} <small>{u}</small></dd></div>;
 const sample=data?.ranges.find(p=>p.start===point.start);
 return <section className="energy-section energy-operational-risk" aria-label="业务风险工作区"><header className="energy-operation-heading"><div><h2>风险分析</h2><span>{currentOnline?.input_cutoff?'已处理来源时段截至':'保存结果观察截至'} {(currentOnline?.input_cutoff||ctx.cutoff).slice(0,16).replace('T',' ')} UTC · {predictionAt?'新预测生成于 '+predictionAt.slice(11,19)+' UTC':'当前显示保存版本，尚无匹配的新推理回执'}</span></div>{planURL?<a className="button primary-button" href={planURL}>查看方案建议</a>:<span className="energy-muted">{currentOnline?.plan_state==='pending'||currentOnline?.plan_state==='running'?'方案建议生成中':'新方案等待本轮预测'}</span>}</header>
  {(onlineError||currentOnline?.state==='blocked'||currentOnline?.state==='partial')&&<p className="energy-operation-status" role="status">{onlineError?'自动业务状态暂不可用，保存版本仍可查。':currentOnline?.state==='partial'?'本轮部分新预测已保存，其他任务尚未完成。':'本轮新预测尚未完成；当前保存结果不代表已执行新推理。'}</p>}
  <div className="energy-operation-grid"><div className="energy-operation-main"><h3>{power?'功率预测与选中风险时段':intraday?'实时价格参考与基准':'日前价格与选中时段'}</h3><EnergyLine label="业务风险同点预测曲线" labels={ctx.points.map(p=>p.hour)} selected={point.start.slice(11,16)} unit={unit} lines={lines} height={265} warnings={markers} onPoint={i=>ctx.points[i]&&choose(ctx.points[i].start)}/>
   <div className="energy-operation-evidence"><h3>风险依据</h3>{active.length?active.map(w=><div key={w.key}><b>{w.name}</b><p>{w.text}</p></div>):<p>当前已登记的同点条件未触发；不代表没有其他风险。</p>}{missing.length>0&&<p>资料核验：{missing.map(g=>g.name).join('、')}。</p>}<p>不确定性：{data?.model_interval.available?'原模型区间需按其实际口径核对。':'当前结果没有已校准的原生预测区间。'}{sample?.sample_count?'历史同小时有 '+sample.sample_count+' 个配对点，可在下方核对。':'当前同模型历史样本不足。'}</p></div>
   <details className="energy-operation-history"><summary>历史误差与共同样本对照</summary>{history}</details>
  </div><aside className="energy-operation-detail" aria-label="风险所选时段"><h3>{point.start.slice(11,16)}—{point.end.slice(11,16)} <small>UTC</small></h3><dl>{cell('日前功率基线',pvBase,'MW')}{intraday&&cell('日内功率参考',pvUpdated,'MW')}{intraday&&cell('功率修正量',pvUpdated!==undefined&&pvBase!==undefined?pvUpdated-pvBase:null,'MW')}{cell('已到实际功率',point.actual_visible?point.pv_comparison:null,'MW')}</dl><h3>价格参考口径</h3><dl>{cell('日前模型参考',priceBase,'美元/MWh')}{intraday&&cell('当前实时参考',priceUpdated,'美元/MWh')}{intraday&&cell('预测价差',point.predictions.price_update?.correction,'美元/MWh')}</dl><p>{intraday&&point.actual_visible&&typeof point.observation_values?.dam_lmp==='number'?'此观察范围已包含日前出清记录；触发条件采用的基准以本时段风险依据为准。':'日前出清基准尚未核验，不把模型预测价当已公布出清价。'}</p><a className="button" href={inputURL}>返回本时段核对输入与来源</a><h3>处理与采用</h3>{planURL?<><p>处理意见关联固定方案版本，修改采用值后重新核验风险。</p><a className="button" href={planURL}>在方案中记录处理意见</a></>:<p>本轮方案尚未就绪，不创建脱离方案的处理记录。</p>}{revision&&<p>同目标对照 {revision.common_count} 点；平均绝对误差变化 {fmt(revision.mae_change)} {unit}，不等同经营收益。</p>}</aside></div>
 </section>;
}
