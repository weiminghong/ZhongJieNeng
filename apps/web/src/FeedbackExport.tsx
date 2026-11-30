import BoundedSelect from "./BoundedSelect";
import { useState } from "react";
import { fmt, request, stamp, useResource } from "./api";
import { requestKey } from "./requestKey";
import { businessText } from "./presentation";
import { Status } from "./components";
type Pack = { id: string; name: string; date: string; created_at: string; actor: string; summary: string; notice: string; references: { kind: string; id: string | null; name: string; date?: string; notice?: string }[]; issue: { name: string; state_name: string; reason: string; evidence: string; verification?: { metric: string; before: number; after: number; delta: number; unit: string; outcome: string } } };
export default function FeedbackExport({ source, date, issue, actor, reason }: { source: string; date: string; issue: { id: string; state: string }; actor: string; reason: string }) {
  const [chosen, setChosen] = useState(""); const [revision, setRevision] = useState(0); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const scope = new URLSearchParams({ source_key: source, trading_date: date });
  const list = useResource<{ records: Pack[] }>("/api/v1/integrations/feedback-exports?" + scope, revision);
  const detail = useResource<Pack>(chosen ? `/api/v1/integrations/feedback-exports/${encodeURIComponent(chosen)}?` + scope : null, revision);
  async function save() {
    setBusy(true); setError("");
    try { const result = await request<Pack>("/api/v1/integrations/feedback-exports", { source_key: source, date, issue_id: issue.id, actor: actor.trim(), reason: reason.trim(), key: requestKey() }); setChosen(result.id); setRevision((v) => v + 1); }
    catch (e) { setError(businessText((e as Error).message)); } finally { setBusy(false); }
  }
  const pack = detail.data;
  return <section className="knowledge-citation"><h3>已核验反馈引用包</h3><p className="research-help">引用包保留核验时的模型、预测、方案、结算及人工证据，不触发训练或自动学习。事项后来重新打开时旧包仍保留，不能据此认定当前事项已关闭。</p><button disabled={busy || issue.state !== "verified" || !actor.trim() || !reason.trim()} onClick={() => void save()}>导出已核验反馈引用包</button><Status loading={list.loading || detail.loading} error={error || list.error || detail.error} /><div className="research-filters"><label>当前来源日期的引用包<BoundedSelect value={chosen} onChange={(e) => setChosen(e.target.value)}><option value="">选择保存的引用包</option>{list.data?.records.map((r) => <option key={r.id} value={r.id}>{businessText(r.name)} · {stamp(r.created_at)}</option>)}</BoundedSelect></label></div>{pack && <><h3>{businessText(pack.name)}</h3><p>{businessText(pack.summary)}</p><p>{businessText(pack.issue.evidence)}</p>{pack.issue.verification && <p>{businessText(pack.issue.verification.metric)}：原值 {fmt(pack.issue.verification.before, 3)} / 对照 {fmt(pack.issue.verification.after, 3)} {pack.issue.verification.unit} · {businessText(pack.issue.verification.outcome)}</p>}<ul>{pack.references.map((r, index) => <li key={`${r.kind}:${index}`}>{businessText(r.name)}{r.date ? " · " + r.date : ""}{r.notice ? " · " + businessText(r.notice) : ""}</li>)}</ul><p className="research-help">{businessText(pack.notice)}</p><a className="button" href={`/api/v1/integrations/feedback-exports/${encodeURIComponent(pack.id)}/download?` + scope}>下载可读反馈引用包</a></>}</section>;
}
