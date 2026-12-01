import BoundedSelect from "./BoundedSelect";
import ResearchParameterFields from "./ResearchParameterFields";
import { businessText } from "./presentation";
import type { BusinessPrediction, PlanParametersDraft } from "./businessTypes";

export const defaultPlanParameters: PlanParametersDraft = { mode: "manual", negative_power_handling: "", bid_ratio: '', fee_yuan_mwh: '', min_ratio: '', max_ratio: '', spread_threshold: '', ratio_step: '', max_bid_mwh: null };
export function parametersReady(p:PlanParametersDraft){const fields=[p.bid_ratio,p.fee_yuan_mwh,p.min_ratio,p.max_ratio,...(p.mode==='spread_rule'?[p.spread_threshold,p.ratio_step]:[])];return ['keep','clip_zero'].includes(p.negative_power_handling||'')&&fields.every(v=>typeof v==='number'&&Number.isFinite(v))&&Number(p.min_ratio)>=0&&Number(p.fee_yuan_mwh)>=0&&Number(p.max_ratio)<=1.5&&Number(p.min_ratio)<=Number(p.bid_ratio)&&Number(p.bid_ratio)<=Number(p.max_ratio)&&(p.max_bid_mwh===null||Number.isFinite(p.max_bid_mwh)&&p.max_bid_mwh>=0)&&(p.mode!=='spread_rule'||Number(p.spread_threshold)>=0&&Number(p.ratio_step)>=0&&Number(p.ratio_step)<=1.5);}
export function parameterPayload(p:PlanParametersDraft){if(!parametersReady(p))throw new Error('请逐项填写研究申报系数、费用与上下限；价差方式还须填写阈值和步长。');return Object.fromEntries(Object.entries(p).filter(([,v])=>v!==''));}
export default function BusinessPlanForm({ predictions, record, setRecord, parameters: p, setParameters, priceRecords, setPriceRecords, feeLocked = false }: {
  predictions: BusinessPrediction[]; record: string; setRecord: (record: string) => void;
  parameters: PlanParametersDraft; setParameters: (parameters: PlanParametersDraft) => void;
  priceRecords: Record<string, string>; setPriceRecords: (records: Record<string, string>) => void;
  feeLocked?: boolean;
}) {
  const prices = [
    { key: "da_record_id", task: "da_price_reference", name: "日前价格预测" },
    { key: "rt_record_id", task: "rt_price_day_ahead_reference", name: "实时价格预测" },
    { key: "spread_record_id", task: "prebid_spread_reference", name: "申报前价差预测" },
  ];
  const bound = predictions.find((r) => r.record_id === record);
  const compatible = predictions.filter((r) => bound && r.input_source_hash === bound.input_source_hash && r.cutoff_at === bound.cutoff_at && r.information_budget === bound.information_budget);
  return <div className="business-form-grid">
    <label className="business-form-wide">绑定的光伏日前预测<BoundedSelect aria-label="方案绑定的光伏日前预测" value={record} onChange={(e) => setRecord(e.target.value)}><option value="">请选择已保存的预测</option>{predictions.filter((r) => r.task === "pv_day_ahead_reference").map((r) => <option key={r.id} value={r.record_id}>{businessText(r.name)}</option>)}</BoundedSelect></label>
    <ResearchParameterFields value={p} change={setParameters} feeLocked={feeLocked}/>
    {prices.map((field) => <label key={field.key}>{field.name}<BoundedSelect value={priceRecords[field.key] || ""} onChange={(e) => setPriceRecords({ ...priceRecords, [field.key]: e.target.value })}><option value="">暂不绑定</option>{compatible.filter((r) => r.task === field.task).map((r) => <option key={r.id} value={r.record_id}>{businessText(r.name)}</option>)}</BoundedSelect>{bound && !compatible.some((r) => r.task === field.task) && <small className="research-help">缺少与所选光伏预测同来源版本、同决策时点、同输入条件的保存预测。</small>}</label>)}
    <p className="research-help business-form-wide">价格预测最多绑定两类，用于形成预计净额；实际价格只在实绩结算时使用。所有参数随方案版本保存，已有方案不会被覆盖。</p>
  </div>;
}
