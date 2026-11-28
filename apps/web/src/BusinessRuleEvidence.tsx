import { fmt } from "./api";
import { Panel } from "./components";
import { businessText } from "./presentation";
import { citationName, type KnowledgeClause } from "./knowledgeTypes";
import type { RuleDetail } from "./ruleTypes";
export default function BusinessRuleEvidence({ rule, evidence }: { rule?: RuleDetail | null; evidence?: KnowledgeClause[] }) {
  return <Panel title="保存的规则与原文依据">{rule ? <><h3>{businessText(rule.name)} · 第{rule.version}版</h3><p className="research-help">规则按保存快照核算，后续规则变更不会改写这次结果。用途：{rule.usage === "synthetic_only" ? "合成演示" : "历史研究"}。</p><dl className="unified-source-facts"><div><dt>单位费用</dt><dd>{fmt(rule.parameters.fee_yuan_mwh, 2)} 元/MWh</dd></div><div><dt>偏差容许量</dt><dd>{fmt(rule.parameters.deviation_tolerance_mwh, 3)} MWh</dd></div><div><dt>超限参考扣减</dt><dd>{fmt(rule.parameters.penalty_yuan_mwh, 2)} 元/MWh</dd></div></dl>{(evidence?.length ? evidence : [rule.clause]).map((c, i) => <article className="knowledge-citation" key={i}><h3>{businessText(citationName(c.citation))}</h3><p className="knowledge-original">{c.text}</p></article>)}</> : <p className="research-help">这个历史方案没有绑定已审核规则包，沿用保存时的研究公式与费用参数，不代表正式政策规则。</p>}</Panel>;
}
