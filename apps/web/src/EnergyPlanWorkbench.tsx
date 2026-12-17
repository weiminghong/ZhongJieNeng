import {useEffect,useRef,useState} from 'react';
import EnergyTradeGroups,{type TradeBook} from './EnergyTradeGroups';
import {Pages} from './EnergyDetail';
import {fmt,operationKey,request,useResource} from './api';

import BusinessSelect from './BusinessSelect';
import EnergyPlanDetails from './EnergyPlanDetails';
import EnergyPlanRange from './EnergyPlanRange';
import EnergyRollingBusiness from './EnergyRollingBusiness';
import EnergyPlanChecks,{type PlanChecks} from './EnergyPlanChecks';
import EnergyPlanReferences from './EnergyPlanReferences';
import EnergyPlanImprovements from './EnergyPlanImprovements';
import EnergyPlanFocus from './EnergyPlanFocus';
import EnergyBusinessCalculation from './EnergyBusinessCalculation';
import EnergyDocumentDownload from './EnergyDocumentDownload';
import EnergyPlanBusinessFields,{type PlanBusinessState} from './EnergyPlanBusinessFields';
import './styles/energy-plan-unified.css';
import {analysisReady,fullTime,planActions,sameScope,timeBlocked,type WorkbenchPlan,type PlanDetail,type PlanTask,type PlanWorkbenchProps} from './energyPlanWorkbenchState';
import './styles/energy-plan-workbench.css';
import './styles/energy-plan-office.css';
import './styles/energy-plan-clean.css';

export default function EnergyPlanWorkbench(props:PlanWorkbenchProps){
 const identity=[props.planId,props.ctx.source_id,props.ctx.day,props.ctx.cutoff,props.ctx.mode,props.ctx.bundle_id||''].join('|');
 return <PlanPanel key={identity} {...props}/>;
}

