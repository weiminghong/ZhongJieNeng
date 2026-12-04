import {useEffect,useRef,useState} from 'react';
import {fmt,operationKey,request,useResource} from './api';
import BusinessSelect from './BusinessSelect';
import EnergyPlanBoard from './EnergyPlanBoard';
import EnergyPlanAgent from './EnergyPlanAgent';
import EnergyPlanDetails from './EnergyPlanDetails';
import {analysisReady,currentWindow,editChanges,fullTime,sameScope,slot,timeBlocked,type WorkbenchPlan,type PlanDetail,type PlanEdit,type PlanTask,type PlanWorkbenchProps} from './energyPlanWorkbenchState';
import './styles/energy-plan-workbench.css';

export default function EnergyPlanWorkbench(props:PlanWorkbenchProps){
 const {ctx,planId,setPlanId,selected,choose,revision,changed,openPrediction}=props;
 const identity=[planId,ctx.source_id,ctx.day,ctx.cutoff,ctx.mode,ctx.bundle_id||''].join('|');
 return <PlanPanel key={identity} {...{ctx,planId,setPlanId,selected,choose,revision,changed,openPrediction}}/>;
}

function PlanPanel({ctx,planId,setPlanId,selected,choose,revision,changed,openPrediction}:PlanWorkbenchProps){
 const [localRevision,setLocalRevision]=useState(0);
 const resource=useResource<WorkbenchPlan>(planId?'/api/v1/energy/plans/'+encodeURIComponent(planId):null,revision+':'+localRevision,ctx.simulation?2000:0);
 const account=useResource<{user:{display_name:string}|null}>('/api/v1/auth/session');
 const [edit,setEdit]=useState<PlanEdit>({pv:'',price:'',reason:''}),[note,setNote]=useState(''),[checked,setChecked]=useState(false);
 const [busy,setBusy]=useState(''),[error,setError]=useState(''),[message,setMessage]=useState(''),[detail,setDetail]=useState<PlanDetail>(null),[fork,setFork]=useState(false);
 const [job,setJob]=useState(()=>sessionStorage.getItem('cecep-reassessment:'+planId)||'');
 const attempt=useRef<{body:string;key:string}|null>(null),alive=useRef(true),working=useRef(false),delivered=useRef('');
 const task=useResource<PlanTask>(job?'/api/v1/energy/tasks/'+encodeURIComponent(job):null,0,1400);
 const plan=resource.data,point=plan?.points.find(p=>p.start===selected)||plan?.points[0];
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useEffect(()=>{if(point){setEdit({pv:point.pv===null?'':String(point.pv),price:point.price===null?'':String(point.price),reason:''});setChecked(false);}},[plan?.id,point?.start,point?.pv,point?.price]);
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
 if(!plan)return <section className="plan-workbench-loading" aria-busy="true"><h2>正在读取固定方案…</h2><p>核对保存预测、人工参考与版本记录。</p></section>;
 if(!point)return <section className="energy-empty-page"><h2>本版没有可显示时段</h2><p>请核对绑定预测及覆盖范围。</p></section>;
 const matches=sameScope(plan,ctx),historical=!currentWindow(plan);
 const latest=plan.version>=Math.max(plan.version,...plan.versions.map(v=>v.version));
 const past=timeBlocked(plan,point),editingAllowed=matches&&!historical&&latest&&!past&&(!plan.archive||fork);
 const changes=editChanges(point,edit),activeTask=!!job&&(!task.data||['pending','running'].includes(task.data.state));
 const locked=!!busy||activeTask,ready=analysisReady(plan);
 const reset=()=>{setEdit({pv:point.pv===null?'':String(point.pv),price:point.price===null?'':String(point.price),reason:''});setError('');};
 const payloadScope={source_id:plan.source_id,day:plan.day,cutoff:plan.cutoff_at,mode:plan.mode,...(plan.simulation?{expected_simulation_revision:plan.simulation.current_revision}:{})};
 const status=historical?'历史记录':plan.archive?'已确认归档':plan.analysis.manual_revision?'修改后待研判':ready?'待人工审核':'建议未完成';
 const future=plan.points.filter(p=>!timeBlocked(plan,p));
 const canArchive=matches&&!historical&&latest&&!plan.archive&&ready&&!!future.length&&!changes.dirty&&!locked&&checked&&note.trim().length>=3;
 function changeEdit(value:Partial<PlanEdit>){setEdit(e=>({...e,...value}));setChecked(false);}
 async function command(kind:'revise'|'archive'|'reassess'){
  if(working.current||!plan||!point)return;
  if(kind==='revise'&&(!editingAllowed||!changes.valid||!changes.dirty||edit.reason.trim().length<3))return;
  if(kind==='archive'&&!canArchive)return;
  if(kind==='reassess'&&(historical||plan.archive||!matches||!latest||changes.dirty||activeTask))return;
  const payload={...payloadScope,...(kind==='revise'?{reason:edit.reason.trim(),changes:[{start:point.start,...(changes.pv?{pv:Number(edit.pv)}:{}),...(changes.price?{price:Number(edit.price)}:{})}]}:kind==='archive'?{reason:note.trim(),confirmed:true}:{selected_start:point.start,reason:'按本版固定采用值重新核对量价关系、风险、备选与引用依据。'})};
  const signature=JSON.stringify([kind,plan.id,payload]);if(attempt.current?.body!==signature)attempt.current={body:signature,key:operationKey()};
  working.current=true;setBusy(kind);setError('');setMessage('');
  try{
   const result=await request<{job_id?:string;plan_id?:string;message?:string}>('/api/v1/energy/plans/'+encodeURIComponent(plan.id)+'/'+kind,{key:attempt.current.key,payload});
   if(kind==='reassess'&&result.job_id)sessionStorage.setItem('cecep-reassessment:'+plan.id,result.job_id);
   if(!alive.current)return;
   attempt.current=null;
   if(kind==='reassess'){if(!result.job_id)throw new Error('未取得研判任务回执，请稍后核对原版本。');setJob(result.job_id);return;}
   if(result.plan_id&&result.plan_id!==plan.id){setPlanId(result.plan_id);changed();}
   else{setLocalRevision(n=>n+1);changed();setMessage(result.message||'当前版本已保存。');setChecked(false);}
  }catch(e){if(alive.current)setError((e as Error).message);}finally{working.current=false;if(alive.current)setBusy('');}
 }
 const choices=ctx.plans.some(p=>p.id===plan.id)?ctx.plans:[plan,...ctx.plans];
 return <section className="plan-workbench" aria-label="量价方案工作区">
  <header className="plan-workbench-header"><div><h2>{plan.purpose==='day_ahead'?'日前量价':'日内调整'} <small>第{plan.version}版 · {status}</small></h2></div><div className="plan-workbench-header-actions">{choices.length>1&&<BusinessSelect aria-label="选择保存方案" value={plan.id} disabled={locked} onChange={e=>setPlanId(e.target.value)}>{choices.map(p=><option value={p.id} key={p.id}>第{p.version}版 · {p.purpose==='day_ahead'?'日前':'日内'} · {fullTime(p.created_at).slice(5,16)} UTC · {'archived_at' in p?p.archived_at?'已归档':'待核对':p.archive?'已归档':'待核对'}</option>)}</BusinessSelect>}<button type="button" className="energy-text-button" onClick={()=>setDetail('records')}>版本与操作记录</button></div></header>
  {!matches&&<p className="energy-error" role="alert">当前日期或截止与固定方案不同，已暂停操作。<button type="button" onClick={()=>setPlanId(plan.id)}>恢复本版范围</button></p>}
  {(error||resource.error||task.error)&&<p className="energy-error" role="alert">{error||resource.error||task.error}</p>}{message&&<p className="energy-success" role="status">{message}</p>}
  <div className="plan-workbench-grid"><EnergyPlanBoard plan={plan} point={point} choose={choose} open={setDetail}/><aside className="plan-workbench-side">
   <section className="plan-workbench-parameters" aria-label="固定方案参数"><h3>方案参数 <span>沿用本版固定范围</span></h3><dl><div><dt>业务用途</dt><dd>{plan.purpose==='day_ahead'?'日前量价':'日内调整'}</dd></div><div><dt>目标日期</dt><dd>{plan.day}</dd></div><div className="plan-workbench-param-wide"><dt>覆盖 · UTC</dt><dd>{slot({start:plan.coverage_start,end:plan.coverage_end})}</dd></div><div className="plan-workbench-param-wide"><dt>信息截止</dt><dd>{fullTime(plan.cutoff_at)}</dd></div></dl></section>
   <EnergyPlanAgent plan={plan} task={task.data} submitting={busy==='reassess'} disabled={historical||!!plan.archive||!matches||!latest||locked||changes.dirty} readOnly={historical||!!plan.archive||!matches||!latest} hasUnsaved={changes.dirty} reanalyse={()=>void command('reassess')} open={setDetail}/>
   <section className="plan-workbench-editor" aria-label="所选小时人工调整"><header><h3>{slot(point)} · {editingAllowed?'采用调整':'参考只读'}</h3></header>
    <div className="plan-workbench-edit-fields"><label><span>功率 · MW <small>模型 {fmt(point.model_pv)}</small></span><input type={editingAllowed?'number':'text'} aria-label="人工功率参考" min="0" step="any" value={editingAllowed?edit.pv:fmt(point.pv)} disabled={!editingAllowed||locked||point.model_pv===null} onChange={e=>changeEdit({pv:e.target.value})}/></label><label><span>价格 · 美元/MWh <small>模型 {fmt(point.model_price)}</small></span><input type={editingAllowed?'number':'text'} aria-label="人工价格参考" step="any" value={editingAllowed?edit.price:fmt(point.price)} disabled={!editingAllowed||locked||point.model_price===null} onChange={e=>changeEdit({price:e.target.value})}/></label></div>
    <label>修改理由<input aria-label="修改理由" value={edit.reason} maxLength={1200} disabled={!editingAllowed||locked} placeholder="填写本次修改依据" onChange={e=>changeEdit({reason:e.target.value})}/></label>
    <p className="plan-workbench-edit-delta">较当前参考：功率 {changes.pv?fmt(Number(edit.pv)-point.pv!):'0.00'} MW · 价格 {changes.price?fmt(Number(edit.price)-point.price!):'0.00'} 美元/MWh</p>
    <div className="plan-workbench-edit-actions"><button type="button" className={editingAllowed&&changes.dirty&&changes.valid&&edit.reason.trim().length>=3?'primary-button':undefined} disabled={!editingAllowed||locked||!changes.valid||!changes.dirty||edit.reason.trim().length<3} onClick={()=>void command('revise')}>{busy==='revise'?'正在重算风险…':'保存修改'}</button><button type="button" disabled={locked||!changes.dirty&&!edit.reason} onClick={reset}>撤销</button></div>
    {plan.archive&&plan.simulation&&!historical&&!past&&latest&&<p className="plan-workbench-readonly">{fork?'仅另存未来候选，原采用保留':'本版已归档'}{!fork&&<button type="button" className="energy-text-button" onClick={()=>setFork(true)}>另存未来调整</button>}</p>}
   </section>
  </aside></div>
  <section className="plan-workbench-approval" aria-label="人工审核与归档"><strong>{plan.archive?'本版已确认归档':plan.analysis.manual_revision?'建议待更新':ready?'建议已生成 · 待人工审核':'建议未完成'}</strong><label><span className="plan-workbench-sr-only">审核意见</span><input aria-label="审核意见" value={note} maxLength={1200} placeholder="审核意见" disabled={!!plan.archive||historical||locked} onChange={e=>{setNote(e.target.value);setChecked(false);}}/></label><label className="plan-workbench-check"><input type="checkbox" aria-label="已核对采用范围与风险" checked={checked} disabled={!!plan.archive||historical||!ready||locked||changes.dirty} onChange={e=>setChecked(e.target.checked)}/>已核对采用范围与风险</label><button type="button" className="primary-button" disabled={!canArchive} onClick={()=>void command('archive')}>{busy==='archive'?'正在归档…':'确认采用并归档'}</button></section>
  <footer className="plan-workbench-footer"><span>当前操作：{account.data?.user?.display_name||'姓名未提供'}</span><span>创建 {fullTime(plan.versions[0]?.created_at||plan.created_at)}</span><span>修改 {fullTime(plan.created_at)}</span><span>审核 {plan.archive?fullTime(plan.archive.created_at):'待审核'}</span><small>确认后仅记录本轮采用，不自动提交市场。</small></footer>
  {detail&&<EnergyPlanDetails key={plan.id+detail} plan={plan} view={detail} point={point} choose={choose} close={()=>setDetail(null)} pickVersion={setPlanId} openPrediction={openPrediction}/>}
 </section>;
}
