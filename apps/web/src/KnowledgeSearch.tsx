import { useState } from "react";
import { useResource } from "./api";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import { authorityName, citationName, environmentName, knowledgeQuery, type KnowledgeClause, type KnowledgeScope } from "./knowledgeTypes";

type SearchResult = { hits: KnowledgeClause[]; conflicts: { title?: string; titles?: string[]; notice?: string; reason?: string; message?: string; description?: string }[]; status: string; historical_reconstruction?: boolean; semantic?: { configured: boolean; status?: string; indexed_chunks?: number }; notice: string };
export default function KnowledgeSearch({ scope, revision, choose, draftRule }: { scope: KnowledgeScope; revision: number; choose: (clause: KnowledgeClause) => void; draftRule: (clause: KnowledgeClause) => void }) {
  const [question, setQuestion] = useState("");
  const [query, setQuery] = useState("");
  const params = knowledgeQuery(scope); if (query) params.set("q", query);
  const result = useResource<SearchResult>(query ? "/api/v1/knowledge/search?" + params : null, revision);
  const data = result.data;
  return <Panel title="第三步 · 查询可引用依据" subtitle="按适用日期、知识可用时点、地区、市场和环境查找；冲突与证据不足单独列出。">
    <div className="knowledge-query-form"><label>业务问题<input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="例如：申报费用和偏差处理依据是什么" onKeyDown={(e) => { if (e.key === "Enter" && question.trim()) setQuery(question.trim()); }} /></label><button className="primary-button" disabled={!question.trim() || result.refreshing} onClick={() => setQuery(question.trim())}>查询依据</button></div>
    <Status loading={result.loading} error={result.error} />
    {!query && <p className="research-empty">输入业务问题后查询。结果只引用当前适用范围与权限内的已发布条款。</p>}
    {data && <>
      <p className="research-help">{businessText(data.notice)}</p>
      {data.historical_reconstruction && <p className="knowledge-warning">事后重构：这些依据在业务日之后收录，只能用于当前研究解释，不能声称当日已经获知。</p>}
      <p className="research-help">{data.semantic?.configured ? data.semantic.status === "ready" && (data.semantic.indexed_chunks || 0) > 0 ? "当前有可用语义索引；引用仍需核对原文与适用范围。" : "存在语义检索配置，索引与执行状态仍待核对；可用全文检索结果单独保留。" : "语义检索未配置，当前按已有词项和结构检索，不宣称使用向量语义效果。"}</p>
      {data.status === "insufficient_evidence" && <p className="knowledge-warning" role="status">当前证据不足。请核对适用日期、资料发布状态或补充可信来源；不能据此生成确定规则。</p>}
      {(data.status === "conflict" || !!data.conflicts.length) && <div className="knowledge-warning" role="status"><h3>存在需要复核的条款冲突</h3>{data.conflicts.map((c, i) => <p key={i}>{businessText(c.title || c.titles?.join(" 与 ") || "适用依据冲突")}：{businessText(c.notice || c.reason || c.message || c.description || "请核对以下引用的版本和适用条件。")}</p>)}</div>}
      {!result.loading && !result.error && !data.hits.length && <p className="research-empty">当前范围没有找到可引用条款。</p>}
      {data.hits.map((hit) => <article className="knowledge-citation" key={hit.clause_id || hit.id}><h3>{businessText(hit.title)}</h3><p className="knowledge-source-line">{authorityName(hit.authority)} · {environmentName(hit.environment)} · {businessText(citationName(hit.citation))}</p><p className="knowledge-original">{hit.text}</p><div className="research-filters"><button onClick={() => choose(hit)}>核对该条款原文与版本</button><button disabled={data.status === "conflict"} onClick={() => draftRule(hit)}>据此起草研究规则</button></div></article>)}
    </>}
  </Panel>;
}