function PlanPanel({ctx,planId,setPlanId,selected,choose,revision,changed,openPrediction}:PlanWorkbenchProps){
 const [localRevision,setLocalRevision]=useState(0),[historyPage,setHistoryPage]=useState(0);
 const resource=useResource<WorkbenchPlan&{trade?:TradeBook}>(planId?'/api/v1/energy/plans/'+encodeURIComponent(planId):null,revision+':'+localRevision,ctx.simulation?2000:0);
 const checks=useResource<PlanChecks>(planId?'/api/v1/energy/plans/'+encodeURIComponent(planId)+'/checks?page='+historyPage:null,revision+':'+localRevision,ctx.simulation?2000:0);
 const business=useResource<PlanBusinessState>(planId?'/api/v1/energy/plans/'+encodeURIComponent(planId)+'/business':null,revision+':'+localRevision,ctx.simulation?2000:0);
 const [confirmedDraft,setConfirmedDraft]=useState(''),[replacement,setReplacement]=useState(''),[approval,setApproval]=useState(''),[includeRetained,setIncludeRetained]=useState(false);
 const account=useResource<{user:{display_name:string}|null}>('/api/v1/auth/session');
 const [note,setNote]=useState(''),[checking,setChecking]=useState(false);
 const [busy,setBusy]=useState(''),[error,setError]=useState(''),[message,setMessage]=useState(''),[detail,setDetail]=useState<PlanDetail>(null),[references,setReferences]=useState(false);
 const [reviewPage,setReviewPage]=useState(0),[opinionsOpen,setOpinionsOpen]=useState(false),[adjustmentsOpen,setAdjustmentsOpen]=useState(false);
 const [job,setJob]=useState(()=>sessionStorage.getItem('cecep-reassessment:'+planId)||'');
 const attempt=useRef<{body:string;key:string}|null>(null),alive=useRef(true),working=useRef(false),delivered=useRef('');
 const task=useResource<PlanTask>(job?'/api/v1/energy/tasks/'+encodeURIComponent(job):null,0,1400);
 const plan=resource.data,point=plan?.points.find(p=>p.start===selected)||plan?.points[0];
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useEffect(()=>{
  if(!job||!task.data||!plan)return;
  if(task.data.state==='failed'){setError(task.data.message);return;}
  if(task.data.state!=='succeeded'||!task.data.plan_id||delivered.current===job)return;
  const resultId=task.data.plan_id,controller=new AbortController();
  void request<WorkbenchPlan>('/api/v1/energy/plans/'+encodeURIComponent(resultId),undefined,controller.signal).then(result=>{
   if(!alive.current||controller.signal.aborted)return;
   if(!sameScope(result,ctx)||result.bundle_id!==plan.bundle_id||result.parent_id!==plan.id)throw new Error('研判回执与本版范围不一致，请在原版本记录核对。');
   delivered.current=job;sessionStorage.removeItem('cecep-reassessment:'+plan.id);setJob('');setPlanId(resultId);changed();
  }).catch(e=>{if(alive.current&&!controller.signal.aborted)setError((e as Error).message);});
  return()=>controller.abort();
 },[task.data?.state,task.data?.plan_id,job,plan?.id]);
 if(!planId)return <section className="energy-empty-page"><h2>请选择一份方案</h2><p>未选择预测结果</p></section>;
 if(resource.error&&!plan)return <p className="energy-error" role="alert">{resource.error}</p>;
 if(!plan)return <section className="plan-workbench-loading" aria-busy="true"><h2>正在读取固定方案…</h2></section>;
 if(!point)return <section className="energy-empty-page"><h2>本版没有可显示时段</h2><p>预测绑定或覆盖范围待核对</p></section>;
 const matches=sameScope(plan,ctx),position=planActions(plan,ctx);
 const activeTask=!!job&&(!task.data||['pending','running'].includes(task.data.state));
 const locked=!!busy||activeTask||checking,ready=analysisReady(plan);
 const editable=!position.readOnlyReason&&!resource.error;
 const scope={source_id:plan.source_id,day:plan.day,cutoff:plan.cutoff_at,mode:plan.mode,...(plan.simulation?{expected_simulation_revision:plan.simulation.current_revision}:{})};
 const report=checks.data?.plan_id===plan.id?checks.data:null;
 const selection=plan.purpose==='intraday'?(includeRetained?'with_retained':'revised_only'):'day_ahead';
 const preview=business.data?.adoption_previews?.[selection];
 const binding=preview&&report?.review_token?preview.scope_hash+report.review_token:'';
 const businessConfirmed=!!business.data?.draft&&confirmedDraft===business.data.draft.id;
 const replaced=!!preview?.replacements?.length;
 const approvedReplacement=replaced&&!!binding&&replacement===binding;
 const failed=plan.analysis.status==='provider_failed'||plan.analysis.status==='failed';
 const generationReason=position.readOnlyReason|| (resource.error?'方案读取失败，请稍后核对。':locked?activeTask?'本版研判正在执行。':'本版操作正在保存。':'');
 const approvalReason=(report?.can_review===false?'当前身份没有业务审核权限。':'')||position.readOnlyReason|| (resource.error?'方案读取失败，暂不能审核。':locked?activeTask?'本版研判正在执行，完成后审核输出。':'正在保存本版操作。':!ready?failed?'本版研判失败，尚无完整输出可审核。':'本版尚未生成完整输出，请先生成方案。':checks.error?'审核状态读取失败，请稍后核对。':!report?'正在读取本版审核状态。':!report.total?'本版没有可审核的完整输出，请重新生成方案。':!report.all_passed?`还有${report.total-report.passed}条输出未通过审核。`:!plan.points.some(p=>!timeBlocked(plan,p))?'当前没有可采用的未来时段。':note.trim().length<3?'请填写至少三个字的整版审核意见。':'');
 const businessReason=business.data?.basis_issues?.length?business.data.basis_issues[0].name:business.error?'业务资料读取失败，暂不能归档。':business.data?.draft&&!business.data.analysis_current?'合同或申报草案已更新，请重新研判。':business.data?.draft&&!businessConfirmed?'请核对本版合同、申报草案与业务风险。':'';
 const windowReason=plan.simulation?.adoption_window?.allowed===false?plan.simulation.adoption_window.reason:'';
 const changedAfterReview=!!approval&&approval!==binding;
 const finalApprovalReason=windowReason||businessReason||approvalReason||(!binding?'正在核对采用范围。':
  replaced&&!approvedReplacement?'请核对生效值与本版差异，确认是否替换。':
  changedAfterReview?'审核记录或时段已更新，请重新核对整版意见。':'');
 const canArchive=!finalApprovalReason;
 const status=plan.archive?'已确认归档':!position.latest?`旧版本 · ${failed?'研判失败':ready?'已保存输出':'研判未完成'}`:position.readOnlyReason?'历史记录':failed?'研判失败':!ready?'研判未完成':report?.all_passed?'逐条审核已通过':'待逐条审核';
 const refresh=()=>{setLocalRevision(n=>n+1);changed();};
 async function command(kind:'archive'|'reassess'){
  if(working.current||!plan||!point)return;
  if(kind==='archive'&&!canArchive||kind==='reassess'&&(!editable||locked))return;
  const payload={...scope,...(kind==='archive'?{reason:note.trim(),confirmed:true,adoption_scope:selection,retained_confirmed:includeRetained,adoption_scope_hash:preview?.scope_hash,
    review_token:report?.review_token,replacement_confirmed:approvedReplacement,...(business.data?.draft?{business_draft_id:business.data.draft.id,business_confirmed:businessConfirmed}:{})}:{selected_start:point.start,reason:'按本版固定采用值核对量价关系、风险、反例与引用依据。'})};
  const signature=JSON.stringify([kind,plan.id,payload]);if(attempt.current?.body!==signature)attempt.current={body:signature,key:operationKey()};
  working.current=true;setBusy(kind);setError('');setMessage('');
  try{
   const result=await request<{job_id?:string;message?:string}>('/api/v1/energy/plans/'+encodeURIComponent(plan.id)+'/'+kind,{key:attempt.current.key,payload});
   if(kind==='reassess'&&result.job_id)sessionStorage.setItem('cecep-reassessment:'+plan.id,result.job_id);
   if(!alive.current)return;
   attempt.current=null;
   if(kind==='reassess'){if(!result.job_id)throw new Error('未取得研判任务回执，请核对原版本。');setJob(result.job_id);return;}
   refresh();setMessage(result.message||'当前版本已归档。');setNote('');
  }catch(e){if(alive.current)setError((e as Error).message);}finally{working.current=false;if(alive.current)setBusy('');}
 }
 function showOverlay(kind:'opinions'|'adjustments'|'references'|'detail',view:NonNullable<PlanDetail>='support'){setOpinionsOpen(false);setAdjustmentsOpen(false);setReferences(false);setDetail(null);if(kind==='opinions')setOpinionsOpen(true);else if(kind==='adjustments')setAdjustmentsOpen(true);else if(kind==='references')setReferences(true);else setDetail(view);}

 const choices=ctx.plans.some(p=>p.id===plan.id)?ctx.plans:[plan,...ctx.plans];
 return <section className="plan-workbench plan-office plan-office-clean" aria-label="量价方案工作区">
  <header className="plan-office-heading"><div><h2>{plan.purpose==='day_ahead'?'日前量价方案':'日内调整方案'}</h2><span>第{plan.version}版</span><span className="mq-plan-state">{plan.trade&&!plan.trade.restricted&&plan.trade.schedule.length?'按组采用':status}</span></div><div className="plan-office-tools">
   {choices.length>1&&<BusinessSelect aria-label="选择保存方案" value={plan.id} disabled={locked} onChange={e=>setPlanId(e.target.value)}>{choices.map(p=><option value={p.id} key={p.id}>第{p.version}版 · {p.purpose==='day_ahead'?'日前':'日内'} · {fullTime(p.created_at).slice(5,16)} UTC · {'archived_at' in p?p.archived_at?'已归档':'待核对':p.archive?'已归档':'待核对'}</option>)}</BusinessSelect>}
   {!plan.trade&&<EnergyDocumentDownload path={'/api/v1/energy/plans/'+plan.id+'/document?'+new URLSearchParams({revision:String(business.data?.draft?.revision||0),checks:String(report?.history_total||0),archived:String(!!plan.archive)})} name="方案" disabled={locked||!report||!business.data||!matches}/>}
   <button type="button" onClick={()=>showOverlay('opinions')}>改进意见</button><button type="button" onClick={()=>showOverlay('detail','support')}>依据与记录</button>
   <button type="button" className="primary-button" disabled={!!generationReason} title={generationReason||undefined} aria-describedby={position.readOnlyReason?'plan-generation-reason':undefined} onClick={()=>void command('reassess')}>{busy==='reassess'?'正在提交…':activeTask?'正在研判…':ready?'重新研判':'生成方案'}</button>
  </div></header>
  {position.readOnlyReason&&<div className="plan-office-position" role="status"><p id="plan-generation-reason">{plan.trade&&!plan.trade.restricted&&plan.trade.schedule.length?'当前限制仅适用于新调整，已采用时段按下方记录履约。':position.readOnlyReason}</p>{!position.latest&&<button type="button" disabled={locked} onClick={()=>setPlanId(position.newest.id)}>查看第{position.newest.version}版</button>}</div>}
  {!matches&&<p className="energy-error" role="alert">当前日期或截止与本方案不同，已暂停操作。<button type="button" onClick={()=>setPlanId(plan.id)}>返回本版范围</button></p>}
  {(error||resource.error||task.error)&&<p className="energy-error" role="alert">{error||resource.error||task.error}</p>}{message&&<p className="energy-success" role="status">{message}</p>}
  {(activeTask||busy==='reassess')&&<div className="plan-office-progress" role="status" aria-busy="true"><strong>{task.data?.state==='running'?'正在核对依据并生成建议':'等待研判执行'}</strong><span>{task.data?.message||'正在提交当前固定版本。'}</span></div>}
  {plan.simulation&&<EnergyRollingBusiness key={'rolling:'+plan.id} planId={plan.id} revision={[revision,localRevision,plan.simulation.current_revision].join(':')} locked={locked} pick={id=>{setPlanId(id);changed();}}/>}
  <EnergyPlanRange schedule={plan.trade&&!plan.trade.restricted?plan.trade.schedule:undefined} plan={plan} business={business.data} point={point.start} choose={choose}/>

  {plan.trade?<EnergyTradeGroups key={plan.trade.restricted?'restricted':plan.trade.edition} book={plan.trade} changed={refresh} locked={locked||!matches}/>:<>
  <section className="mq-plan-audit" aria-label="本版方案审核">
   <EnergyPlanChecks page={reviewPage} onPageChange={setReviewPage} key={plan.id} plan={plan} data={report} error={checks.error} disabled={!editable||!ready||locked} scope={scope} actorName={account.data?.user?.display_name||'姓名未提供'} onBusy={setChecking} saved={refresh} historyPage={historyPage} setHistoryPage={setHistoryPage}/>
   <div className="mq-plan-conditions"><section className="plan-business-review" aria-label="本次采用范围"><h3>本次采用范围</h3><p>{plan.archive?'本版确认 '+(business.data?.scope?.confirmed.count??'—')+' 个时段，当前生效 '+(business.data?.scope?.effective.count??'—')+' 个时段':'拟采用 '+(preview?.count??'—')+' 个时段'}</p>{editable&&plan.purpose==='intraday'&&!!plan.simulation?.adoption_window?.retained_starts?.length&&<label><input type="checkbox" aria-label="同时确认沿用日前参考" checked={includeRetained} disabled={locked||!!plan.archive} onChange={e=>{setIncludeRetained(e.target.checked);setReplacement('');}}/>另确认沿用日前参考 {plan.simulation.adoption_window.retained_starts.length} 个时段（不计为本次修订）</label>}</section>{business.data?.draft&&<section className="plan-business-review" aria-label="业务方案人工核对"><h3>合同与申报草案 · 第{business.data.draft.revision}版</h3><label><input type="checkbox" aria-label="已核对合同申报草案" checked={businessConfirmed} disabled={locked||!!plan.archive||!business.data.analysis_current} onChange={e=>setConfirmedDraft(e.target.checked?business.data?.draft?.id||'':'')}/>已核对本版合同、申报草案及业务风险</label></section>}</div>
   {editable&&replaced&&preview&&<ReplacementReview key={preview.scope_hash} rows={preview.replacements} plan={plan} confirmed={approvedReplacement} disabled={locked||!binding||!report?.all_passed||!report?.can_review} confirm={v=>setReplacement(v?binding:'')}/>}
   <section className="plan-office-adoption business-plan-final-review" aria-label="整版人工审核"><div><strong>{plan.archive?'本版已确认采用并归档':!editable?'本版只读':!ready?'本版暂无完整审核输出':report?.all_passed?'全部条目已通过，待整版审核':`逐条审核 ${report?.passed||0}/${report?.total||0} 项通过`}</strong><small id="plan-approval-reason">{plan.archive?fullTime(plan.archive.created_at):finalApprovalReason}</small>{!plan.archive&&!!preview?.starts.length&&<span>本次生效从 {preview.starts[0].slice(11,16)} UTC 起</span>}</div>{!plan.archive&&<>{editable&&ready&&<label><input aria-label="整版审核意见" value={note} maxLength={1200} disabled={locked} placeholder="整版审核意见" onChange={e=>{setNote(e.target.value);setApproval(e.target.value&&report?.all_passed?binding:'');}}/></label>}<button type="button" className="primary-button" disabled={!canArchive} aria-describedby="plan-approval-reason" onClick={()=>void command('archive')}>{busy==='archive'?'正在归档…':'确认采用并归档'}</button></>}</section>
  </section>
  <EnergyPlanBusinessFields key={"business:"+plan.id} plan={plan} ctx={ctx} data={business.data} error={business.error} editable={editable&&!locked} changed={()=>{setConfirmedDraft('');refresh();}}/>
  <EnergyBusinessCalculation key={'calculation:'+plan.id} plan={plan} business={business.data} changed={refresh}/></>}
  <EnergyPlanFocus plan={plan} point={point} choose={choose} detailsOpen={adjustmentsOpen} closeDetails={()=>setAdjustmentsOpen(false)} openEvidence={()=>showOverlay('detail','evidence')} openChanges={()=>showOverlay('detail','changes')} openReferences={()=>showOverlay('references')} openSupport={()=>showOverlay('detail','support')}/>
  <div className="plan-clean-detail-entry"><button type="button" onClick={()=>showOverlay('adjustments')}>调整详情</button></div>
  <EnergyPlanImprovements key={'improvements:'+plan.id} plan={plan} selectedStart={point.start} choose={choose} open={opinionsOpen} close={()=>setOpinionsOpen(false)} openEvidence={()=>showOverlay('detail','evidence')}/>
  {references&&<EnergyPlanReferences plan={plan} point={point} choose={choose} close={()=>setReferences(false)}/>}
  {detail&&<EnergyPlanDetails key={plan.id+detail} plan={plan} view={detail} point={point} choose={choose} close={()=>setDetail(null)} pickVersion={setPlanId} openPrediction={openPrediction} openReferences={()=>showOverlay('references')}/>}
 </section>;
}

