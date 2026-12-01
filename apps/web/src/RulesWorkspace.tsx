import BoundedSelect from "./BoundedSelect";
import { useEffect, useRef, useState } from "react";
import { fmt, request, stamp, useResource } from "./api";
import { requestKey } from "./requestKey";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import { citationName, type KnowledgeClause } from "./knowledgeTypes";
import RuleExampleForm, { emptyRuleExample, ruleExamplePayload } from "./RuleExampleForm";
import type { RuleDetail, RuleParameters, RuleSummary } from "./ruleTypes";
import RuleRunPanel from "./RuleRunPanel";
import RuleTestResults from "./RuleTestResults";

export default function RulesWorkspace({ source, date, clause, chooseKnowledge }: { source: string; date: string; clause: KnowledgeClause | null; chooseKnowledge: () => void }) {
  const [revision, setRevision] = useState(0); const [selected, setSelected] = useState("");
  const [pinnedRule, setPinnedRule] = useState<RuleDetail | null>(null);
  const [pendingFocus, setPendingFocus] = useState<string | null>(null);
  const selectionSerial = useRef(0);
  const ruleAnchor = useRef<HTMLDivElement>(null);
  const [form, setForm] = useState({ name: "", region: "山东", market: "现货", effective_from: date, effective_to: "", usage: "research_only", actor: "", reason: "" });
  const [parameters, setParameters] = useState<{[K in keyof RuleParameters]:RuleParameters[K]|''}>({ fee_yuan_mwh: '', min_bid_mwh: '', max_bid_mwh: null, deviation_tolerance_mwh: '', penalty_yuan_mwh: '' });
  const [example, setExample] = useState(emptyRuleExample); const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  const params = new URLSearchParams({ region: form.region, market: form.market, business_date: date });
  const catalog = useResource<{ rules: RuleSummary[]; notice: string; capabilities?: { can_draft: boolean; can_test: boolean; can_approve: boolean; can_retire: boolean; can_run: boolean } }>("/api/v1/rules/catalog?" + params, revision);
  const records: RuleSummary[] = [...(catalog.data?.rules || [])];
  if (pinnedRule && !records.some((r) => r.id === pinnedRule.id)) records.unshift(pinnedRule);
  const rule = selected ? records.find((r) => r.id === selected) : records[0];
  const selectedRuleId = selected || rule?.id;
  const detail = useResource<RuleDetail>(selectedRuleId ? `/api/v1/rules/${encodeURIComponent(selectedRuleId)}` : null, revision);
  const current = detail.data || (pinnedRule?.id === selectedRuleId ? pinnedRule : rule);
  const set = (key: keyof typeof form, value: string) => setForm((p) => ({ ...p, [key]: value }));
  const parametersReady=Object.entries(parameters).every(([k,v])=>k==="max_bid_mwh"?v===null||typeof v==="number"&&Number.isFinite(v):typeof v==="number"&&Number.isFinite(v));
  const allowed = !!form.actor.trim() && !!form.reason.trim() && !busy;
  function selectRule(id: string) { selectionSerial.current += 1; setSelected(id); setPinnedRule(null); setPendingFocus(null); setConfirmed(false); setError(""); setMessage(""); setForm((p) => ({ ...p, reason: "" })); }
  useEffect(() => {
    if (!pendingFocus || detail.data?.id !== pendingFocus) return;
    const serial = selectionSerial.current;
    const frame = requestAnimationFrame(() => { if (selectionSerial.current !== serial) return; ruleAnchor.current?.scrollIntoView({ block: "start", behavior: "instant" }); ruleAnchor.current?.focus({ preventScroll: true }); setPendingFocus(null); });
    return () => cancelAnimationFrame(frame);
  }, [pendingFocus, detail.data?.id]);
  async function act(action: string) {
    const serial = selectionSerial.current;
    setBusy(true); setError(""); setMessage("");
    try {
      const body = action === "draft" ? { draft: { name: form.name.trim(), clause_id: clause?.clause_id || clause?.id, region: form.region, market: form.market, effective_from: form.effective_from, effective_to: form.effective_to || null, usage: form.usage, parameters, examples: [ruleExamplePayload(example)] } } : { rule_id: selectedRuleId };
      const result = await request<RuleDetail & { rule?: RuleDetail }>("/api/v1/rules/commands", { action, ...body, actor: form.actor.trim(), reason: form.reason.trim(), key: requestKey(), confirmed });
      setRevision((v) => v + 1);
      if (selectionSerial.current !== serial) return;
      const saved = result.rule || result;
      if (saved.id && action === "draft") { setPinnedRule(saved); setSelected(saved.id); setPendingFocus(saved.id); }
      else if (pinnedRule?.id === saved.id) setPinnedRule(saved);
      setConfirmed(false); setMessage(action === "test" ? "规则测试已实际执行，请核对保存的通过与失败结果。" : "规则操作已保存，请核对当前状态与审核记录。");
    } catch (e) { if (selectionSerial.current === serial) setError(businessText((e as Error).message)); } finally { setBusy(false); }
  }
  return <div className="knowledge-workspace">
    <Panel title="第一步 · 从原文条款形成规则草稿" subtitle="只配置白名单业务参数，不执行资料中的代码或指令。">
      {clause ? <article className="knowledge-citation"><h3>{businessText(citationName(clause.citation))}</h3><p className="knowledge-original">{clause.text}</p></article> : <p className="research-empty">先到知识政策中核对已发布条款，再带入这里起草规则。</p>}<button onClick={chooseKnowledge}>前往核对引用条款</button>
      <div className="business-form-grid"><label className="business-form-wide">规则业务名称<input value={form.name} onChange={(e) => set("name", e.target.value)} /></label><label>地区<input value={form.region} onChange={(e) => set("region", e.target.value)} /></label><label>市场<input value={form.market} onChange={(e) => set("market", e.target.value)} /></label><label>适用起日<input type="date" value={form.effective_from} onChange={(e) => set("effective_from", e.target.value)} /></label><label>适用止日<input type="date" value={form.effective_to} onChange={(e) => set("effective_to", e.target.value)} /></label><label>执行用途<select value={form.usage} onChange={(e) => set("usage", e.target.value)}><option value="research_only">历史研究</option><option value="synthetic_only">合成演示</option></select></label>
        {([{ key: "fee_yuan_mwh", name: "单位费用 / 元/MWh" }, { key: "min_bid_mwh", name: "最低申报量 / MWh" }, { key: "max_bid_mwh", name: "最高申报量 / MWh（可空）" }, { key: "deviation_tolerance_mwh", name: "偏差容许量 / MWh" }, { key: "penalty_yuan_mwh", name: "超限参考扣减 / 元/MWh" }] as const).map((x) => <label key={x.key}>{x.name}<input type="number" min={0} value={parameters[x.key] ?? ""} onChange={(e) => setParameters({ ...parameters, [x.key]: e.target.value === "" ? (x.key === "max_bid_mwh"?null:"") : Number(e.target.value) })} /></label>)}
      </div>
      <h3>可复核的边界测试样例</h3><RuleExampleForm value={example} change={setExample} />
      <div className="business-form-grid"><label>操作人<input value={form.actor} onChange={(e) => set("actor", e.target.value)} /></label><label className="business-form-wide">操作依据<textarea rows={2} value={form.reason} onChange={(e) => set("reason", e.target.value)} /></label></div>
      <button className="primary-button" disabled={!parametersReady || !allowed || !catalog.data?.capabilities?.can_draft || !clause || !form.name.trim() || !form.effective_from} onClick={() => void act("draft")}>保存带条款依据的规则草稿</button>
    </Panel>
    <Status loading={catalog.loading} error={catalog.error || error} />{message && <p className="inline-success" role="status">{message}</p>}
    <Panel title="第二步 · 测试与审核启用"><p className="research-help">{businessText(catalog.data?.notice)}</p><p className="research-help">上方是待保存的新草稿；这里的测试与审核只使用所选已保存版本的参数和样例。切换版本会清除原确认和运行结果。</p><div className="research-filters"><label>规则版本<BoundedSelect value={selectedRuleId || ""} onChange={(e) => selectRule(e.target.value)}><option value="">选择规则</option>{records.map((r) => <option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版 · {r.state_name}</option>)}</BoundedSelect></label></div>
      <Status loading={detail.loading} error={detail.error} />
      {!catalog.loading && !catalog.error && !rule && <p className="research-empty">当前地区与日期尚无保存规则。</p>}
      <div ref={ruleAnchor} className="knowledge-focus-target" tabIndex={-1} aria-label="所选规则的测试与审核">{current && <><h3>{businessText(current.name)} · 第{current.version}版</h3><dl className="unified-source-facts"><div><dt>规则状态</dt><dd>{businessText(current.state_name)}</dd></div><div><dt>用途</dt><dd>{current.usage === "synthetic_only" ? "合成演示" : "历史研究"}</dd></div><div><dt>最近测试</dt><dd>{current.latest_test ? `${current.latest_test.passed ? "通过" : "未通过"} · ${current.latest_test.examples_passed}/${current.latest_test.examples_total} 个样例` : "尚未测试"}</dd></div><div><dt>原文依据</dt><dd>{businessText(citationName(current.clause?.citation))}</dd></div></dl><p className="knowledge-original">{current.clause?.text}</p>
        <p className="research-help">{businessText(rule?.eligibility_notice || "")}</p>
        <label className="unified-confirm"><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />已核对原文适用范围、测试输入与预期结果</label><div className="research-filters"><button disabled={!allowed || !catalog.data?.capabilities?.can_test || !["draft", "tested"].includes(current.state)} onClick={() => void act("test")}>实际运行规则测试</button><button className="primary-button" disabled={!allowed || !catalog.data?.capabilities?.can_approve || !confirmed || !current.latest_test?.passed || current.state !== "tested"} onClick={() => void act("approve")}>审核启用研究规则</button><button disabled={!allowed || !catalog.data?.capabilities?.can_test || !["draft", "tested"].includes(current.state)} onClick={() => void act("reject")}>退回核对</button><button disabled={!allowed || !catalog.data?.capabilities?.can_retire || !confirmed || current.state !== "approved"} onClick={() => void act("retire")}>停用所选规则</button></div>
        <p className="research-help">生产规则未启用企业授权，不提供生产发布入口。研究规则通过测试与审核后，可在任务助手选择并执行，结果保留原文依据与运行记录。</p>
      </>}</div>
    </Panel>
    {current && <RuleRunPanel key={current.id} source={source} date={date} rule={{ ...current, can_use: rule?.can_use === true && catalog.data?.capabilities?.can_run === true }} actor={form.actor} reason={form.reason} saved={() => setRevision((v) => v + 1)} />}
    {!!detail.data?.tests?.length && <RuleTestResults tests={detail.data.tests} />}
    {!!detail.data?.runs?.length && <Panel title="规则执行记录">{detail.data.runs.map((r, i) => <article className="unified-review-history" key={r.id || i}><h3>{businessText(r.name || "规则研究运行")}</h3><p>{businessText(r.summary || "使用保存的业务输入执行。")}</p>{r.result && <p>净额 {fmt(r.result.value, 2)} 元 · 参考差额 {fmt(r.result.delta, 2)} 元 · 费用 {fmt(r.result.fee, 2)} 元</p>}{r.created_at && <small>{stamp(r.created_at)}</small>}</article>)}</Panel>}
    {!!detail.data?.history?.length && <Panel title="规则审核与状态记录">{detail.data.history.map((h, i) => <article className="unified-review-history" key={i}><h3>{businessText(h.state_name || "规则操作")}</h3><p>{businessText(h.reason || "")}</p><small>{businessText(h.actor || "")}{h.created_at ? " · " + stamp(h.created_at) : ""}</small></article>)}</Panel>}
  </div>;
}
