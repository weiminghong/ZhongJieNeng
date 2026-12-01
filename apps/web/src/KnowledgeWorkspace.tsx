import BoundedSelect from "./BoundedSelect";
import { useEffect, useRef, useState } from "react";
import { request, stamp, useResource } from "./api";
import { requestKey } from "./requestKey";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import KnowledgeUpload from "./KnowledgeUpload";
import KnowledgeSearch from "./KnowledgeSearch";
import KnowledgeGraph from "./KnowledgeGraph";
import { authorityName, citationName, environmentName, knowledgeQuery, knowledgeState, type KnowledgeCapabilities, type KnowledgeClause, type KnowledgeDocument, type KnowledgeScope, type KnowledgeVersion } from "./knowledgeTypes";
import type { Theme } from "./types";
type VersionDetail = { version: KnowledgeVersion; clauses: KnowledgeClause[]; events: { kind?: string; state: string; actor: string; reason: string; created_at: string }[]; capabilities: KnowledgeCapabilities; notice: string };

export default function KnowledgeWorkspace({ source, date, graph = false, theme, draftRule, businessObject, initialRegion="山东" }: { source: string; date: string; initialRegion?:string; graph?: boolean; theme: Theme; draftRule: (clause: KnowledgeClause) => void; businessObject?: { id: string; name: string } | null }) {
  const [filters, setFilters] = useState<KnowledgeScope>({ region: initialRegion, market: initialRegion==="浙江"?"全部":"现货", business_date: date, knowledge_at: "", environment: "research" });
  const [revision, setRevision] = useState(0);
  const [chosenDocument, setChosenDocument] = useState("");
  const [chosenVersion, setChosenVersion] = useState("");
  const [chosenClause, setChosenClause] = useState("");
  const [pinnedVersion, setPinnedVersion] = useState<KnowledgeVersion | null>(null);
  const [pendingFocus, setPendingFocus] = useState<{ version: string; clause: string; serial: number } | null>(null);
  const navigationSerial = useRef(0);
  const detailAnchor = useRef<HTMLElement>(null);
  const focusedAnchor = useRef<HTMLElement>(null);
  const [actor, setActor] = useState(""); const [reason, setReason] = useState(""); const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [message, setMessage] = useState("");
  const [revealing, setRevealing] = useState(false);
  const catalog = useResource<{ documents: KnowledgeDocument[]; capabilities: KnowledgeCapabilities; notice: string }>("/api/v1/knowledge/catalog?" + knowledgeQuery(filters), revision);
  const documents = catalog.data?.documents.map((d) => ({ ...d, versions: d.versions.filter((v) => v.environment === filters.environment) })).filter((d) => d.versions.length) || [];
  // A directly authorized citation can resolve before the refreshed directory.
  // Keep its explicit selection instead of replacing it with the first document.
  if (pinnedVersion) {
    const index = documents.findIndex((d) => d.id === pinnedVersion.document_id);
    if (index < 0) documents.unshift({ id: pinnedVersion.document_id, document_id: pinnedVersion.document_id, title: pinnedVersion.title, versions: [pinnedVersion] });
    else if (!documents[index].versions.some((v) => v.id === pinnedVersion.id)) documents[index] = { ...documents[index], versions: [pinnedVersion, ...documents[index].versions] };
  }
  const document = chosenDocument ? documents.find((d) => d.id === chosenDocument) : documents.find(d=>d.versions.some(v=>v.authority==="official"))||documents[0];
  const version = chosenVersion ? document?.versions.find((v) => v.id === chosenVersion) : document?.versions[0];
  const detail = useResource<VersionDetail>(chosenVersion || version ? `/api/v1/knowledge/versions/${encodeURIComponent(chosenVersion || version!.id)}` : null, revision);
  const clause = chosenClause ? detail.data?.clauses.find((c) => c.id === chosenClause) : detail.data?.clauses.find(c=>/^第[一二三四五六七八九十百0-9]+条/.test(c.title||c.heading||""))||detail.data?.clauses[0];
  const [focusedClause, setFocusedClause] = useState<KnowledgeClause | null>(null);
  const [graphObject, setGraphObject] = useState(false);
  const caps = detail.data?.capabilities || catalog.data?.capabilities;
  const selectedVersion = detail.data?.version || version;
  function resetNavigation() {
    navigationSerial.current += 1; setPendingFocus(null); setPinnedVersion(null); setFocusedClause(null); setConfirmed(false); setReason(""); setMessage(""); setError(""); setRevealing(false);
  }
  function changeFilters(next: KnowledgeScope) { resetNavigation(); setChosenDocument(""); setChosenVersion(""); setChosenClause(""); setFilters(next); }
  useEffect(() => {
    if (!pendingFocus || detail.data?.version.id !== pendingFocus.version || clause?.id !== pendingFocus.clause) return;
    const frame = requestAnimationFrame(() => {
      if (navigationSerial.current !== pendingFocus.serial) return;
      const anchor = graph ? focusedAnchor.current : detailAnchor.current;
      if (!anchor) return;
      anchor.scrollIntoView({ block: "start", behavior: "instant" }); anchor.focus({ preventScroll: true }); setPendingFocus(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [pendingFocus, detail.data?.version.id, clause?.id, graph, focusedClause?.id]);
  async function publication(action: string) {
    const serial = navigationSerial.current;
    if (!selectedVersion) return; setBusy(true); setError(""); setMessage("");
    try { await request("/api/v1/knowledge/publication-commands", { version_id: selectedVersion.id, action, actor: actor.trim(), reason: reason.trim(), key: requestKey(), confirmed }); setRevision((v) => v + 1); if (navigationSerial.current !== serial) return; setConfirmed(false); setMessage("资料状态已保存，请核对最新审核与发布记录。"); }
    catch (e) { if (navigationSerial.current === serial) setError(businessText((e as Error).message)); } finally { setBusy(false); }
  }
  async function showClause(id: string) {
    const serial = ++navigationSerial.current; setError(""); setMessage(""); setRevealing(true); setConfirmed(false);
    try {
      const r = await request<{ clause: KnowledgeClause }>(`/api/v1/knowledge/clauses/${encodeURIComponent(id)}`);
      if (navigationSerial.current !== serial) return;
      const target = await request<VersionDetail>(`/api/v1/knowledge/versions/${encodeURIComponent(r.clause.version_id)}`);
      if (navigationSerial.current !== serial) return;
      const exact = target.clauses.find((c) => c.id === id || c.clause_id === id);
      if (!exact) throw new Error("引用条款与返回版本不一致，未切换到其他条款。");
      setPinnedVersion(target.version); setChosenDocument(target.version.document_id); setChosenVersion(target.version.id); setChosenClause(exact.id); setReason("");
      setFocusedClause(graph ? exact : null); setPendingFocus({ version: target.version.id, clause: exact.id, serial }); setMessage("已定位引用的资料版本与原文条款。");
    } catch (e) { if (navigationSerial.current === serial) { setError(businessText((e as Error).message)); setMessage(""); } }
    finally { if (navigationSerial.current === serial) setRevealing(false); }
  }
  const writable = !!actor.trim() && !!reason.trim() && !busy;
  return <div className="knowledge-workspace">
    <p className="research-qualification">政策原文来自另外收录的官方资料，不属于已有公开文件的21列数据。政策适用地区与数据集地域分别核对；检索命中只提供依据，不会自动给预测或金额套用规则。</p><Panel title="知识适用范围" subtitle="资料适用日期与系统获知时点分别核对；权限由服务器判定。">
      <div className="business-form-grid"><label>政策适用地区<input value={filters.region} onChange={(e) => changeFilters({ ...filters, region: e.target.value })} /></label><label>市场<input value={filters.market} onChange={(e) => changeFilters({ ...filters, market: e.target.value })} /></label><label>业务适用日期<input type="date" value={filters.business_date} onChange={(e) => changeFilters({ ...filters, business_date: e.target.value })} /></label><label>系统获知截至<input type="datetime-local" value={filters.knowledge_at} onChange={(e) => changeFilters({ ...filters, knowledge_at: e.target.value })} /></label><label>检索环境<select value={filters.environment} onChange={(e) => changeFilters({ ...filters, environment: e.target.value })}><option value="research">历史研究</option><option value="synthetic">合成演示</option><option value="production">生产适用资料</option></select></label></div>
      <p className="research-help">{businessText(catalog.data?.notice)} {catalog.data?.capabilities.identity_mode === "intranet_declared" ? "当前身份为内网声明，生产授权仍须单独接入。" : ""}</p>
    </Panel>
    <Status loading={catalog.loading || revealing} error={catalog.error || error} />{message && <p className="inline-success" role="status">{message}</p>}
    <Panel title="资料与版本"><div className="research-filters"><label>资料<BoundedSelect aria-label="资料名称" value={document?.id || ""} onChange={(e) => { resetNavigation(); setChosenDocument(e.target.value); setChosenVersion(""); setChosenClause(""); }}><option value="">选择资料</option>{documents.map((d) => <option key={d.id} value={d.id}>{businessText(d.title)}</option>)}</BoundedSelect></label><label>收录版本<BoundedSelect aria-label="资料收录版本" value={version?.id || ""} onChange={(e) => { resetNavigation(); setChosenVersion(e.target.value); setChosenClause(""); }}><option value="">选择版本</option>{document?.versions.map((v) => <option key={v.id} value={v.id}>第{v.version}版 · {knowledgeState(v.state)} · {v.effective_from}</option>)}</BoundedSelect></label></div>{!catalog.loading && !catalog.error && !documents.length && <p className="research-empty">当前范围和权限内尚无此环境资料。可核对筛选条件，或收录新文件与文本后完成审核。</p>}</Panel>
    {graph ? <>{businessObject && <label className="unified-confirm"><input type="checkbox" checked={graphObject} onChange={(e) => setGraphObject(e.target.checked)} />只看与{businessText(businessObject.name)}关联的知识</label>}<KnowledgeGraph scope={filters} version={graphObject ? undefined : version?.id} object={graphObject ? businessObject?.id : undefined} revision={revision} theme={theme} selectClause={(id) => void showClause(id)} /></> : <>
      <KnowledgeUpload initialRegion={initialRegion} scope={source} parent={version} canUpload={catalog.data?.capabilities.can_upload === true} saved={(v) => { resetNavigation(); setFilters({ ...filters, region: v.region, market: v.market, environment: v.environment, business_date: v.effective_from, knowledge_at: "" }); setPinnedVersion(v); setChosenDocument(v.document_id); setChosenVersion(v.id); setChosenClause(""); setRevision((r) => r + 1); setMessage("资料已收录，已切到新版本的适用起日与当前获知时点，请核对解析条款与状态。"); }} />
      {selectedVersion && <Panel title="第二步 · 核对解析原文与发布审核">
        <Status loading={detail.loading} error={detail.error} />
        <dl className="unified-source-facts"><div><dt>资料状态</dt><dd>{knowledgeState(selectedVersion.state)} · {knowledgeState(selectedVersion.parse_status)}</dd></div><div><dt>来源与环境</dt><dd>{authorityName(selectedVersion.authority)} · {environmentName(selectedVersion.environment)}</dd></div><div><dt>可见范围</dt><dd>{selectedVersion.visibility === "public" ? "公开" : selectedVersion.visibility === "restricted" ? "授权受限" : "内部"}</dd></div><div><dt>发布机构与文号</dt><dd>{businessText(selectedVersion.issuer || "未提供")} · {businessText(selectedVersion.document_number || "未提供")}</dd></div><div><dt>适用日期</dt><dd>{selectedVersion.effective_from} 至 {selectedVersion.effective_to || "未设止日"}</dd></div></dl>
        <p><a className="button" href={`/api/v1/knowledge/versions/${encodeURIComponent(selectedVersion.id)}/original`}>下载授权原件核对</a></p>
        <div className="research-filters"><label>原文条款<BoundedSelect aria-label="原文条款" value={clause?.id || ""} onChange={(e) => { navigationSerial.current += 1; setPendingFocus(null); setChosenClause(e.target.value); setConfirmed(false); }}><option value="">选择条款</option>{detail.data?.clauses.map((c, i) => <option key={c.id} value={c.id}>{i + 1}. {businessText(c.title || c.heading || "原文段落")}</option>)}</BoundedSelect></label></div>
        {clause ? <article className="knowledge-citation knowledge-focus-target" ref={detailAnchor} tabIndex={-1} aria-label={`引用原文：${clause.title || clause.heading || "条款"}`}><h3>{businessText(clause.title || clause.heading)}</h3><p className="knowledge-source-line">{businessText(citationName(clause.citation))}</p><p className="knowledge-original">{clause.text}</p></article> : <p className="research-empty">此版本尚无可核对条款；待识别或解析失败资料不能提交发布。</p>}
        {clause && initialRegion!=="浙江" && <button disabled={selectedVersion.state !== "published"} onClick={() => draftRule(clause)}>按此已发布条款起草研究规则</button>}
        <div className="business-form-grid"><label>审核操作人<input value={actor} onChange={(e) => setActor(e.target.value)} /></label><label className="business-form-wide">审核或发布依据<textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></label></div>
        <label className="unified-confirm"><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />已核对原件、版本、来源与适用范围</label>
        <div className="research-filters"><button disabled={!writable || selectedVersion.parse_status !== "ready" || !["draft", "rejected"].includes(selectedVersion.state)} onClick={() => void publication("submit")}>提交审核</button><button disabled={!writable || !confirmed || !caps?.can_review || selectedVersion.state !== "submitted"} onClick={() => void publication("approve")}>审核通过</button><button disabled={!writable || !caps?.can_review || !["submitted", "approved"].includes(selectedVersion.state)} onClick={() => void publication("reject")}>退回核对</button><button className="primary-button" disabled={!writable || !confirmed || !caps?.can_publish || selectedVersion.state !== "approved"} onClick={() => void publication("publish")}>发布可引用版本</button><button disabled={!writable || !caps?.can_publish || selectedVersion.state !== "published"} onClick={() => void publication("withdraw")}>撤回当前版本</button></div>
        {!!detail.data?.events.length && <div>{detail.data.events.map((e, i) => <article className="unified-review-history" key={i}><h3>{e.kind === "relation" || e.state.startsWith("relation:") ? "关系已确认" : knowledgeState(e.state)}</h3><p>{businessText(e.reason)}</p><small>{businessText(e.actor)} · {stamp(e.created_at)}</small></article>)}</div>}
      </Panel>}
      <KnowledgeSearch scope={filters} revision={revision} choose={(hit) => void showClause(hit.clause_id || hit.id)} draftRule={initialRegion==="浙江"?()=>{setMessage("请在浙江业务链的政策规则页，选择当前经营画像、原文条款与固定工具，保存规则候选。");}:draftRule} />
    </>}
    {focusedClause && <Panel title="所引用条款的原文"><article className="knowledge-focus-target" ref={focusedAnchor} tabIndex={-1} aria-label={`引用原文：${focusedClause.title || "条款"}`}><h3>{businessText(focusedClause.title)}</h3><p className="knowledge-source-line">{businessText(citationName(focusedClause.citation))}</p><p className="knowledge-original">{focusedClause.text}</p></article><button onClick={() => { navigationSerial.current += 1; setPendingFocus(null); setFocusedClause(null); }}>关闭本次引用核对</button></Panel>}
  </div>;
}
