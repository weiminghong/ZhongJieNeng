import PricePreparation from './PricePreparation';
import StudyReport from './StudyReport';
import SavedPlanComparison from './SavedPlanComparison';
import BusinessTable from "./BusinessTable";
import BoundedSelect from "./BoundedSelect";
import { requestKey } from "./requestKey";
import { useEffect, useRef, useState } from "react";
import { fmt, request, stamp, useResource } from "./api";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import BusinessPlanForm, { defaultPlanParameters,parametersReady,parameterPayload } from "./BusinessPlanForm";
import ResearchQualification from './ResearchQualification';
import BusinessSettlementView from "./BusinessSettlementView";
import BusinessReview from "./BusinessReview";
import BusinessSeriesChart from "./BusinessSeriesChart";
import BusinessRuleEvidence from "./BusinessRuleEvidence";
import type { RuleDetail, RuleSummary } from "./ruleTypes";
import type { Theme } from "./types";
import type { BusinessCatalog, BusinessPlan, BusinessPrediction, BusinessSettlement, PlanParametersDraft } from "./businessTypes";
import type { Selection } from "./workspaceState";

type Stage = "plan" | "settlement" | "review";
export default function BusinessWorkflow({ selection: s, stage, revision, theme, bindPrediction, navigate, analyze }: {
  selection: Selection; stage: Stage; revision: string; theme: Theme;
  bindPrediction: (prediction: Pick<BusinessPrediction, "record_id" | "model_id" | "date" | "task">) => void;
  navigate: (stage: string) => void;
  analyze: (id: string, title: string, plan: BusinessPlan) => void;
}) {
  const storageKey = `cecep-business-plan:${s.source}:${s.date}`;
  const [chosen, setChosen] = useState(() => { try { return sessionStorage.getItem(storageKey) || ""; } catch { return ""; } });
  const [view,setView]=useState<"edit"|"result"|"compare"|"evidence"|"report">(()=>chosen?"result":"edit");
  useEffect(()=>{setView(chosen?"result":"edit");},[stage]);
  const [record, setRecord] = useState(s.task === "pv_day_ahead_reference" ? s.record : "");
  const [parameters, setParameters] = useState<PlanParametersDraft>(defaultPlanParameters);
  const [researchConfirmed,setResearchConfirmed]=useState(false),[assumptionBasis,setAssumptionBasis]=useState('');
  const [energyConfirmed,setEnergyConfirmed]=useState(false);
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [loadedParent, setLoadedParent] = useState("");
  const [ruleBundle, setRuleBundle] = useState("");
  const [actor, setActor] = useState(() => localStorage.getItem("cecep-research-actor") || "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [localRevision, setLocalRevision] = useState(0);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const base = new URLSearchParams({ source_key: s.source, trading_date: s.date,usage:'research' });
  const rules = useResource<{ rules: RuleSummary[] }>("/api/v1/rules/catalog?" + new URLSearchParams({ region: "山东", market: "现货", business_date: s.date }), revision);
  const inputRule = useResource<RuleDetail>(ruleBundle ? `/api/v1/rules/${encodeURIComponent(ruleBundle)}` : null, revision);
  useEffect(() => { if (inputRule.data?.id === ruleBundle) setParameters((p) => ({ ...p, fee_yuan_mwh: inputRule.data!.parameters.fee_yuan_mwh })); }, [inputRule.data?.id, ruleBundle]);
  const catalogParams = new URLSearchParams(base);
  if (record) catalogParams.set("record_id", record);
  const catalog = useResource<BusinessCatalog>("/api/v1/business/catalog?" + catalogParams, `${revision}:${localRevision}`, 10000);
  const selected = catalog.data?.plans.find((p) => p.id === chosen);
  const detail = useResource<{ plan: BusinessPlan; settlements: BusinessSettlement[]; notice: string }>(selected ? `/api/v1/business/plans/${encodeURIComponent(selected.id)}?` + base : null, `${revision}:${localRevision}`, 10000);
  const plan = detail.data?.plan;
  useEffect(()=>{setResearchConfirmed(false);},[plan?.id]);
  useEffect(()=>{setResearchConfirmed(false);if(!ruleBundle)setParameters(p=>({...p,fee_yuan_mwh:''}));},[ruleBundle]);
  useEffect(()=>{setResearchConfirmed(false);},[JSON.stringify(parameters)]);
  const snapshotParams = new URLSearchParams(base);
  if (plan) snapshotParams.set("record_id", plan.record_id);
  const snapshotCatalog = useResource<BusinessCatalog>(plan ? "/api/v1/business/catalog?" + snapshotParams : null, `${revision}:${localRevision}`, 10000);
  const settlements = detail.data?.settlements || [];
  const inputReady = !!catalog.data && !catalog.loading && !catalog.error && !catalog.refreshing && (!ruleBundle || (!!inputRule.data && !inputRule.loading && !inputRule.error));
  const snapshotReady = !!snapshotCatalog.data && !snapshotCatalog.loading && !snapshotCatalog.error && !snapshotCatalog.refreshing;
  const canWrite = !!actor.trim() && !!reason.trim() && !busy&&researchConfirmed&&assumptionBasis.trim().length>=10;
  useEffect(() => { if (chosen) sessionStorage.setItem(storageKey, chosen); }, [chosen, storageKey]);
  function choosePlan(id: string) {
    try { if(id)sessionStorage.setItem(storageKey,id);else sessionStorage.removeItem(storageKey); } catch {}
    setChosen(id);setView(id?"result":"edit"); setMessage(""); setError("");
    const found = catalog.data?.plans.find((p) => p.id === id);
    if (found) bindPrediction(found);
  }
  async function command(action: "create_plan" | "derive_plan" | "settle", observation?: string) {
    if (!canWrite || (action!=="settle"&&(!energyConfirmed||!parametersReady(parameters))) || !(action === "settle" ? snapshotReady : inputReady) || (action === "derive_plan" && loadedParent !== plan?.id)) return;
    setBusy(true); setError(""); setMessage("");
    const prediction = catalog.data?.predictions.find((p) => p.record_id === record);
    try {
      const result = await request<{ plan: BusinessPlan; settlement?: BusinessSettlement }>("/api/v1/business/commands", {
        action,usage:'research',research_confirmed:researchConfirmed,assumption_basis:assumptionBasis.trim(), source_key: s.source, trading_date: s.date, record_id: action === "settle" ? plan?.record_id : record,
        model_id: action === "settle" ? plan?.model_id : prediction?.model_id,
        plan_id: action === "create_plan" ? undefined : plan?.id, actor: actor.trim(), reason: reason.trim(), key: requestKey(),
        ...(action === "settle" ? {} : { energy_assumption_confirmed:energyConfirmed,parameters:parameterPayload(parameters), ...prices, rule_bundle_id: ruleBundle || null }), observation_id: observation, context_version: action === "settle" ? snapshotCatalog.data?.context_version : catalog.data?.context_version,
      });
      if (!mounted.current) return;
      try { sessionStorage.setItem(storageKey,result.plan.id); } catch {}
      setChosen(result.plan.id);setView("result"); bindPrediction(result.plan);
      localStorage.setItem("cecep-research-actor", actor.trim());
      setMessage(action === "settle" ? "已保存新的历史核算版本；旧结算保留。" : "方案已保存并绑定预测与参数；不会覆盖已有方案。");
      setLocalRevision((v) => v + 1);
    } catch (e) { setError(businessText((e as Error).message)); }
    finally { setBusy(false); }
  }
  const comparisonSettlements = [...new Map([...(catalog.data?.plans.flatMap((p) => p.latest_settlement ? [p.latest_settlement] : []) || []), ...settlements].map((x) => [x.id, x])).values()];
  return <div className="business-workflow">

    <Status loading={catalog.loading} error={catalog.error} />
    {error && <p className="state error" role="alert">操作未完成：{businessText(error)}。已填写的内容保留，请核对后重试。</p>}
    {message && <p className="inline-success" role="status">{message}</p>}
    <p className="business-object-notice">研究方案 · 查看保存结果或填写新版本；已保存金额不会随表单修改。</p>

    {plan&&(stage==="review"||view==="evidence")&&<ResearchQualification assessment={plan.usage_assessment}/>}
    <Panel className={stage!=="review"&&view!=="edit"?"plan-context-panel":""} title="研究范围与保存方案" subtitle="预测、方案和结算各自保存；选择方案后使用它绑定的预测继续操作。">
      <div className="research-filters"><label>当前方案<BoundedSelect aria-label="当前申报方案" value={selected?.id || ""} onChange={(e) => choosePlan(e.target.value)}><option value="">请选择保存方案</option>{catalog.data?.plans.map((p) => <option key={p.id} value={p.id}>{businessText(p.name)} · 第{p.version}版 · {p.usage_assessment?.legacy_affected?"历史假设待确认":"已声明研究假设"}</option>)}</BoundedSelect></label></div>
      {(stage==="review"||view==="edit")&&<div className="business-form-grid"><label>操作人<input value={actor} onChange={(e) => setActor(e.target.value)} placeholder="填写姓名" /></label><label className="business-form-wide">操作与复盘依据<textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="说明本次方案、结算或处理依据" /></label></div>}
      {stage==="review"||view==="edit"?<p className="research-help">保存操作须填写操作人与依据；当前为历史研究。</p>:null}
      {plan && view==="evidence" && <dl className="unified-source-facts"><div><dt>方案版本</dt><dd>{businessText(plan.name)} · 第{plan.version}版{plan.parent_name ? ` · 派生自${businessText(plan.parent_name)}` : ""}</dd></div><div><dt>绑定的功率预测</dt><dd>{businessText(catalog.data?.predictions.find((p) => p.record_id === plan.record_id)?.name || "方案保存的光伏日前预测")}</dd></div><div><dt>预测决策时点</dt><dd>{plan.cutoff_at ? stamp(plan.cutoff_at) : "保存对象中未列出"}</dd></div><div><dt>预测日期</dt><dd>{plan.date}</dd></div><div><dt>保存时间</dt><dd>{stamp(plan.created_at)}</dd></div><div><dt>保存依据</dt><dd>{businessText(plan.reason)}</dd></div>{Object.entries(plan.price_records || {}).map(([key, value]) => <div key={key}><dt>{key === "da" ? "日前价格依据" : key === "rt" ? "实时价格依据" : "价差依据"}</dt><dd>{businessText(value?.name || "未绑定")}</dd></div>)}</dl>}
    </Panel>
    {stage!=="review"&&<nav className="workspace-section-tabs" aria-label="方案操作分区">{(stage==='plan'?([['result','保存结果'],['edit','新建或调整'],['compare','方案对比'],['evidence','输入与依据'],['report','汇报']] as const):([['result','核算结果'],['edit','新增核算'],['evidence','输入与依据'],['report','汇报']] as const)).map(([id,name])=><button key={id} disabled={id!=="edit"&&!plan} aria-current={view===id?'page':undefined} onClick={()=>setView(id)}>{name}</button>)}</nav>}
    {(stage!=="review"&&view==="edit")&&<section className="research-assumption-form" aria-label="独立研究用途与假设"><h2>本页是独立研究，不是实际交易与官方结算</h2><label className="unified-confirm"><input type="checkbox" checked={researchConfirmed} onChange={e=>setResearchConfirmed(e.target.checked)}/>明确选择历史研究，并已查看本次填写或沿用的系数、费用及功率估算假设</label><label>本次研究假设的来源与用途<textarea rows={2} value={assumptionBasis} onChange={e=>setAssumptionBasis(e.target.value)} placeholder="逐项说明参数从哪里来、用于什么比较；至少十字。研究假设不能作为官方依据。"/></label><p>参数留空时不生成新金额。历史方案需明确选择，旧金额保留并标明未具备正式经营适用资格。</p></section>}
    {stage === "plan" && <>
      {view==="edit"&&<PricePreparation key={record} record={record} date={s.date} actor={actor} ready={records=>{setPrices(records);setLocalRevision(v=>v+1);setResearchConfirmed(false);}}/>}
      {view==="edit"&&<Panel title="形成新方案或派生调整版本" subtitle="只绑定已保存的光伏日前预测；调整参数后保存新版本，原方案和原预测均保留。">
        <Status loading={rules.loading || inputRule.loading} error={rules.error || inputRule.error} />
        <div className="research-filters"><label>方案绑定的研究规则<BoundedSelect value={ruleBundle} onChange={(e) => setRuleBundle(e.target.value)}><option value="">未绑定规则包，沿用原研究公式</option>{rules.data?.rules.filter((r) => r.can_use === true && r.usage === "research_only").map((r) => <option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label></div>
        <label className="unified-confirm"><input type="checkbox" checked={energyConfirmed} onChange={e=>setEnergyConfirmed(e.target.checked)}/>确认仅在本研究场景中把区域功率视为区间平均功率，按功率乘时长估算电量；不代表场站计量、实际申报或正式结算。</label>
        <BusinessPlanForm feeLocked={!!ruleBundle} predictions={catalog.data?.predictions || []} record={record} setRecord={(value) => { setRecord(value); setPrices({ da_record_id: "", rt_record_id: "", spread_record_id: "" }); }} parameters={parameters} setParameters={setParameters} priceRecords={prices} setPriceRecords={setPrices} />
        <div className="research-filters"><button className="primary-button" disabled={!canWrite || !energyConfirmed || !parametersReady(parameters) || !inputReady || !record} onClick={() => void command("create_plan")}>保存新的研究方案</button><button disabled={!canWrite || !energyConfirmed || !parametersReady(parameters) || !inputReady || !record || !plan || loadedParent !== plan.id} onClick={() => void command("derive_plan")}>由当前方案派生新版本</button>{plan && <button onClick={() => { setLoadedParent(plan.id); setRuleBundle(plan.rule_bundle_id || ""); setRecord(plan.record_id); setParameters({ ...defaultPlanParameters,...plan.parameters,negative_power_handling:plan.parameters.negative_power_handling||"" });setEnergyConfirmed(false);setResearchConfirmed(false); setPrices({ da_record_id: plan.price_records?.da?.record_id || "", rt_record_id: plan.price_records?.rt?.record_id || "", spread_record_id: plan.price_records?.spread?.record_id || "" }); }}>带入当前方案参数与价格依据</button>}<button onClick={() => navigate("forecast")}>前往补充保存预测</button></div>
        <p className="research-help">此分区是未保存草稿，切换页内分区会保留填写内容。派生前先带入当前方案参数与价格依据；保存成功后进入“保存结果”。</p>
      </Panel>}
      {plan && <>
        {view==="compare"&&<SavedPlanComparison key={plan.id} plan={plan} plans={catalog.data?.plans||[]}/>}
        {view==="evidence"&&<BusinessRuleEvidence rule={plan.rule_snapshot} evidence={plan.knowledge_evidence} />}
        <Status loading={detail.loading} error={detail.error} />
        {view==="result"&&<><p className="research-qualification">{plan.usage_assessment?.legacy_affected?"历史假设待确认，原金额仅供查阅。可在“新建或调整”逐项确认后保存新版本。":"已声明假设的历史研究结果，不代表正式经营业绩。"}</p><Panel title="所选方案的预计结果与风险">
          <div className="research-metrics"><div><span>研究估算电量 / MWh</span><strong>{fmt(plan.estimated.forecast_mwh, 3)}</strong></div><div><span>方案假设电量 / MWh</span><strong>{fmt(plan.estimated.bid_mwh, 3)}</strong></div><div><span>{plan.estimated.priced_hours===24?"研究预计净额 / 元":"已覆盖小时预计小计 / 元"}</span><strong>{fmt(plan.estimated.expected_value, 2)}</strong></div><div><span>具备预计价格的小时</span><strong>{plan.estimated.priced_hours}<small> / {plan.estimated.total_hours}</small></strong></div></div>
          <p className="research-help">{businessText(plan.estimated.notice)}</p><p className="research-help">{plan.parameters.negative_power_handling==="keep"?"本方案保留有符号预测作研究计算；不是可直接提交的申报量。":"本方案仅在估算时把负预测按零处理，原模型结果不变。"}源实际负值保留；功率乘时长属于研究假设，不代表场站计量或真实成交。</p><p className="research-help">{businessText(plan.risk.notice)}</p>
          {plan.risk.available && <dl className="unified-source-facts"><div><dt>训练残差样本</dt><dd>{plan.risk.sample_hours} 小时</dd></div><div><dt>每小时误差参考范围</dt><dd>{fmt(plan.risk.lower_error_mwh, 3)} 至 {fmt(plan.risk.upper_error_mwh, 3)} MWh</dd></div></dl>}
          <div className="research-filters"><button onClick={() => navigate("settlement")}>继续核对历史核算</button><button onClick={() => analyze(plan.id, plan.name, plan)}>请智能体分析这个方案</button></div>
          <BusinessSeriesChart hours={plan.hours || []} mode="quantity" theme={theme} />
        </Panel>
        <Panel title="逐小时方案与预计净额"><div className="table-wrap"><BusinessTable><thead><tr><th>小时</th><th>预测 / MWh</th><th>研究系数</th><th>方案估算 / MWh</th><th>日前预测价</th><th>实时预测价</th><th>预计净额 / 元</th><th>数据说明</th></tr></thead><tbody>{plan.hours?.map((h) => <tr key={h.hour}><td>{h.time}</td><td>{fmt(h.forecast_mwh, 3)}</td><td>{fmt(h.bid_ratio, 2)}</td><td>{fmt(h.bid_mwh, 3)}</td><td>{fmt(h.da_forecast, 2)}</td><td>{fmt(h.rt_forecast, 2)}</td><td>{fmt(h.expected_value, 2)}</td><td>{businessText(h.missing_reason || "已保存方案参数")}</td></tr>)}</tbody></BusinessTable></div></Panel></>}
      </>}
    </>}
    {stage !== "plan" && <Status loading={detail.loading} error={detail.error} />}
    {stage !== "plan" && !selected && !catalog.loading && <Panel title="先形成并选择申报方案"><p className="research-empty">当前选定预测尚无对应保存方案；可先形成方案，或明确选择本日其他方案核对。</p><button onClick={() => navigate("plan")}>前往形成研究方案</button></Panel>}
    {stage === "settlement" && plan && <><Status loading={snapshotCatalog.loading} error={snapshotCatalog.error} /><BusinessSettlementView mode={view} key={plan.id} plan={plan} settlements={settlements} observations={snapshotCatalog.data?.observations || []} busy={busy} canSubmit={canWrite && snapshotReady && plan.usage_assessment?.legacy_affected===false} theme={theme} settle={(observation) => void command("settle", observation)} review={() => navigate("review")} analyze={(settlement) => analyze(settlement.id, settlement.name, plan)} /></>}
    {stage === "review" && plan && <BusinessReview key={plan.id} source={s.source} date={s.date} plan={plan} predictions={catalog.data?.predictions || []} settlements={settlements} comparisonSettlements={comparisonSettlements} actor={actor} reason={reason} revision={`${revision}:${localRevision}`} analyze={(issue) => analyze(issue.id, issue.name, plan)} modelReview={() => { bindPrediction(plan); navigate("rsi"); }} />}
    {plan&&(stage==="review"||view==="report")&&<StudyReport key={plan.id+":"+localRevision} plan={plan}/>}
  </div>;
}
