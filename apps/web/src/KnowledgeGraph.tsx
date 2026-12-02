import BusinessTable from "./BusinessTable";
import BusinessSelect from "./BusinessSelect";
import { useState } from "react";
import Chart, { color } from "./Chart";
import { stamp, useResource } from "./api";
import { Panel, Status } from "./components";
import { businessText } from "./presentation";
import { authorityName, citationName, environmentName, knowledgeQuery, type KnowledgeCitation, type KnowledgeScope } from "./knowledgeTypes";
import type { Theme } from "./types";

type Node = { id: string; name: string; type: string; authority?: string; environment?: string; visibility?: string };
type Edge = { id: string; source: string; target: string; relation: string; name: string; status: string; evidence?: { title?: string; text?: string; reason?: string; citation?: KnowledgeCitation; known_at?: string; actor?: string } };
const kindName = (s: string) => ({ analysis:"保存分析",claim:"分析结论",evidence:"业务证据",evidence_claim:"分析结论",evidence_data:"数据证据",evidence_calculation:"计算证据",evidence_clause:"原文引用",evidence_case:"复核案例",dataset:"冻结数据集",source_revision:"归档数据版本",observation_match:"配对观测",document: "资料", version: "资料版本", document_version: "资料版本", clause: "原文条款", rule: "业务规则", rule_bundle: "规则版本", plan: "申报方案", business_plan: "申报方案", settlement: "实绩结算", business_settlement: "实绩结算", task: "助手任务", task_run: "助手任务", case: "业务案例", model: "预测模型", prediction: "保存预测", region: "适用地区", market: "适用市场", organization: "发布机构", agent_business_task: "助手任务", agent_business_report: "业务报告", business_review_issue: "偏差处理事项" })[s] || "关联业务";
const primaryKinds = new Set(['analysis','model','prediction','dataset','source_revision','document','version','document_version','business_plan','business_settlement','plan','settlement']);
const nodeColor = (kind: string) => kind === 'evidence_claim' || kind === 'claim' ? 'data' : kind === 'evidence_calculation' || kind.includes('rule') ? 'warning' : kind === 'clause' || kind === 'evidence_clause' ? 'success' : kind === 'evidence_data' || kind === 'evidence_case' ? 'on-surface-variant' : 'primary';
export default function KnowledgeGraph({ scope, version, object, revision, theme, selectClause }: { scope: KnowledgeScope; version?: string; object?: string; revision: number; theme: Theme; selectClause: (id: string) => void }) {
  const params = knowledgeQuery(scope); if (version) params.set("version_id", version); if (object) params.set("object_id", object);
  const result = useResource<{ nodes: Node[]; edges: Edge[]; notice: string }>("/api/v1/knowledge/graph?" + params, revision);
  const [selected, setSelected] = useState("");
  const nodes = result.data?.nodes.filter((n) => !scope.environment || !n.environment || n.environment === scope.environment) || [];
  const included = new Set(nodes.map((n) => n.id));
  const data = result.data ? { ...result.data, nodes, edges: result.data.edges.filter((e) => included.has(e.source) && included.has(e.target)) } : null;
  const node = data?.nodes.find((n) => n.id === selected);
  const edges = data?.edges.filter((e) => !node || e.source === node.id || e.target === node.id) || [];
  const nodeName = (id: string) => data?.nodes.find((n) => n.id === id)?.name || "范围外关联对象";
  return <>
    <Panel title="业务知识图谱" subtitle="拖动节点、缩放画布，点击节点查看真实关系；图谱关系来自保存的资料与业务记录。">
      <Status loading={result.loading} error={result.error} />
      <p className="knowledge-source-line">分析 → 结论 → 证据 → 原文或数据。默认显示主要对象名称；悬停或选中节点查看具体结论与证据。</p>
      {data && <p className="research-help">{businessText(data.notice)} · {data.nodes.length} 个对象 · {data.edges.length} 条关系</p>}
      {data?.nodes.length ? <Chart theme={theme} label="可交互的政策条款、规则和业务对象关系图" onNode={(index) => setSelected(data.nodes[index]?.id || "")} option={() => ({ animation: false, tooltip: { trigger: "item", renderMode: "richText", formatter: (p) => !Array.isArray(p) ? String(p.name || "业务关系") : "" }, series: [{ type: "graph", layout: "force", roam: true, draggable: true, labelLayout: { hideOverlap: true }, force: { repulsion: 190, edgeLength: 110, layoutAnimation: false }, data: data.nodes.map((n) => ({ id: n.id, name: businessText(n.name), symbolSize: n.type === "clause" ? 30 : 40, itemStyle: { color: color(nodeColor(n.type)) }, label: { show: primaryKinds.has(n.type) || n.id === selected, formatter: businessText(n.name).length > 20 ? businessText(n.name).slice(0, 20) + "…" : businessText(n.name), position: "bottom", color: color("on-surface"), fontSize: 11 } })), links: data.edges.map((e) => ({ source: e.source, target: e.target, name: businessText(e.name || "业务关联"), lineStyle: { color: color(e.status === "conflict" ? "error" : "outline") } })), emphasis: { focus: "adjacency", label: { show: true } }, edgeSymbol: ["none", "arrow"], edgeSymbolSize: 7 }] })} /> : !result.loading && !result.error && <p className="research-empty">当前适用范围没有可展示关系。先收录并审核资料，或选择已有业务对象后查看。</p>}
      <div className="research-filters"><label>键盘选择图谱对象<BusinessSelect value={selected} onChange={(e) => setSelected(e.target.value)}><option value="">全部关系</option>{data?.nodes.map((n) => <option key={n.id} value={n.id}>{kindName(n.type)} · {businessText(n.name)}</option>)}</BusinessSelect></label></div>
    </Panel>
    {node && <Panel title="所选对象与关系证据"><h3>{businessText(node.name)}</h3><p>{[kindName(node.type),node.authority?authorityName(node.authority):null,node.environment?environmentName(node.environment):null].filter(Boolean).join(" · ")}</p>{node.type === "clause" && <button onClick={() => selectClause(node.id)}>核对条款原文</button>}</Panel>}
    {!!edges.length && <Panel title={node ? "所选对象的关联记录" : "关联记录"}><div className="table-wrap"><BusinessTable><thead><tr><th>起点</th><th>业务关系</th><th>终点</th><th>核对依据</th></tr></thead><tbody>{edges.map((e) => <tr key={e.id}><td>{businessText(nodeName(e.source))}</td><td>{businessText(e.name || "业务关联")}</td><td>{businessText(nodeName(e.target))}</td><td>{businessText(e.evidence?.text || e.evidence?.reason || e.evidence?.title || (e.evidence?.citation ? citationName(e.evidence.citation) : "保存对象的原生关联"))}{e.evidence?.known_at && <p className="knowledge-source-line">记录时间 {stamp(e.evidence.known_at)}{e.evidence.actor ? " · " + businessText(e.evidence.actor) : ""}</p>}</td></tr>)}</tbody></BusinessTable></div></Panel>}
  </>;
}
