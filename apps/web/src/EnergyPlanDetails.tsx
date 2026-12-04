import {useState} from 'react';
import {fmt} from './api';
import {businessText} from './presentation';
import EnergyDialog from './EnergyDialog';
import {Pages,moduleName} from './EnergyDetail';
import {PlanAgentTrace} from './EnergyAgentAssistant';
import {fullTime,slot,type WorkbenchPlan,type PlanDetail,type WorkbenchPoint} from './energyPlanWorkbenchState';
import type {Module} from './energyTypes';

type BodyView=Exclude<NonNullable<PlanDetail>,'support'>;
type DetailProps={plan:WorkbenchPlan;view:NonNullable<PlanDetail>;point:WorkbenchPoint;choose:(s:string)=>void;pickVersion:(id:string)=>void;close:()=>void;openPrediction?:(module:Module,start:string)=>void};
const detailTitles={evidence:'本版引用依据',risk:'采用值风险核对',records:'版本与操作记录',inputs:'绑定预测与输入',advice:'本版建议、条件与备选',changes:'人工修改记录',trace:'本版执行记录',support:'方案依据与记录'};
export default function EnergyPlanDetails(props:DetailProps){
 const [section,setSection]=useState<BodyView>(props.view==='support'?'advice':props.view);
 return <EnergyDialog wide title={detailTitles[props.view]} close={props.close}>{props.view==='support'&&<nav className="energy-tabs plan-workbench-support-tabs" aria-label="依据与记录内容">{([['advice','建议原文'],['evidence','引用依据'],['risk','风险核对'],['inputs','绑定预测'],['records','版本与修改'],['trace','执行记录']] as [BodyView,string][]).map(([key,name])=><button type="button" key={key} aria-current={section===key?'page':undefined} onClick={()=>setSection(key)}>{name}</button>)}</nav>}<DetailBody key={props.plan.id+section} {...props} view={section}/></EnergyDialog>;
}

