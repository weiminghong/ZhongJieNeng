import { fmt } from "./api";
import { Panel } from "./components";
import { businessText } from "./presentation";
import { citationName, type KnowledgeClause } from "./knowledgeTypes";
import type { RuleDetail } from "./ruleTypes";
export default function BusinessRuleEvidence({ rule, evidence }: { rule?: RuleDetail | null; evidence?: KnowledgeClause[] }) {
  return <Panel title="研究规则快照与来源">{rule ? <><h3>{businessText(rule.name)} · 第{rule.version}版</h3><p className="research-help">规则按保存快照核算，后续变更不会改写本次结果。用途：{rule.usage === "synthetic_only" ? "合成演示" : "历史研究"}；下列费用、容许量及扣减是研究口径，不是浙江官方费率。</p><dl className="unified-source-facts"><div><dt>研究单位费用</dt><dd>{fmt(rule.parameters.fee_yuan_mwh, 2)} 元/MWh</dd></div><div><dt>研究偏差容许量</dt><dd>{fmt(rule.parameters.deviation_tolerance_mwh, 3)} MWh</dd></div><div><dt>研究超限参考扣减</dt><dd>{fmt(rule.parameters.penalty_yuan_mwh, 2)} 元/MWh</dd></div></dl>{(evidence?.length ? evidence : [rule.clause]).map((c, i) => <article className="knowledge-citation" key={i}><h3>{businessText(citationName(c.citation))}</h3><p className="knowledge-original">{c.text}</p></article>)}</> : <p className="research-help">历史方案使用内置研究公式与保存参数，没有适用的官方费用、真实计量及账单依据，不能作为正式结算。</p>}</Panel>;
}
