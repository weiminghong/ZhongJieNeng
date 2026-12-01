import BoundedSelect from "./BoundedSelect";
import { useEffect,useState } from "react";
import { request, stamp, useResource } from "./api";
import { requestKey } from "./requestKey";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import { defaultPlanParameters,parametersReady,parameterPayload } from "./BusinessPlanForm";
import type { BusinessCatalog, PlanParametersDraft } from "./businessTypes";
import type { RuleSummary } from "./ruleTypes";
import type { Selection } from "./workspaceState";
import IntegrationStatus from "./IntegrationStatus";
import ResearchParameterFields from "./ResearchParameterFields";
import type {RuleDetail} from "./ruleTypes";

function ReportText({ text }: { text: string }) {
  return <p className="knowledge-original">{text.split(/(https?:\/\/[^\s]+)/g).map((part, index) => {
    if (/^https?:\/\//.test(part)) {
      try { const url = new URL(part); return <a key={index} href={part} target="_blank" rel="noreferrer">{url.hostname} · 打开原文</a>; } catch { /* Preserve ordinary text if this is not a complete URL. */ }
    }
    return <span key={index}>{businessText(part)}</span>;
  })}</p>;
}

type Task = { id: string; name: string; status: string; status_name: string; created_at: string; request: { task_type: string; source_key?: string; date?: string; model_id?: string; record_id?: string; task_id?: string }; steps: { name: string; status: string; status_name: string; summary: string; object_id?: string }[]; outputs: { prediction_id?: string; plan_id?: string; settlement_id?: string; report_id?: string; report_text?: string; model_id?: string; name?: string }; error?: string; notice?: string };
export default function AgentTaskWorkspace({ selection: s, openOutput }: { selection: Selection; openOutput: (task: Task, kind: "forecast" | "plan" | "settlement") => void }) {
  const [revision, setRevision] = useState(0); const [chosen, setChosen] = useState("");
  const [type, setType] = useState("knowledge_query"); const [question, setQuestion] = useState("");
  const [actor, setActor] = useState(() => localStorage.getItem("cecep-research-actor") || ""); const [reason, setReason] = useState("");
  const [record, setRecord] = useState(""); const [model, setModel] = useState(""); const [rule, setRule] = useState("");
  const [energyConfirmed,setEnergyConfirmed]=useState(false);
  const [researchConfirmed,setResearchConfirmed]=useState(false),[assumptionBasis,setAssumptionBasis]=useState('');
  const inputRule=useResource<RuleDetail>(rule?'/api/v1/rules/'+encodeURIComponent(rule):null);
  useEffect(()=>{if(inputRule.data?.id===rule)setParameters(p=>({...p,fee_yuan_mwh:inputRule.data!.parameters.fee_yuan_mwh}));},[inputRule.data?.id,rule]);
  const [parameters, setParameters] = useState<PlanParametersDraft>(defaultPlanParameters);
  useEffect(()=>{setResearchConfirmed(false);},[JSON.stringify(parameters)]);
  const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  const scope = new URLSearchParams({ source_key: s.source, trading_date: s.date,usage:"research" });
  const tasks = useResource<{ records: Task[]; capabilities?: { worker?: string; precision_training?: string; rsi?: string }; notice?: string }>(s.date ? "/api/v1/agent/tasks?" + scope : null, revision, 3000);
  const active = tasks.data?.records.find((t) => t.id === chosen) || tasks.data?.records[0];
  const detail = useResource<Task>(active ? `/api/v1/agent/tasks/${encodeURIComponent(active.id)}?` + scope : null, revision, 3000);
  const task = detail.data || active;
  const inputs = useResource<BusinessCatalog>(s.date ? "/api/v1/business/catalog?" + scope : null, revision);
  const modelScope = new URLSearchParams({ source_key: s.source, trading_date: s.date, task_id: "pv_day_ahead_reference" });
  const models = useResource<{ models: { id: string; name: string; trained: boolean; can_predict: boolean }[] }>(s.date && type === "research_workflow" && s.source === "market:shandong" ? "/api/v1/workspace/context?" + modelScope : null, revision);
  const rules = useResource<{ rules: RuleSummary[] }>(s.date ? "/api/v1/rules/catalog?" + new URLSearchParams({ region: "山东", market: "现货", business_date: s.date }) : null, revision);
  const approvedRules = rules.data?.rules.filter((r) => r.can_use === true && r.usage === "research_only") || [];
  async function act(action: "create" | "retry" | "cancel") {
    setBusy(true); setError(""); setMessage("");
    try {
      const result = await request<Task>("/api/v1/agent/task-commands", { action, source_key: s.source, date: s.date, task_id: "pv_day_ahead_reference", task_type: type, energy_assumption_confirmed:energyConfirmed, model_id: model || undefined, record_id: record || undefined, rule_bundle_id: rule || undefined, question: question.trim(), usage:"research",research_confirmed:researchConfirmed,assumption_basis:assumptionBasis.trim(),parameters:type==="research_workflow"&&action==="create"?parameterPayload(parameters):undefined, actor: actor.trim(), reason: reason.trim(), key: requestKey(), task_ref: action === "create" ? undefined : task?.id });
      if (result.id) setChosen(result.id); setRevision((v) => v + 1); setMessage(action === "create" ? "任务已提交，实际步骤与结果在下方持续更新。" : "任务操作已提交，请以实际状态为准。");
    } catch (e) { setError(businessText((e as Error).message)); } finally { setBusy(false); }
  }
  const canAct = !busy && !!actor.trim() && !!reason.trim() && !!s.date;
  return <div className="knowledge-workspace">
    <IntegrationStatus />
    <Panel title="第一步 · 选择业务任务" subtitle="任务助手按保存步骤执行，复用现有模型、知识、规则与业务接口，不代替正式申报或人工审批。">
      {tasks.data?.capabilities && <p className="research-help">任务执行服务：{["ready", "running", "active"].includes(tasks.data.capabilities.worker || "") ? "已就绪" : "等待就绪或核验"}。精度训练与模型反馈迭代：预留，未接入。</p>}
      {s.source !== "market:shandong" && <p className="research-empty">任务助手目前只运行山东区域历史研究。其他来源请在知识与政策页按适用地区、市场查询依据。</p>}
      <div className="business-form-grid"><label>任务流程<select value={type} onChange={(e) => setType(e.target.value)}><option value="knowledge_query">查询政策与证据</option><option value="research_workflow">预测、方案与实绩研究流程</option></select></label><label>操作人<input value={actor} onChange={(e) => setActor(e.target.value)} /></label><label className="business-form-wide">业务问题<textarea rows={3} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="说明希望核对的业务问题、目标和已知条件" /></label><label className="business-form-wide">执行依据<textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></label></div>
      {type === "research_workflow" && <>
        <Status loading={inputs.loading || models.loading || rules.loading} error={inputs.error || models.error || rules.error} />
        <div className="business-form-grid"><label>复用保存的光伏日前预测<BoundedSelect value={record} onChange={(e) => { setRecord(e.target.value); const r = inputs.data?.predictions.find((p) => p.record_id === e.target.value); setModel(r?.model_id || ""); }}><option value="">运行所选模型生成新预测</option>{inputs.data?.predictions.filter((p) => p.task === "pv_day_ahead_reference").map((p) => <option key={p.id} value={p.record_id}>{businessText(p.name)}</option>)}</BoundedSelect></label><label>执行模型<BoundedSelect disabled={!!record} value={model} onChange={(e) => setModel(e.target.value)}><option value="">选择可运行的真实训练模型</option>{models.data?.models.filter((m) => m.trained && m.can_predict).map((m) => <option key={m.id} value={m.id}>{businessText(m.name)}</option>)}</BoundedSelect></label><label>已审核研究规则<BoundedSelect value={rule} onChange={(e) => setRule(e.target.value)}><option value="">选择适用的研究规则</option>{approvedRules.map((r) => <option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label><ResearchParameterFields value={parameters} change={setParameters} feeLocked={!!rule}/></div>
        <label className="unified-confirm"><input type="checkbox" checked={researchConfirmed} onChange={e=>setResearchConfirmed(e.target.checked)}/>明确选择独立历史研究，参数和规则不作为官方费率或真实场站事实</label><label>研究假设来源与用途<textarea rows={2} value={assumptionBasis} onChange={e=>setAssumptionBasis(e.target.value)}/></label><label className="unified-confirm"><input type="checkbox" checked={energyConfirmed} onChange={e=>setEnergyConfirmed(e.target.checked)}/>确认本任务仅按研究平均功率假设估算电量，不代表场站计量、正式申报或生产收益。</label>
        <p className="research-help">费用与参考扣减使用所选研究规则快照，不能冒充官方政策。缺少匹配规则或实际观测时如实等待。当前不连接精度训练和模型反馈迭代。</p>
      </>}
      <button className="primary-button" disabled={!canAct || s.source !== "market:shandong" || !question.trim() || (type === "research_workflow" && (!model || !rule || !energyConfirmed||!researchConfirmed||assumptionBasis.trim().length<10||!parametersReady(parameters)))} onClick={() => void act("create")}>{busy ? "正在提交…" : "提交业务任务"}</button>
    </Panel>
    {error && <p className="state error" role="alert">{error}</p>}{message && <p className="inline-success" role="status">{message}</p>}
    <Panel title="第二步 · 查看实际执行步骤"><Status loading={tasks.loading || detail.loading} error={tasks.error || detail.error} /><div className="research-filters"><label>任务记录<BoundedSelect value={task?.id || ""} onChange={(e) => setChosen(e.target.value)}><option value="">选择任务</option>{tasks.data?.records.map((t) => <option key={t.id} value={t.id}>{businessText(t.name)} · {t.status_name} · {stamp(t.created_at)}</option>)}</BoundedSelect></label></div>
      {!tasks.loading && !tasks.error && !task && <p className="research-empty">当前来源和日期尚无保存任务。提交后会显示各步骤实际执行状态。</p>}
      {task && <><p>{businessText(task.name)} · {businessText(task.status_name)} · {stamp(task.created_at)}</p><p className="research-help">{businessText(task.notice || "")}</p>{task.error && <p className="knowledge-warning">{businessText(task.error)}</p>}<div className="agent-task-steps">{task.steps.map((step, i) => <article key={i}><span>{i + 1}</span><div><h3>{businessText(step.name)} · {businessText(step.status_name)}</h3><p>{businessText(step.summary)}</p></div></article>)}</div><div className="research-filters"><button disabled={!canAct || !["failed", "cancelled", "waiting_data", "waiting_evidence", "waiting_rule"].includes(task.status)} onClick={() => void act("retry")}>按原任务重新执行</button><button disabled={!canAct || !["queued", "running"].includes(task.status)} onClick={() => void act("cancel")}>请求停止任务</button></div></>}
    </Panel>
    {task && <Panel title="第三步 · 核对结果与接续业务"><div className="research-filters">{task.outputs.prediction_id && <button onClick={() => openOutput(task, "forecast")}>查看任务保存的预测</button>}{task.outputs.plan_id && <button onClick={() => openOutput(task, "plan")}>查看任务形成的方案</button>}{task.outputs.settlement_id && <button onClick={() => openOutput(task, "settlement")}>查看任务保存的结算</button>}</div>{task.outputs.report_text ? <ReportText text={task.outputs.report_text} /> : <p className="research-empty">尚无保存的结果报告。等待项与失败原因请看实际执行步骤。</p>}<p className="research-help">精度训练与模型反馈迭代尚未接入此任务流程；已有任务不会自动发起重训或替换模型。</p></Panel>}
  </div>;
}
