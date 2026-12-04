import {businessText} from './presentation';
import {fullTime,slot,type WorkbenchPlan,type PlanTask,type PlanDetail} from './energyPlanWorkbenchState';

export default function EnergyPlanAgent({plan,task,submitting,disabled,readOnly,hasUnsaved,reanalyse,open}:{plan:WorkbenchPlan;task:PlanTask|null;submitting:boolean;disabled:boolean;readOnly:boolean;hasUnsaved:boolean;reanalyse:()=>void;open:(view:PlanDetail)=>void}){
 const stale=!!plan.analysis.manual_revision,running=!!task&&['pending','running'].includes(task.state);
 const ready=!stale&&plan.analysis.mode==='llm_assisted'&&plan.analysis.status==='succeeded';
 const primary=ready?plan.analysis.recommendations[0]:undefined,alternative=ready?plan.analysis.recommendations[1]:undefined;
 const facts=primary?.evidence.map(id=>plan.evidence.find(f=>f.id===id)).filter((f):f is NonNullable<typeof f>=>!!f)||[];
 const starts=[...new Set(facts.map(f=>f.start).filter((s):s is string=>!!s))];
 const windows=starts.map(start=>plan.points.find(p=>p.start===start)).filter((p):p is NonNullable<typeof p>=>!!p);
 const label=running?task.state==='pending'?'等待执行':'正在研判':stale?'建议待更新':ready?'本版已生成':plan.analysis.mode==='deterministic_tools_only'?'未启用大模型':'研判未完成';
 const showAction=!readOnly&&(!ready||submitting||running||hasUnsaved);
 return <section className="plan-workbench-agent" aria-label="智能体方案建议">
  {showAction&&<div className="plan-workbench-agent-actions"><button type="button" className={!ready&&!hasUnsaved?'primary-button':undefined} disabled={disabled||submitting||running} onClick={reanalyse}>{hasUnsaved?'先保存数值修改':submitting?'正在提交…':running?'正在研判…':stale?'按新值更新建议':'生成本版建议'}</button></div>}
  {(task||submitting)&&<div className="plan-workbench-progress" aria-label="实际任务进度" aria-busy={submitting||running}><span data-done={!!task}>{task?'已提交':'正在提交'}</span><span data-active={running}>{running?'执行中':'研判'}</span><span data-done={ready&&!running}>{ready&&!running?'已保存':'保存结果'}</span></div>}
  <header><h3>智能体方案建议</h3><span>{label}</span>{ready&&!readOnly&&!showAction&&<button type="button" className="plan-workbench-update" disabled={disabled} onClick={reanalyse} aria-label="更新本版建议">更新</button>}</header>
  {running||submitting?<p role="status">{task?.message||'正在提交当前固定版本。'}</p>:ready&&primary?<dl className="plan-workbench-advice"><div><dt>动作</dt><dd>{businessText(primary.title)}</dd></div><div><dt>时段</dt><dd>{windows.length?windows.slice(0,2).map(p=>slot(p)).join('、')+(windows.length>2?' 等'+windows.length+'个时段':''):'本版覆盖范围；未单列小时'}</dd></div><div><dt>条件</dt><dd>{businessText(primary.text.split(/[。；;]/)[0])}</dd></div><div><dt>备选</dt><dd>{alternative?businessText(alternative.title):'本版未返回备选'}</dd></div></dl>:<p role="status" className="plan-workbench-analysis-gap">{stale?'采用值已修改；请按当前版本重新研判。':businessText(plan.analysis.summary||'本版尚无完成的专业建议。')}</p>}
  <button type="button" className="plan-workbench-secondary-link" onClick={()=>open('support')}>依据与记录</button>
  {task?.state==='failed'&&<p role="alert" className="energy-error">{task.message}</p>}
  <span className="plan-workbench-sr-only">原信息截止 {fullTime(plan.cutoff_at)}。进度来自后台任务回执。</span>
 </section>;
}
