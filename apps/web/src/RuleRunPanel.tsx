import BusinessSelect from "./BusinessSelect";
import { useState } from "react";
import { fmt, request, useResource } from "./api";
import { requestKey } from "./requestKey";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import type { BusinessCatalog } from "./businessTypes";
import type { RuleSummary } from "./ruleTypes";

export default function RuleRunPanel({ source, date, rule, actor, reason, saved }: { source: string; date: string; rule: RuleSummary; actor: string; reason: string; saved: () => void }) {
  const [chosen, setChosen] = useState(""); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const [result, setResult] = useState<{ value?: number; reference?: number; delta?: number; fee?: number; penalty?: number; settled_hours?: number } | null>(null);
  const catalog = useResource<BusinessCatalog>(date ? "/api/v1/business/catalog?" + new URLSearchParams({ source_key: source, trading_date: date }) : null);
  const settlements = catalog.data?.plans.flatMap((p) => p.latest_settlement ? [p.latest_settlement] : []) || [];
  async function run() {
    setBusy(true); setError(""); setResult(null);
    try { const value = await request<{ result: NonNullable<typeof result> }>("/api/v1/rules/commands", { action: "run", rule_id: rule.id, business_object_id: chosen, region: "山东", market: "现货", trading_date: date, source_mode: "public_reference", actor: actor.trim(), reason: reason.trim(), key: requestKey(), confirmed: false }); setResult(value.result); saved(); }
    catch (e) { setError(businessText((e as Error).message)); } finally { setBusy(false); }
  }
  return <Panel title="第三步 · 按保存的结算快照执行规则" subtitle="恢复方案申报量与原始实际观测，不手抄数据、不用当前文件覆盖旧快照。">
    <Status loading={catalog.loading} error={catalog.error || error} />
    <div className="research-filters"><label>已保存的实绩结算<BusinessSelect value={chosen} onChange={(e) => setChosen(e.target.value)}><option value="">选择要核对的结算</option>{settlements.map((s) => <option key={s.id} value={s.id}>{businessText(s.name)}</option>)}</BusinessSelect></label><button className="primary-button" disabled={busy || !actor.trim() || !reason.trim() || rule.can_use !== true || !settlements.some((s) => s.id === chosen)} onClick={() => void run()}>执行并保存研究规则结果</button></div>
    {!catalog.loading && !catalog.error && !settlements.length && <p className="research-empty">当前来源与日期暂无可恢复的实绩结算。先在业务链保存方案与结算，或使用任务助手接续。</p>}
    {result && <div className="research-metrics"><div><span>规则运行净额 / 元</span><strong>{fmt(result.value, 2)}</strong></div><div><span>同范围参考差额 / 元</span><strong>{fmt(result.delta, 2)}</strong></div><div><span>费用 / 元</span><strong>{fmt(result.fee, 2)}</strong></div><div><span>考核参考扣减 / 元</span><strong>{fmt(result.penalty, 2)}</strong></div></div>}
  </Panel>;
}