function DetailBody({plan,view,point,choose,pickVersion,close,openPrediction}:Omit<DetailProps,'view'>&{view:BodyView}){
 const [page,setPage]=useState(0),[tab,setTab]=useState(view==='changes'?'changes':view==='trace'?'trace':'versions');
 const warnings=[...(plan.analysis.adopted_risk?.warnings||[]),...(plan.analysis.adopted_risk?.resolved||[])];
 const changes=plan.points.flatMap(p=>Object.entries(p.manual).map(([key,m])=>({point:p,key,...m})));
 const facts=plan.evidence,items=view==='risk'?warnings:view==='evidence'?facts:tab==='changes'?changes:plan.versions;
 const pages=Math.max(1,Math.ceil(items.length/5)),current=Math.min(page,pages-1);
 const modules:Module[]=plan.purpose==='day_ahead'?['pv_day','price_day']:['pv_day','price_day','pv_update','price_update'];
 return <div className="plan-workbench-details">
  <p className="plan-workbench-detail-scope">{plan.day} · {plan.purpose==='day_ahead'?'日前量价':'日内调整'} · 第{plan.version}版</p>
  {view==='advice'&&plan.analysis.manual_revision&&<p role="status" className="energy-note">以下为修改前的分析记录；当前采用值尚待重新研判。</p>}
  {view==='advice'?<><p>{businessText(plan.analysis.summary)}</p>{[...plan.analysis.recommendations,...plan.analysis.counterview].map((r,i)=><article key={i}><h3>{i===0?'主建议':i===1?'备选':'反方核对'} · {businessText(r.title)}</h3><p>{businessText(r.text)}</p>{r.evidence.map(id=>facts.find(f=>f.id===id)).filter((f):f is NonNullable<typeof f>=>!!f).map(f=><p key={f.id}><b>{businessText(f.name)}</b>{f.start&&<button type="button" className="energy-text-button" onClick={()=>choose(f.start!)}>定位时段</button>} · {businessText(f.text)}</p>)}</article>)}</>:view==='inputs'?<><dl className="plan-workbench-record-summary"><div><dt>信息截止</dt><dd>{fullTime(plan.cutoff_at)}</dd></div><div><dt>固定覆盖</dt><dd>{fullTime(plan.coverage_start)}—{fullTime(plan.coverage_end)}</dd></div></dl><div className="plan-workbench-input-links">{modules.map(module=><div key={module}><strong>{moduleName[module]}</strong><span>{plan.runs?.[module]?'已绑定本版保存预测':'本版缺保存预测'}</span><button type="button" disabled={!plan.runs?.[module]||!openPrediction} onClick={()=>{close();openPrediction?.(module,point.start);}}>核对本次模型输入</button></div>)}</div></>:view==='risk'?<><p>按本版保存采用值核对；人工修改后由规则重新计算。</p>{warnings.slice(current*5,current*5+5).map(w=><article key={w.key}><header><h3>{businessText(w.name)}</h3><span>{w.transition==='resolved'?'已解除':w.state==='missing'?'资料缺项':'待核对'}</span></header>{w.start&&<button type="button" className="energy-text-button" onClick={()=>choose(w.start!)}>定位 {w.start.slice(11,16)} UTC</button>}<p>{businessText(w.resolution||w.text)}</p></article>)}{!warnings.length&&<p>{plan.analysis.adopted_risk?'当前已登记条件未触发警告。':'该历史版本没有保存风险核对。'}</p>}</>:view==='evidence'?<>{facts.slice(current*5,current*5+5).map(f=><article key={f.id}><header><h3>{businessText(f.name)}</h3>{f.start&&<button type="button" className="energy-text-button" onClick={()=>choose(f.start!)}>定位时段</button>}</header>{f.value!==null&&<strong>{fmt(f.value)} {f.unit}</strong>}<p>{businessText(f.text)}</p>{f.source_location&&<small>{businessText(f.source_location)}</small>}{f.document_id&&<a href={'/api/v1/energy/documents/'+encodeURIComponent(f.document_id)+'/original'} target="_blank" rel="noreferrer">查看原件</a>}</article>)}{!facts.length&&<p>本版没有可读取的引用依据。</p>}</>:<>
   <nav className="energy-tabs" aria-label="方案记录分类">{[['versions','版本'],['changes','人工修改'],['trace','研判过程']].map(([key,name])=><button type="button" key={key} aria-current={tab===key?'page':undefined} onClick={()=>{setTab(key);setPage(0);}}>{name}</button>)}</nav>
   {tab==='trace'?<PlanAgentTrace planId={plan.id}/>:tab==='changes'?<>{changes.slice(current*5,current*5+5).map((m,i)=><article key={m.point.start+m.key+i}><header><h3>{slot(m.point)} · {m.key==='pv'?'功率':'价格'}</h3><button type="button" className="energy-text-button" onClick={()=>choose(m.point.start)}>定位时段</button></header><p>{fmt(m.previous_adopted_value??m.original)} → {fmt(m.value)} · 较原模型 {m.delta>0?'+':''}{fmt(m.delta)} {m.key==='pv'?'MW':'美元/MWh'}</p><p>{businessText(m.reason)}</p></article>)}{!changes.length&&<p>本版没有人工数值修改。</p>}</>:<><dl className="plan-workbench-record-summary"><div><dt>创建</dt><dd>{plan.created_by_name||plan.actor_name||'姓名未提供'} · {fullTime(plan.versions[0]?.created_at||plan.created_at)}</dd></div><div><dt>本版修改</dt><dd>{plan.modified_by_name||plan.actor_name||'姓名未提供'} · {fullTime(plan.created_at)}</dd></div><div><dt>审核归档</dt><dd>{plan.archive?(plan.archive.reviewer_name||plan.archive.actor_name||'姓名未提供')+' · '+fullTime(plan.archive.created_at):'待审核'}</dd></div></dl>{plan.archive&&<p>审核意见：{businessText(plan.archive.reason)}</p>}{plan.versions.slice(current*5,current*5+5).map(v=><article key={v.id}><header><h3>第{v.version}版 · {v.archived?'已归档':'待核对'}</h3><button type="button" disabled={v.id===plan.id} onClick={()=>{close();pickVersion(v.id);}}>查看此版</button></header><small>{fullTime(v.created_at)}</small><p>{businessText(v.reason)}</p></article>)}</>}
  </>}
  {!['inputs','advice'].includes(view)&&tab!=='trace'&&<Pages page={current} pages={pages} total={items.length} set={setPage}/>}
 </div>;
}
