import { useState } from "react";
import { request, stamp, useResource } from "./api";
import { requestKey } from "./requestKey";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import KnowledgeUpload from "./KnowledgeUpload";
import KnowledgeSearch from "./KnowledgeSearch";
import KnowledgeGraph from "./KnowledgeGraph";
import { authorityName, citationName, environmentName, knowledgeQuery, knowledgeState, type KnowledgeCapabilities, type KnowledgeClause, type KnowledgeDocument, type KnowledgeScope, type KnowledgeVersion } from "./knowledgeTypes";
import type { Theme } from "./types";

export default function KnowledgeWorkspace({ source, date, graph = false, theme, draftRule, businessObject }: { source: string; date: string; graph?: boolean; theme: Theme; draftRule: (clause: KnowledgeClause) => void; businessObject?: { id: string; name: string } | null }) {
  const [filters, setFilters] = useState<KnowledgeScope>({ region: "山东", market: "现货", business_date: date, knowledge_at: "", environment: "research" });
  const [revision, setRevision] = useState(0);
  const [chosenDocument, setChosenDocument] = useState("");
  const [chosenVersion, setChosenVersion] = useState("");
  const [chosenClause, setChosenClause] = useState("");
  const [actor, setActor] = useState(""); const [reason, setReason] = useState(""); const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  const catalog = useResource<{ documents: KnowledgeDocument[]; capabilities: KnowledgeCapabilities; notice: string }>("/api/v1/knowledge/catalog?" + knowledgeQuery(filters), revision);
  const documents = catalog.data?.documents.map((d) => ({ ...d, versions: d.versions.filter((v) => v.environment === filters.environment) })).filter((d) => d.versions.length) || [];
  const document = documents.find((d) => d.id === chosenDocument) || documents[0];
  const version = document?.versions.find((v) => v.id === chosenVersion) || document?.versions[0];
  const detail = useResource<{ version: KnowledgeVersion; clauses: KnowledgeClause[]; events: { state: string; actor: string; reason: string; created_at: string }[]; capabilities: KnowledgeCapabilities; notice: string }>(version ? `/api/v1/knowledge/versions/${encodeURIComponent(version.id)}` : null, revision);
  const clause = detail.data?.clauses.find((c) => c.id === chosenClause) || detail.data?.clauses[0];
  const [focusedClause, setFocusedClause] = useState<KnowledgeClause | null>(null);
  const [graphObject, setGraphObject] = useState(false);
  const caps = detail.data?.capabilities || catalog.data?.capabilities;
  const selectedVersion = detail.data?.version || version;
  async function publication(action: string) {
    if (!selectedVersion) return; setBusy(true); setError(""); setMessage("");
    try { await request("/api/v1/knowledge/publication-commands", { version_id: selectedVersion.id, action, actor: actor.trim(), reason: reason.trim(), key: requestKey(), confirmed }); setRevision((v) => v + 1); setConfirmed(false); setMessage("资料状态已保存，请核对最新审核与发布记录。"); }
    catch (e) { setError(businessText((e as Error).message)); } finally { setBusy(false); }
  }
  async function showClause(id: string) { setError(""); try { const r = await request<{ clause: KnowledgeClause }>(`/api/v1/knowledge/clauses/${encodeURIComponent(id)}`); setFocusedClause(r.clause); } catch (e) { setError(businessText((e as Error).message)); } }
  const writable = !!actor.trim() && !!reason.trim() && !busy;
  return <div className="knowledge-workspace">
    <Panel title="知识适用范围" subtitle="资料适用日期与系统获知时点分别核对；权限由服务器判定。">
      <div className="business-form-grid"><label>地区<input value={filters.region} onChange={(e) => setFilters({ ...filters, region: e.target.value })} /></label><label>市场<input value={filters.market} onChange={(e) => setFilters({ ...filters, market: e.target.value })} /></label><label>业务适用日期<input type="date" value={filters.business_date} onChange={(e) => setFilters({ ...filters, business_date: e.target.value })} /></label><label>系统获知截至<input type="datetime-local" value={filters.knowledge_at} onChange={(e) => setFilters({ ...filters, knowledge_at: e.target.value })} /></label><label>检索环境<select value={filters.environment} onChange={(e) => setFilters({ ...filters, environment: e.target.value })}><option value="research">历史研究</option><option value="synthetic">合成演示</option><option value="production">生产适用资料</option></select></label></div>
      <p className="research-help">{businessText(catalog.data?.notice)} {catalog.data?.capabilities.identity_mode === "intranet_declared" ? "当前身份为内网声明，生产授权仍须单独接入。" : ""}</p>
    </Panel>
    <Status loading={catalog.loading} error={catalog.error || error} />{message && <p className="inline-success" role="status">{message}</p>}
    <Panel title="资料与版本"><div className="research-filters"><label>资料<select value={document?.id || ""} onChange={(e) => { setChosenDocument(e.target.value); setChosenVersion(""); setChosenClause(""); setConfirmed(false); }}><option value="">选择资料</option>{documents.map((d) => <option key={d.id} value={d.id}>{businessText(d.title)}</option>)}</select></label><label>版本<select value={version?.id || ""} onChange={(e) => { setChosenVersion(e.target.value); setChosenClause(""); setConfirmed(false); }}><option value="">选择版本</option>{document?.versions.map((v) => <option key={v.id} value={v.id}>第{v.version}版 · {knowledgeState(v.state)} · {v.effective_from}</option>)}</select></label></div>{!catalog.loading && !catalog.error && !documents.length && <p className="research-empty">当前范围和权限内尚无此环境资料。可核对筛选条件，或收录新文件与文本后完成审核。</p>}</Panel>
    {graph ? <>{businessObject && <label className="unified-confirm"><input type="checkbox" checked={graphObject} onChange={(e) => setGraphObject(e.target.checked)} />只看与{businessText(businessObject.name)}关联的知识</label>}<KnowledgeGraph scope={filters} version={graphObject ? undefined : version?.id} object={graphObject ? businessObject?.id : undefined} revision={revision} theme={theme} selectClause={(id) => void showClause(id)} /></> : <>
      <KnowledgeUpload scope={source} parent={version} canUpload={catalog.data?.capabilities.can_upload === true} saved={(v) => { setFilters({ ...filters, region: v.region, market: v.market, environment: v.environment, business_date: v.effective_from, knowledge_at: "" }); setChosenDocument(v.document_id); setChosenVersion(v.id); setRevision((r) => r + 1); setMessage("资料已收录，已切到新版本的适用起日与当前获知时点，请核对解析条款与状态。"); }} />
      {selectedVersion && <Panel title="第二步 · 核对解析原文与发布审核">
        <Status loading={detail.loading} error={detail.error} />
        <dl className="unified-source-facts"><div><dt>资料状态</dt><dd>{knowledgeState(selectedVersion.state)} · {knowledgeState(selectedVersion.parse_status)}</dd></div><div><dt>来源与环境</dt><dd>{authorityName(selectedVersion.authority)} · {environmentName(selectedVersion.environment)}</dd></div><div><dt>可见范围</dt><dd>{selectedVersion.visibility === "public" ? "公开" : selectedVersion.visibility === "restricted" ? "授权受限" : "内部"}</dd></div><div><dt>发布机构与文号</dt><dd>{businessText(selectedVersion.issuer || "未提供")} · {businessText(selectedVersion.document_number || "未提供")}</dd></div><div><dt>适用日期</dt><dd>{selectedVersion.effective_from} 至 {selectedVersion.effective_to || "未设止日"}</dd></div></dl>
        <p><a className="button" href={`/api/v1/knowledge/versions/${encodeURIComponent(selectedVersion.id)}/original`}>下载授权原件核对</a></p>
        <div className="research-filters"><label>原文条款<select value={clause?.id || ""} onChange={(e) => setChosenClause(e.target.value)}><option value="">选择条款</option>{detail.data?.clauses.map((c, i) => <option key={c.id} value={c.id}>{i + 1}. {businessText(c.title || c.heading || "原文段落")}</option>)}</select></label></div>
        {clause ? <article className="knowledge-citation"><h3>{businessText(clause.title || clause.heading)}</h3><p className="knowledge-source-line">{businessText(citationName(clause.citation))}</p><p className="knowledge-original">{clause.text}</p></article> : <p className="research-empty">此版本尚无可核对条款；待识别或解析失败资料不能提交发布。</p>}
        {clause && <button disabled={selectedVersion.state !== "published"} onClick={() => draftRule(clause)}>按此已发布条款起草研究规则</button>}
        <div className="business-form-grid"><label>审核操作人<input value={actor} onChange={(e) => setActor(e.target.value)} /></label><label className="business-form-wide">审核或发布依据<textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></label></div>
        <label className="unified-confirm"><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />已核对原件、版本、来源与适用范围</label>
        <div className="research-filters"><button disabled={!writable || selectedVersion.parse_status !== "ready" || !["draft", "rejected"].includes(selectedVersion.state)} onClick={() => void publication("submit")}>提交审核</button><button disabled={!writable || !confirmed || !caps?.can_review || selectedVersion.state !== "submitted"} onClick={() => void publication("approve")}>审核通过</button><button disabled={!writable || !caps?.can_review || !["submitted", "approved"].includes(selectedVersion.state)} onClick={() => void publication("reject")}>退回核对</button><button className="primary-button" disabled={!writable || !confirmed || !caps?.can_publish || selectedVersion.state !== "approved"} onClick={() => void publication("publish")}>发布可引用版本</button><button disabled={!writable || !caps?.can_publish || selectedVersion.state !== "published"} onClick={() => void publication("withdraw")}>撤回当前版本</button></div>
        {!!detail.data?.events.length && <div>{detail.data.events.map((e, i) => <article className="unified-review-history" key={i}><h3>{knowledgeState(e.state)}</h3><p>{businessText(e.reason)}</p><small>{businessText(e.actor)} · {stamp(e.created_at)}</small></article>)}</div>}
      </Panel>}
      <KnowledgeSearch scope={filters} revision={revision} choose={(hit) => setFocusedClause(hit)} draftRule={draftRule} />
    </>}
    {focusedClause && <Panel title="所引用条款的原文"><h3>{businessText(focusedClause.title)}</h3><p className="knowledge-source-line">{businessText(citationName(focusedClause.citation))}</p><p className="knowledge-original">{focusedClause.text}</p><button onClick={() => setFocusedClause(null)}>收起本次引用核对</button></Panel>}
  </div>;
}
