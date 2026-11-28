export type RuleExampleDraft = { name: string; hour: string; bid: string; da: string; actual: string[]; rt: string[]; expectedValue: string };
export const emptyRuleExample: RuleExampleDraft = { name: "人工核对示例", hour: "12", bid: "", da: "", actual: ["", "", "", ""], rt: ["", "", "", ""], expectedValue: "" };
export function ruleExamplePayload(example: RuleExampleDraft) {
  const values = [example.hour, example.bid, example.da, ...example.actual, ...example.rt, example.expectedValue];
  if (values.some((v) => !v.trim() || !Number.isFinite(Number(v)))) throw new Error("请完整填写测试小时的申报量、四个15分钟时段实绩及价格，并给出人工核对的预期净额。");
  return { name: example.name.trim(), input: { hours: [{ hour: Number(example.hour), bid_mwh: Number(example.bid), actual_mw: example.actual.map(Number), da_price: Number(example.da), rt_prices: example.rt.map(Number) }] }, expected: { value: Number(example.expectedValue) } };
}
export default function RuleExampleForm({ value: v, change }: { value: RuleExampleDraft; change: (value: RuleExampleDraft) => void }) {
  return <div className="business-form-grid">
    <label>测试名称<input value={v.name} onChange={(e) => change({ ...v, name: e.target.value })} /></label><label>测试小时<input type="number" min={0} max={23} value={v.hour} onChange={(e) => change({ ...v, hour: e.target.value })} /></label><label>申报电量 / MWh<input type="number" value={v.bid} onChange={(e) => change({ ...v, bid: e.target.value })} /></label><label>日前价格 / 元/MWh<input type="number" value={v.da} onChange={(e) => change({ ...v, da: e.target.value })} /></label>
    {[0, 1, 2, 3].map((i) => <label key={`a${i}`}>第{i + 1}个15分钟时段实际功率 / MW<input type="number" value={v.actual[i]} onChange={(e) => change({ ...v, actual: v.actual.map((x, j) => i === j ? e.target.value : x) })} /></label>)}
    {[0, 1, 2, 3].map((i) => <label key={`p${i}`}>第{i + 1}个15分钟时段实时价格 / 元/MWh<input type="number" value={v.rt[i]} onChange={(e) => change({ ...v, rt: v.rt.map((x, j) => i === j ? e.target.value : x) })} /></label>)}
    <label>人工核对的预期净额 / 元<input type="number" value={v.expectedValue} onChange={(e) => change({ ...v, expectedValue: e.target.value })} /></label>
    <p className="research-help business-form-wide">测试输入和预期值由操作者声明。系统会实际执行白名单公式并比较，不能用“已保存”代替“测试通过”。</p>
  </div>;
}