type ReplacementRows=NonNullable<PlanBusinessState['adoption_previews']>[string]['replacements'];
function ReplacementReview({rows,plan,confirmed,disabled,confirm}:{rows:ReplacementRows;plan:WorkbenchPlan;confirmed:boolean;disabled:boolean;confirm:(value:boolean)=>void}){
 const [page,setPage]=useState(0);
 const change=(a:number|null,b:number|null|undefined)=>{
  const delta=a!=null&&b!=null?b-a:null;
  return fmt(a)+' → '+fmt(b)+(delta===null?'':' （'+(delta>0?'+':'')+fmt(delta)+'）');
 };
 return <section className="plan-replace" aria-label="替换生效方案">
  <h3>将替换 {rows.length} 个时段的生效方案</h3>
  {rows.slice(page*5,page*5+5).map(old=>{
   const point=plan.points.find(x=>x.start===old.start);
   return <div key={old.start}>
    <strong>{old.start.slice(11,16)} UTC</strong>
    <span>原方案截止 {fullTime(old.cutoff).slice(0,16)} UTC · 第{old.version}版</span>
    <span>功率 {change(old.pv,point?.pv)} MW</span>
    <span>参考价 {change(old.price,point?.price)} 美元/MWh</span>
   </div>;
  })}
  {rows.length>5&&<Pages page={page} set={setPage} pages={Math.ceil(rows.length/5)} total={rows.length}/>}
  <label><input type="checkbox" disabled={disabled} checked={confirmed} onChange={e=>confirm(e.target.checked)}/>确认用本版替换上述 {rows.length} 个时段</label>
 </section>;
}
