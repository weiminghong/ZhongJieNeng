import {businessText} from './presentation';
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
 const analysisNotice=p.analysis.material_excluded?'原研判已停用，请重新研判。':p.analysis.manual_revision?'采用值已修改，请重新研判。':['provider_failed','failed'].includes(p.analysis.status)?'研判未完成':'';
 return <div className="energy-plan-summary"><section className="energy-plan-main-advice"><div><h3>{primary?.title||(p.purpose==='day_ahead'?'本轮日前量价基线':'本轮日内量价修订')}</h3><span>{status}</span><button className="energy-text-button" onClick={()=>show('guidance')}>完整研判与依据</button></div>{primary?<p>{businessText(primary.text)}</p>:<div className="energy-plan-fact-lines"><p><b>出力参考</b>{p.purpose==='day_ahead'?<>日前预测 {fmt(point.baseline_pv)} MW</>:point.updated_pv!==null?<>日前 {fmt(point.baseline_pv)} → 日内 {fmt(point.updated_pv)} MW{point.baseline_pv!==null?'，修正 '+fmt(point.updated_pv-point.baseline_pv)+' MW':''}</>:<>本小时缺日内修订，保留日前基线 {fmt(point.baseline_pv)} MW</>}</p><p><b>价格参考</b>{p.purpose==='day_ahead'?<>日前预测 {fmt(point.baseline_price)} 美元/MWh</>:point.updated_price!==null?<>日前模型 {fmt(point.baseline_price)} ＋ 价差 {fmt(point.spread)} → 实时参考 {fmt(point.updated_price)} 美元/MWh</>:<>本小时缺日内价格修订，保留日前参考 {fmt(point.baseline_price)} 美元/MWh</>}</p></div>}<>{analysisNotice&&<p className="energy-error">{analysisNotice}<button disabled={reanalysisDisabled} onClick={reanalyse}>按本版采用值重新研判</button></p>}</><div className="energy-plan-support">{facts.map(f=><button key={f.id} onClick={()=>{if(f.start)choose(f.start);show('evidence');}}>{businessText(f.name)}{f.value!==null?' '+fmt(f.value)+' '+f.unit:''}</button>)}</div></section>
  {curve}
  <section className="energy-plan-review-hours"><header><h3>待核对时段</h3></header>{ordered.length?<div>{ordered.map(start=>{const warnings=p.analysis.adopted_risk!.warnings.filter(w=>w.start===start);return <button key={start} aria-pressed={selected===start} onClick={()=>{choose(start);show('curves');}}><b>{start.slice(11,16)}</b><span>{warnings[0].name}</span><small>{warnings.length}项待核对</small></button>;})}</div>:<p>{p.analysis.adopted_risk?'未触发警告':'缺风险记录'}</p>}</section>
  {alternative&&<section className="energy-plan-alternative"><h3>{businessText(alternative.title)}</h3><p>{businessText(alternative.text)}</p></section>}
 </div>;
}
