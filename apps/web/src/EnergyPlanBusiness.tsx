import {useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import {fmt} from './api';
import {EnergyLine} from './EnergyCharts';
import {marketLocalLabel as marketTime} from './energyTimePresentation';
import type {EPlan,Evidence,Manual,PlanPoint} from './energyTypes';
import './styles/energy-plan-business.css';

type Anchor={kind?:string;name?:string;value?:number|null;business_value?:number|null;model_value?:number|null;automatic_delta?:number|null;is_manual?:false};
type Point=PlanPoint&{price_anchor?:Anchor;editable?:boolean;business_reference?:{pv:number|null;price:number|null;is_manual:false}};
type Edited=Manual&{previous_adopted_value?:number|null;adopted_change?:number|null;model_difference?:number|null};
export type PlanBusinessRisk={state?:'ready'|'pending'|'failed';warnings:{name:string;text?:string;start?:string|null;starts?:string[]}[];missing?:string[]};
export type EnergyPlanBusinessProps={
 plan:EPlan;selected:string;choose:(start:string)=>void;curve?:ReactNode;editor?:ReactNode;
 openEvidence?:(fact?:Evidence)=>void;openEdit?:(start:string)=>void;openRisk?:(start?:string)=>void;reanalyse?:()=>void|Promise<void>;
 currentBusinessTime?:string;risk?:PlanBusinessRisk;
};
const numeric=(n:unknown):n is number=>typeof n==='number'&&Number.isFinite(n);
const utc=(s:string)=>Number.isFinite(Date.parse(s))?new Date(s).toISOString().slice(5,16).replace('T',' '):'时间待核对';
const hour=(s:string)=>Number.isFinite(Date.parse(s))?new Date(s).toISOString().slice(11,16):'—';
const slot=(p:Point)=>hour(p.start)+'—'+hour(p.end);

function Page({page,total,label,set}:{page:number;total:number;label:string;set:(n:number)=>void}){
 const pages=Math.max(1,Math.ceil(total/5));
 return <nav className="energy-plan-business-pages" aria-label={label}><button type="button" disabled={!page} onClick={()=>set(page-1)}>上一页</button><span>{page+1} / {pages}页 · {total}项</span><button type="button" disabled={page+1>=pages} onClick={()=>set(page+1)}>下一页</button></nav>;
}

function FixedCurves({points,selected,choose,archived}:{points:Point[];selected:string;choose:(start:string)=>void;archived:boolean}){
 const labels=points.map(p=>hour(p.start));
 return <div className="energy-plan-business-curves"><EnergyLine label="方案功率采用与模型参考" labels={labels} selected={hour(selected)} unit="MW" height={166} onPoint={i=>points[i]&&choose(points[i].start)} lines={[
  {name:'日前基线',style:'reference',values:points.map(p=>p.baseline_pv)},
  {name:'修订后模型',style:'model',values:points.map(p=>p.updated_pv)},
  {name:archived?'归档参考':'候选参考',style:'human',values:points.map(p=>p.pv)},
 ]}/><EnergyLine label="方案价格采用与原模型参考" labels={labels} selected={hour(selected)} unit="美元/MWh" height={166} onPoint={i=>points[i]&&choose(points[i].start)} lines={[
  {name:'原模型价格',style:'model',values:points.map(p=>p.model_price)},
  {name:'出清锚派生',style:'reference',values:points.map(p=>p.price_anchor?.business_value??null)},
  {name:archived?'归档参考':'候选参考',style:'human',values:points.map(p=>p.price)},
 ]}/></div>;
}

function Changes({points,choose}:{points:Point[];choose:(s:string)=>void}){
 const [page,setPage]=useState(0);
 const items=points.flatMap(p=>Object.entries(p.manual).filter(([k])=>k==='pv'||k==='price').map(([kind,m])=>({point:p,kind,value:m as Edited})));
 const current=Math.min(page,Math.max(0,Math.ceil(items.length/5)-1));
 if(!items.length)return <p className="energy-plan-business-empty">本版没有人工修改。出清锚点带来的自动来源差量另列，不计入人工差量。</p>;
 return <><table className="energy-plan-business-change-table"><thead><tr><th>时段与分项</th><th>调整前</th><th>本版参考</th><th>差量与理由</th></tr></thead><tbody>{items.slice(current*5,current*5+5).map(({point,kind,value:m})=>{
  const previous=numeric(m.previous_adopted_value)?m.previous_adopted_value:null,delta=previous!==null?(numeric(m.adopted_change)?m.adopted_change:m.value-previous):m.delta;
  return <tr key={point.start+kind}><th scope="row"><button type="button" onClick={()=>choose(point.start)}>{slot(point)}</button><small>{kind==='pv'?'功率 · MW':'价格 · 美元/MWh'}</small></th><td>{fmt(previous??m.original)}<small>{previous===null?'旧记录：原模型参考':'上版参考值'}</small></td><td>{fmt(m.value)}</td><td><b>{delta>0?'+':''}{fmt(delta)}</b><small>{previous===null?'按旧记录的模型差量，未假定上一采用值':'相对上版参考值'}</small><p>{m.reason}</p></td></tr>;
 })}</tbody></table><Page page={current} total={items.length} label="人工差量独立翻页" set={setPage}/></>;
}

export default function EnergyPlanBusiness({plan,selected,choose,curve,editor,openEvidence,openEdit,openRisk,reanalyse,currentBusinessTime,risk}:EnergyPlanBusinessProps){
 const [tab,setTab]=useState('adoption'),[page,setPage]=useState(0),[analysing,setAnalysing]=useState(false),[error,setError]=useState('');
 const activePlan=useRef(plan.id);activePlan.current=plan.id;
 const points=plan.points as Point[],point=points.find(p=>p.start===selected)||points[0];
 useEffect(()=>{setPage(0);setTab('adoption');setError('');setAnalysing(false);},[plan.id]);
 useEffect(()=>{if(plan.analysis.status==='succeeded'&&!plan.analysis.manual_revision)setError('');},[plan.id,plan.analysis.status,plan.analysis.manual_revision]);
 useEffect(()=>{const index=points.findIndex(p=>p.start===selected);if(index>=0)setPage(Math.floor(index/5));},[selected,plan.id]);
 const highlights=useMemo(()=>{
  const pick=(key:'pv'|'price'|'spread',name:string,mode:'max'|'min'|'magnitude')=>{
   const valid=points.filter(p=>numeric(p[key]));if(!valid.length)return null;
   const chosen=valid.reduce((a,b)=>mode==='min'?b[key]!<a[key]!?b:a:mode==='magnitude'?Math.abs(b[key]!)>Math.abs(a[key]!)?b:a:b[key]!>a[key]!?b:a);
   return {name,point:chosen,value:chosen[key]!,unit:key==='pv'?'MW':'美元/MWh'};
  };
  return [pick('pv',plan.archive?'归档出力峰值':'候选出力峰值','max'),pick('price',plan.archive?'归档低价时段':'候选低价时段','min'),pick('spread','重点价差 · 按幅度','magnitude')].filter((x):x is NonNullable<typeof x>=>!!x);
 },[plan.id,points,plan.archive]);
 if(!point||!points.some(p=>numeric(p.pv)||numeric(p.price)))return <section className="energy-plan-business" aria-label="方案采用与审核"><h3>当前范围尚无可采用的本轮预测</h3><p className="energy-plan-business-empty">已有真实分项可保留草案；当前没有可核对采用值，不能以历史曲线或零值补成完成方案。</p></section>;
 const stale=!!plan.analysis.manual_revision;
 const running=['pending','running','queued','analysing'].includes(plan.analysis.status);
 const excluded=new Set(plan.evidence.filter(f=>f.kind==='project_document'||f.kind==='project_requirement').map(f=>f.id));
 const supported=plan.evidence.filter(f=>!excluded.has(f.id)),byId=new Map(supported.map(f=>[f.id,f]));
 const recommendations=plan.analysis.status==='succeeded'&&!stale?plan.analysis.recommendations.filter(r=>r.evidence.some(id=>byId.has(id))):[];
 const primary=recommendations[0],alternatives=recommendations.slice(1,3);
 const riskReport:PlanBusinessRisk|undefined=risk??(plan.analysis.adopted_risk?{state:'ready',warnings:plan.analysis.adopted_risk.warnings.map(w=>({name:w.name,text:w.text,start:w.start}))}:undefined);
 const selectedWarnings=riskReport?.warnings.filter(w=>w.start===point.start||w.starts?.includes(point.start)||!w.start&&!w.starts?.length)||[];
 const past=!!currentBusinessTime&&Number.isFinite(Date.parse(currentBusinessTime))&&Date.parse(point.start)<Date.parse(currentBusinessTime);
 const editable=!plan.archive&&point.editable!==false&&!past;
 const status=plan.archive?'本版已确认归档 · 只读':stale?'人工候选已另存 · 待按新值研判':running?'本版数值已保存 · 正在研判':plan.analysis.status==='succeeded'?'本版研判已保存 · 待人工采用':'本版数值已保存 · 文字研判未完成';
 const current=Math.min(page,Math.max(0,Math.ceil(points.length/5)-1));
 async function analyse(){if(!reanalyse||analysing||running||plan.archive)return;const id=plan.id;setAnalysing(true);setError('');try{await reanalyse();}catch{if(activePlan.current===id)setError('本版重新研判未完成，保存数值和原分析保持不变。');}finally{if(activePlan.current===id)setAnalysing(false);}}
 function chips(ids:string[]){return <div className="energy-plan-business-citations">{ids.map(id=>byId.get(id)).filter((f):f is Evidence=>!!f).slice(0,3).map(f=>openEvidence?<button type="button" key={f.id} onClick={()=>{if(f.start)choose(f.start);openEvidence(f);}}>{f.name}{numeric(f.value)?' '+fmt(f.value)+' '+f.unit:''}</button>:<span key={f.id}>{f.name}{numeric(f.value)?' '+fmt(f.value)+' '+f.unit:''}</span>)}</div>;}
 return <section className="energy-plan-business" aria-label="方案采用与审核">
  <header className="energy-plan-business-heading"><div><h3>{plan.purpose==='day_ahead'?'日前量价采用':plan.purpose==='counterfactual'?'反事实方案研究':'日内量价采用'} <span>第{plan.version}版</span></h3><p>{status}</p></div>{openEvidence&&<button type="button" className="energy-text-button" onClick={()=>openEvidence()}>来源与固定版本</button>}</header>
  <div className="energy-plan-business-scope"><span>目标日 <b>{plan.day}</b></span><span>信息截止 <b>{utc(plan.cutoff_at)} UTC</b></span><span>覆盖 <b>{utc(plan.coverage_start)}—{utc(plan.coverage_end)} UTC</b></span><span>生成 <b>{utc(plan.created_at)} UTC</b></span>{plan.archive&&<span>采用确认 <b>{utc(plan.archive.created_at)} UTC</b></span>}</div>
  <div className="energy-plan-business-grid"><div className="energy-plan-business-main"><div className="energy-plan-business-curve">{curve??<FixedCurves points={points} selected={point.start} choose={choose} archived={!!plan.archive}/>}</div>
   {!!highlights.length&&<div className="energy-plan-business-highlights" aria-label="采用曲线重点时段">{highlights.map(h=><button type="button" key={h.name} onClick={()=>choose(h.point.start)} aria-pressed={h.point.start===point.start}><span>{h.name}</span><b>{fmt(h.value)} <small>{h.unit}</small></b><em>{slot(h.point)}</em></button>)}</div>}
   <nav className="energy-plan-business-tabs" aria-label="方案业务内容"><button type="button" aria-current={tab==='adoption'?'page':undefined} onClick={()=>setTab('adoption')}>采用建议</button><button type="button" aria-current={tab==='changes'?'page':undefined} onClick={()=>setTab('changes')}>人工差量</button><button type="button" aria-current={tab==='hours'?'page':undefined} onClick={()=>setTab('hours')}>完整时段</button></nav>
   {error&&<p role="alert" className="energy-error">{error}</p>}
   {tab==='adoption'&&<div className="energy-plan-business-advice"><article><h4>主建议</h4>{primary?<><strong>{primary.title}</strong><p>{primary.text}</p>{chips(primary.evidence)}</>:<><p>{stale?'采用值已改变，原版本文字不作为本版完整判断。':running?'正在按当前固定数值核对证据并形成判断。':'当前缺本版完整专业判断，数值、风险核对与人工采用流程分别保留。'}</p>{reanalyse&&!plan.archive&&<button type="button" disabled={analysing||running} onClick={()=>void analyse()}>{analysing||running?'正在研判…':stale?'按新值重新研判':'研判本版采用值'}</button>}</>}</article><article><h4>备选与触发条件</h4>{alternatives.length?alternatives.map((r,i)=><div key={i}><strong>{r.title}</strong><p>{r.text}</p>{chips(r.evidence)}</div>):<p>{stale?'先完成本版重新研判，再核对备选动作和触发依据。':'尚无带依据的不同动作备选，不以固定比例凑方案。'}</p>}</article></div>}
   {tab==='changes'&&<Changes key={plan.id} points={points} choose={choose}/>}
   {tab==='hours'&&<><table className="energy-plan-business-hour-table"><thead><tr><th>UTC小时</th><th>采用功率<br/>MW</th><th>模型价格<br/>美元/MWh</th><th>采用价格<br/>美元/MWh</th></tr></thead><tbody>{points.slice(current*5,current*5+5).map(p=><tr key={p.start} aria-selected={p.start===point.start}><th scope="row"><button type="button" onClick={()=>choose(p.start)}>{slot(p)}</button></th><td>{fmt(p.pv)}</td><td>{fmt(p.model_price)}</td><td>{fmt(p.price)}{p.price_anchor?.kind==='cleared_day_ahead'&&!p.manual.price&&<small>出清锚自动派生</small>}</td></tr>)}</tbody></table><Page page={current} total={points.length} label="采用时段独立翻页" set={setPage}/></>}
  </div><aside className="energy-plan-business-detail">{editor??<><header><h4>{plan.archive?'归档参考时段':'候选参考时段'}</h4><strong>{slot(point)} <small>UTC</small></strong><p>市场当地 {marketTime(point.start)}</p></header><dl><div><dt>{plan.archive?'归档功率':'候选功率'}</dt><dd>{fmt(point.pv)} <small>MW</small></dd></div><div><dt>{plan.archive?'归档价格':'候选价格'}</dt><dd>{fmt(point.price)} <small>美元/MWh</small></dd></div></dl>{point.price_anchor?.kind==='cleared_day_ahead'&&<div className="energy-plan-business-anchor"><span>已揭示日前出清锚</span><b>{fmt(point.price_anchor.value)} {numeric(point.spread)?<>{point.spread<0?'−':'＋'} {fmt(Math.abs(point.spread))}</>:'＋ 缺价差'}＝{fmt(point.price_anchor.business_value)}</b><small>美元/MWh · 自动来源差量 {fmt(point.price_anchor.automatic_delta)}，不是人工修改</small></div>}{openEdit&&!plan.archive&&<button type="button" className="primary-button" disabled={!editable} onClick={()=>openEdit(point.start)}>{past||point.editable===false?'此区间只读':'修改本时段参考'}</button>}{plan.archive&&<p className="energy-plan-business-readonly">归档只读；此确认不等于已向市场申报或被接受。</p>}</>}
   <div className="energy-plan-business-risk"><h4>本版风险与待核事项</h4>{riskReport?.state==='ready'?<><p>{riskReport.warnings.length}项待核对 · 本时段{selectedWarnings.length}项</p>{selectedWarnings.slice(0,2).map((w,i)=><p key={i}>{w.name}</p>)}</>:<p>{riskReport?.state==='failed'?'本版风险计算未完成，不能当作无风险。':'本版风险待核对，资料缺项不视为低风险。'}</p>}{openRisk&&<button type="button" onClick={()=>openRisk(point.start)}>核对触发与处理</button>}</div>
   {plan.money.missing.length>0&&<p className="energy-plan-business-money">正式金额待补：{plan.money.missing.join('、')}。不影响已有量价参考。</p>}
  </aside></div>
 </section>;
}
