import BusinessTable from "./BusinessTable";
import { fmt, stamp } from "./api";
import { Panel } from "./components";
import { businessText } from "./presentation";
import type { RuleTest } from "./ruleTypes";
const metricName = (s: string) => ({ value: "规则净额", reference: "全实时参考", delta: "参考差额", fee: "费用", penalty: "考核扣减", bid_mwh: "申报电量", actual_mwh: "实际电量", settled_hours: "完整结算小时" })[s] || "业务指标";
export default function RuleTestResults({ tests }: { tests: RuleTest[] }) {
  return <Panel title="保存的实际测试结果">{tests.map((t, i) => <article className="unified-review-history" key={i}><h3>{t.passed ? "测试通过" : "测试未通过"} · {t.examples_passed}/{t.examples_total} 个样例</h3>{t.created_at && <small>{stamp(t.created_at)}</small>}{t.examples?.map((e, j) => <section className="knowledge-citation" key={j}><h3>{businessText(e.name)} · {e.passed ? "通过" : "未通过"}</h3>{e.reason && <p>{businessText(e.reason)}</p>}{!!e.comparisons?.length && <div className="table-wrap"><BusinessTable><thead><tr><th>核对指标</th><th>声明预期值</th><th>实际执行值</th><th>测试结果</th></tr></thead><tbody>{e.comparisons.map((c, k) => <tr key={k}><td>{metricName(c.metric)}</td><td>{fmt(c.expected, 4)}</td><td>{fmt(c.actual, 4)}</td><td>{c.passed ? "通过" : "未通过"}</td></tr>)}</tbody></BusinessTable></div>}</section>)}</article>)}</Panel>;
}
