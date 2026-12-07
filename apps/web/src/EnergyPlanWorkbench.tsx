import {useEffect,useRef,useState} from 'react';
import {operationKey,request,useResource} from './api';
import {businessText} from './presentation';
import BusinessSelect from './BusinessSelect';
import EnergyPlanDetails from './EnergyPlanDetails';
import EnergyPlanOutline from './EnergyPlanOutline';
import EnergyPlanChecks,{type PlanChecks} from './EnergyPlanChecks';
import EnergyPlanReferences from './EnergyPlanReferences';
import EnergyDialog from './EnergyDialog';
import EnergyPlanImprovements from './EnergyPlanImprovements';
import EnergyPlanFocus from './EnergyPlanFocus';
import './styles/energy-plan-unified.css';
import {analysisReady,fullTime,planActions,sameScope,slot,timeBlocked,type WorkbenchPlan,type PlanDetail,type PlanTask,type PlanWorkbenchProps} from './energyPlanWorkbenchState';
import './styles/energy-plan-workbench.css';
import './styles/energy-plan-office.css';

export default function EnergyPlanWorkbench(props:PlanWorkbenchProps){
 const identity=[props.planId,props.ctx.source_id,props.ctx.day,props.ctx.cutoff,props.ctx.mode,props.ctx.bundle_id||''].join('|');
 return <PlanPanel key={identity} {...props}/>;
}

