import type {ReactNode} from 'react';
import {fmt} from './api';
import type {EPlan,Evidence} from './energyTypes';
import './styles/energy-plan-summary.css';

export default function EnergyPlanSummary({plan:p,curve,selected,choose,show,reanalyse,reanalysisDisabled}:{plan:EPlan;curve:ReactNode;selected:string;choose:(start:string)=>void;show:(tab:string)=>void;reanalyse:()=>void;reanalysisDisabled:boolean}){
 const primary=p.analysis.recommendations[0],alternative=p.analysis.recommendations[1];
 const facts=(primary?.evidence||[]).map(id=>p.evidence.find(f=>f.id===id)).filter((f):f is Evidence=>!!f).slice(0,3);
 const hours=[...new Set((p.analysis.adopted_risk?.warnings||[]).map(w=>w.start).filter((s):s is string=>!!s))];
 const ordered=[...(hours.includes(selected)?[selected]:[]),...hours.filter(s=>s!==selected)].slice(0,3);
 const status=p.analysis.material_excluded?'原文字分析已停用':p.analysis.status==='succeeded'&&p.analysis.mode==='llm_assisted'?'大模型辅助研判':p.analysis.mode==='deterministic_tools_only'?'工具核对结果':'文字分析未完成';
 const point=p.points.find(x=>x.start===selected)||p.points[0];
 return <div className="energy-plan-summary"><section className="energy-plan-main-advice"><div><h3>{primary?.title||(p.purpose==='day_ahead'?'本轮日前量价基线':'本轮日内量价修订')}</h3><span>{status}</span></div>{primary?<p>{primary.text}</p>:<div className="energy-plan-fact-lines"><p><b>出力参考</b>{p.purpose==='day_ahead'?<>日前预测 {fmt(point.baseline_pv)} MW</>:point.updated_pv!==null?<>日前 {fmt(point.baseline_pv)} → 日内 {fmt(point.updated_pv)} MW{point.baseline_pv!==null?'，修正 '+fmt(point.updated_pv-point.baseline_pv)+' MW':''}</>:<>本小时缺日内修订，保留日前基线 {fmt(point.baseline_pv)} MW</>}</p><p><b>价格参考</b>{p.purpose==='day_ahead'?<>日前预测 {fmt(point.baseline_price)} 美元/MWh</>:point.updated_price!==null?<>日前模型 {fmt(point.baseline_price)} ＋ 价差 {fmt(point.spread)} → 实时参考 {fmt(point.updated_price)} 美元/MWh</>:<>本小时缺日内价格修订，保留日前参考 {fmt(point.baseline_price)} 美元/MWh</>}</p><button className="energy-text-button" onClick={()=>show('guidance')}>文字分析状态与依据</button></div>}{p.analysis.manual_revision&&<p className="energy-error">采用值已有修改，当前文字对应原版本；风险提示已单独重算。<button disabled={reanalysisDisabled} onClick={reanalyse}>按当前值更新建议</button></p>}<div className="energy-plan-support">{facts.map(f=><button key={f.id} onClick={()=>{if(f.start)choose(f.start);show('evidence');}}>{f.name}{f.value!==null?' '+fmt(f.value)+' '+f.unit:''}</button>)}</div></section>
  {p.analysis.material_excluded&&<p className="energy-error">该文字分析包含已移出业务范围的开发资料。<button disabled={reanalysisDisabled} onClick={reanalyse}>按业务数据重新分析</button></p>}
  {['provider_failed','failed'].includes(p.analysis.status)&&<p className="energy-error">文字分析未完成，分时结果与风险依据仍可核对。<button disabled={reanalysisDisabled} onClick={reanalyse}>重试文字分析</button></p>}
  {curve}
  <section className="energy-plan-review-hours"><header><h3>待核对时段</h3><button className="energy-text-button" onClick={()=>show('guidance')}>完整建议与风险</button></header>{ordered.length?<div>{ordered.map(start=>{const warnings=p.analysis.adopted_risk!.warnings.filter(w=>w.start===start);return <button key={start} aria-pressed={selected===start} onClick={()=>{choose(start);show('curves');}}><b>{start.slice(11,16)}</b><span>{warnings[0].name}</span><small>{warnings.length}项待核对</small></button>;})}</div>:<p>{p.analysis.adopted_risk?'当前已登记的检查没有新增警告；详细条件与缺项可在依据中核对。':'此历史版本未保存采用值风险核对，不能据此判断风险为零。'}</p>}</section>
  {alternative&&<section className="energy-plan-alternative"><h3>{alternative.title}</h3><p>{alternative.text}</p></section>}
 </div>;
}
