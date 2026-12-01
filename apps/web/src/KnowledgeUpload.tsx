import { useState } from "react";
import { request } from "./api";
import { requestKey } from "./requestKey";
import { Panel } from "./components";
import { businessText } from "./presentation";
import type { KnowledgeVersion } from "./knowledgeTypes";

export default function KnowledgeUpload({ scope, parent, canUpload, saved,initialRegion="山东" }: { scope: string; initialRegion?:string; parent?: KnowledgeVersion; canUpload: boolean; saved: (version: KnowledgeVersion) => void }) {
  const [open,setOpen]=useState(false);
  const [inputMode, setInputMode] = useState("file");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [form, setForm] = useState({ title: "", issuer: "", document_number: "", source_url: "", published_at: "", effective_from: "", effective_to: "", region: initialRegion, market: initialRegion==="浙江"?"全部":"现货", authority: "unverified", environment: "research", visibility: "internal", actor: "", reason: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [updateParent, setUpdateParent] = useState(false);
  const set = (key: keyof typeof form, value: string) => setForm((p) => ({ ...p, [key]: value }));
  async function upload() {
    setBusy(true); setError("");
    try {
      const bytes = inputMode === "file" ? new Uint8Array(await file!.arrayBuffer()) : new TextEncoder().encode(text);
      if (!bytes.length || bytes.length > 8 * 1024 * 1024) throw new Error("请选择有内容且不超过8 MiB的文件或文本。");
      let raw = ""; for (let i = 0; i < bytes.length; i += 16384) raw += String.fromCharCode(...bytes.subarray(i, i + 16384));
      const result = await request<{ version: KnowledgeVersion }>("/api/v1/knowledge/documents", { ...form, published_at: form.published_at ? form.published_at + ":00+08:00" : null, effective_to: form.effective_to || null, filename: inputMode === "file" ? file!.name : `${form.title}.txt`, content_base64: btoa(raw), scope, key: requestKey(), ...(updateParent && parent ? { document_id: parent.document_id, parent_version_id: parent.id } : {}) });
      saved(result.version); setFile(null); setText("");
    } catch (e) { setError(businessText((e as Error).message)); }
    finally { setBusy(false); }
  }
  if(!open)return <Panel title="扩展资料收录"><p>已有资料可直接核对。新增文件是独立输入，不参与21列模型特征。</p><button onClick={()=>setOpen(true)}>展开收录文件或文本</button></Panel>;
  return <Panel title="收录文件或文本" subtitle="收录后先解析和核对条款，审核发布前不作为正式可引用政策。">
    <button onClick={()=>setOpen(false)}>收起资料收录表单</button>
    {error && <p className="inline-error" role="alert">{error}</p>}
    <div className="business-form-grid">
      <label>输入方式<select value={inputMode} onChange={(e) => setInputMode(e.target.value)}><option value="file">上传文件</option><option value="text">粘贴原文</option></select></label>
      {parent && <label>版本归属<select value={updateParent ? "update" : "new"} onChange={(e) => setUpdateParent(e.target.value === "update")}><option value="new">新资料</option><option value="update">为所选资料新增版本</option></select></label>}
      <label className="business-form-wide">资料标题<input value={form.title} onChange={(e) => set("title", e.target.value)} /></label>
      {inputMode === "file" ? <label className="business-form-wide">原始文件（文本、Word或PDF，最大8 MiB）<input type="file" accept=".txt,.docx,.pdf" onChange={(e) => setFile(e.target.files?.[0] || null)} /></label> : <label className="business-form-wide">原文<textarea rows={7} value={text} onChange={(e) => setText(e.target.value)} /></label>}
      {([{ key: "issuer", name: "发布机构" }, { key: "document_number", name: "文号" }, { key: "source_url", name: "原文来源链接" }] as const).map((x) => <label key={x.key}>{x.name}<input value={form[x.key]} onChange={(e) => set(x.key, e.target.value)} /></label>)}
      <label>已知发布时间（北京时间，可空）<input type="datetime-local" value={form.published_at} onChange={(e) => set("published_at", e.target.value)} /></label><label>适用起日<input type="date" value={form.effective_from} onChange={(e) => set("effective_from", e.target.value)} /></label><label>适用止日（可空）<input type="date" value={form.effective_to} onChange={(e) => set("effective_to", e.target.value)} /></label>
      <label>地区<input value={form.region} onChange={(e) => set("region", e.target.value)} /></label><label>市场<input value={form.market} onChange={(e) => set("market", e.target.value)} /></label>
      <label>来源权威级别<select value={form.authority} onChange={(e) => set("authority", e.target.value)}><option value="unverified">来源待核验</option><option value="official">官方发布</option><option value="enterprise">企业资料</option><option value="confirmed_case">已确认案例</option></select></label>
      <label>适用环境<select value={form.environment} onChange={(e) => set("environment", e.target.value)}><option value="research">历史研究</option><option value="synthetic">合成演示</option></select></label>
      <label>可见范围<select value={form.visibility} onChange={(e) => set("visibility", e.target.value)}><option value="internal">内部</option><option value="public">公开</option></select></label>
      <label>操作人<input value={form.actor} onChange={(e) => set("actor", e.target.value)} /></label><label className="business-form-wide">收录依据<textarea rows={2} value={form.reason} onChange={(e) => set("reason", e.target.value)} /></label>
    </div>
    <button className="primary-button" disabled={!canUpload || busy || !form.title.trim() || !form.effective_from || !form.actor.trim() || !form.reason.trim() || (inputMode === "file" ? !file : !text.trim())} onClick={() => void upload()}>{busy ? "正在收录与解析…" : "收录并解析条款"}</button>
    <p className="research-help">生产适用资料仍需权限与发布审核；填写权威级别不等于系统替来源背书。扫描PDF若无可提取文字会标记待识别。来源链接仅保存，不自动访问外站。</p>
  </Panel>;
}