function PlanPanel({ctx,planId,setPlanId,selected,choose,revision,changed,openPrediction}:PlanWorkbenchProps){
 const [localRevision,setLocalRevision]=useState(0),[historyPage,setHistoryPage]=useState(0);
 const resource=useResource<WorkbenchPlan>(planId?'/api/v1/energy/plans/'+encodeURIComponent(planId):null,revision+':'+localRevision,ctx.simulation?2000:0);
 const checks=useResource<PlanChecks>(planId?'/api/v1/energy/plans/'+encodeURIComponent(planId)+'/checks?page='+historyPage:null,revision+':'+localRevision,ctx.simulation?2000:0);
 const account=useResource<{user:{display_name:string}|null}>('/api/v1/auth/session');
 const [note,setNote]=useState(''),[checking,setChecking]=useState(false);
 const [busy,setBusy]=useState(''),[error,setError]=useState(''),[message,setMessage]=useState(''),[detail,setDetail]=useState<PlanDetail>(null),[references,setReferences]=useState(false);
 const [auditOpen,setAuditOpen]=useState(false),[reviewPage,setReviewPage]=useState(0);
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
 if(!planId)return <section className="energy-empty-page"><h2>请选择一份方案</h2><p>先从当前量价预测打开本轮固定结果。</p></section>;
 if(resource.error&&!plan)return <p className="energy-error" role="alert">{resource.error}</p>;
 if(!plan)return <section className="plan-workbench-loading" aria-busy="true"><h2>正在读取固定方案…</h2></section>;
 if(!point)return <section className="energy-empty-page"><h2>本版没有可显示时段</h2><p>请核对绑定预测及覆盖范围。</p></section>;
 const matches=sameScope(plan,ctx),position=planActions(plan,ctx);
 const activeTask=!!job&&(!task.data||['pending','running'].includes(task.data.state));
 const locked=!!busy||activeTask||checking,ready=analysisReady(plan);
 const editable=!position.readOnlyReason&&!resource.error;
 const scope={source_id:plan.source_id,day:plan.day,cutoff:plan.cutoff_at,mode:plan.mode,...(plan.simulation?{expected_simulation_revision:plan.simulation.current_revision}:{})};
 const report=checks.data?.plan_id===plan.id?checks.data:null;
 const failed=plan.analysis.status==='provider_failed'||plan.analysis.status==='failed';
 const generationReason=position.readOnlyReason|| (resource.error?'方案读取失败，请稍后核对。':locked?activeTask?'本版研判正在执行。':'本版操作正在保存。':'');
 const approvalReason=position.readOnlyReason|| (resource.error?'方案读取失败，暂不能审核。':locked?activeTask?'本版研判正在执行，完成后审核输出。':'正在保存本版操作。':!ready?failed?'本版研判失败，尚无完整输出可审核。':'本版尚未生成完整输出，请先生成方案。':checks.error?'审核状态读取失败，请稍后核对。':!report?'正在读取本版审核状态。':!report.total?'本版没有可审核的完整输出，请重新生成方案。':!report.all_passed?`还有${report.total-report.passed}条输出未通过审核。`:!plan.points.some(p=>!timeBlocked(plan,p))?'当前没有可采用的未来时段。':note.trim().length<3?'请填写至少三个字的整版审核意见。':'');
 const canArchive=!approvalReason;
 const status=plan.archive?'已确认归档':!position.latest?`旧版本 · ${failed?'研判失败':ready?'已保存输出':'研判未完成'}`:position.readOnlyReason?'历史记录':failed?'研判失败':!ready?'研判未完成':report?.all_passed?'逐条审核已通过':'待逐条审核';
 const refresh=()=>{setLocalRevision(n=>n+1);changed();};
 async function command(kind:'archive'|'reassess'){
  if(working.current||!plan||!point)return;
  if(kind==='archive'&&!canArchive||kind==='reassess'&&(!editable||locked))return;
  const payload={...scope,...(kind==='archive'?{reason:note.trim(),confirmed:true}:{selected_start:point.start,reason:'按本版固定采用值核对量价关系、风险、反例与引用依据。'})};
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
 const choices=ctx.plans.some(p=>p.id===plan.id)?ctx.plans:[plan,...ctx.plans];
 const warnings=plan.analysis.adopted_risk?.warnings;
 const riskNames=[...new Set((warnings||[]).map(w=>businessText(w.name)))];
 return <section className="plan-workbench plan-office" aria-label="量价方案工作区">
  <header className="plan-office-heading"><div><h2>量价方案与改进</h2><span>{plan.purpose==='day_ahead'?'日前量价':'日内调整'} · 第{plan.version}版 · {status}</span></div><div className="plan-office-tools">
   {choices.length>1&&<BusinessSelect aria-label="选择保存方案" value={plan.id} disabled={locked} onChange={e=>setPlanId(e.target.value)}>{choices.map(p=><option value={p.id} key={p.id}>第{p.version}版 · {p.purpose==='day_ahead'?'日前':'日内'} · {fullTime(p.created_at).slice(5,16)} UTC · {'archived_at' in p?p.archived_at?'已归档':'待核对':p.archive?'已归档':'待核对'}</option>)}</BusinessSelect>}
   <button type="button" onClick={()=>setAuditOpen(true)} aria-haspopup="dialog" aria-label="查看完整审核">查看完整审核 <small>{report?report.passed+'/'+report.total:'…'}</small></button><button type="button" onClick={()=>setReferences(true)}>量价依据</button><button type="button" onClick={()=>setDetail('support')}>依据与记录</button>
   <button type="button" className="primary-button" disabled={!!generationReason} title={generationReason||undefined} aria-describedby={position.readOnlyReason?'plan-generation-reason':undefined} onClick={()=>void command('reassess')}>{busy==='reassess'?'正在提交…':activeTask?'正在研判…':ready?'重新研判':'生成方案'}</button>
  </div></header>
  {position.readOnlyReason&&<div className="plan-office-position" role="status"><p id="plan-generation-reason">{position.readOnlyReason}</p>{!position.latest&&<button type="button" disabled={locked} onClick={()=>setPlanId(position.newest.id)}>查看第{position.newest.version}版</button>}</div>}
  {!matches&&<p className="energy-error" role="alert">当前日期或截止与本方案不同，已暂停操作。<button type="button" onClick={()=>setPlanId(plan.id)}>返回本版范围</button></p>}
  {(error||resource.error||task.error)&&<p className="energy-error" role="alert">{error||resource.error||task.error}</p>}{message&&<p className="energy-success" role="status">{message}</p>}
  {(activeTask||busy==='reassess')&&<div className="plan-office-progress" role="status" aria-busy="true"><strong>{task.data?.state==='running'?'正在核对依据并生成建议':'等待研判执行'}</strong><span>{task.data?.message||'正在提交当前固定版本。'}</span></div>}
  <section className="unified-plan-scope" aria-label="方案基本信息"><dl><div><dt>覆盖时段</dt><dd>{slot({start:plan.coverage_start,end:plan.coverage_end})} UTC</dd></div><div><dt>信息截止</dt><dd>{fullTime(plan.cutoff_at)}</dd></div><div><dt>绑定预测</dt><dd>{Object.values(plan.runs||{}).filter(Boolean).length} 项保存结果</dd></div><div><dt>适用范围</dt><dd>{plan.simulation?'本轮仿真辅助决策':plan.mode==='strict'?'信息截止前资料研究':'事后量价研究'}</dd></div></dl></section>
  <div className="unified-plan-grid"><div className="unified-plan-main"><EnergyPlanFocus plan={plan} point={point} choose={choose} openEvidence={()=>setDetail('evidence')} openChanges={()=>setDetail('changes')}/><EnergyPlanOutline plan={plan}/><section className="plan-office-section plan-office-boundaries" aria-label="风险与资料缺项"><header><h3>风险与缺项</h3><button type="button" className="energy-text-button" onClick={()=>setDetail('risk')}>查看详情</button></header><dl><div><dt>数值风险</dt><dd>{warnings?riskNames.length?riskNames.join('；')+'。共'+warnings.length+'个时段触发记录。':'本版未记录数值风险触发。':'尚未取得本版风险结果，不能视为无风险。'}</dd></div><div><dt>经营分项</dt><dd>{plan.money.missing.length?'待补：'+plan.money.missing.join('、')+'。':'以本版已核验资料为准。'}</dd></div></dl></section></div><EnergyPlanImprovements key={plan.id} plan={plan} selectedStart={point.start} choose={choose} openEvidence={()=>setDetail('evidence')}/></div>
  <footer className="plan-office-footer"><span>当前操作：{account.data?.user?.display_name||'姓名未提供'}</span><span>创建 {fullTime(plan.versions[0]?.created_at||plan.created_at)}</span><span>本版保存 {fullTime(plan.created_at)}</span></footer>
  {auditOpen&&<EnergyDialog wide title="本版方案审核" description={plan.day+' · 第'+plan.version+'版；逐条校验后再确认整版采用'} close={()=>{if(!locked)setAuditOpen(false);}} footer={<section className="plan-office-adoption business-plan-final-review" aria-label="整版人工审核"><div><strong>{plan.archive?'本版已确认采用并归档':!editable?'本版只读':!ready?'本版暂无完整审核输出':report?.all_passed?'全部条目已通过，待整版审核':`逐条审核 ${report?.passed||0}/${report?.total||0} 项通过`}</strong><small id="plan-approval-reason">{plan.archive?fullTime(plan.archive.created_at):approvalReason||'确认仅记录方案采用，不自动提交市场。'}</small></div>{!plan.archive&&<>{editable&&ready&&<label><span className="plan-workbench-sr-only">整版审核意见</span><input aria-label="整版审核意见" value={note} maxLength={1200} disabled={locked} placeholder="整版审核意见" onChange={e=>setNote(e.target.value)}/></label>}<button type="button" className="primary-button" disabled={!canArchive} aria-describedby="plan-approval-reason" onClick={()=>void command('archive')}>{busy==='archive'?'正在归档…':'确认采用并归档'}</button></>}</section>}><EnergyPlanChecks page={reviewPage} onPageChange={setReviewPage} key={plan.id} plan={plan} data={report} error={checks.error} disabled={!editable||!ready||locked} scope={scope} actorName={account.data?.user?.display_name||'姓名未提供'} onBusy={setChecking} saved={refresh} historyPage={historyPage} setHistoryPage={setHistoryPage}/></EnergyDialog>}
  {references&&<EnergyPlanReferences plan={plan} point={point} choose={choose} close={()=>setReferences(false)}/>}
  {detail&&<EnergyPlanDetails key={plan.id+detail} plan={plan} view={detail} point={point} choose={choose} close={()=>setDetail(null)} pickVersion={setPlanId} openPrediction={openPrediction}/>}
 </section>;
}
