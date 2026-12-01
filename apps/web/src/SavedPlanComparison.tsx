import {useState} from 'react';
import BoundedSelect from './BoundedSelect';
import BusinessTable from './BusinessTable';
import {Panel,Status} from './components';
import {fmt,useResource} from './api';
import {businessText} from './presentation';
import type {BusinessPlan} from './businessTypes';
type Comparison={comparable:boolean;reasons:string[];matched_hours:number;delta:number|null;notice:string;hours:{hour:number;time:string;left:number|null;right:number|null;delta:number|null;left_mwh:number|null;right_mwh:number|null}[]};
export default function SavedPlanComparison({plan,plans}:{plan:BusinessPlan;plans:BusinessPlan[]}){
 const [other,setOther]=useState('');const choices=plans.filter(p=>p.id!==plan.id);
 const result=useResource<Comparison>(other?'/api/v1/business/plan-comparison?'+new URLSearchParams({source_key:plan.source_key,trading_date:plan.date,plan_id:plan.id,comparison_id:other}):null);
 return <Panel title="比较两个已保存方案" subtitle="先核对预测和计算口径一致，再看假设改变后的预计差异。"><label>对照方案<BoundedSelect aria-label="方案比较对象" value={other} onChange={e=>setOther(e.target.value)}><option value="">请选择对照方案</option>{choices.map(p=><option key={p.id} value={p.id}>{businessText(p.name)} · 第{p.version}版 · {p.usage_assessment?.legacy_affected?'假设待确认':'已声明研究假设'}</option>)}</BoundedSelect></label>{!choices.length&&<p className="research-empty">当前日期尚无其他方案。可带入当前参数，调整并明确确认假设后保存派生版本。</p>}<Status loading={result.loading} error={result.error}/>{result.data&&<>{!result.data.comparable?<div className="research-qualification"><strong>当前两份方案不能直接比较</strong><ul>{result.data.reasons.map(reason=><li key={reason}>{reason}</li>)}</ul></div>:<><div className="source-measures"><div><span>共同可计算小时</span><strong>{result.data.matched_hours}<small> / 24</small></strong></div><div><span>对照减当前的预计差额 / 元</span><strong>{fmt(result.data.delta,2)}</strong></div></div><div className="table-wrap"><BusinessTable><thead><tr><th>小时</th><th>当前方案量 / MWh</th><th>对照方案量 / MWh</th><th>当前预计 / 元</th><th>对照预计 / 元</th><th>差额 / 元</th></tr></thead><tbody>{result.data.hours.map(h=><tr key={h.hour}><td>{h.time}</td><td>{fmt(h.left_mwh,3)}</td><td>{fmt(h.right_mwh,3)}</td><td>{fmt(h.left,2)}</td><td>{fmt(h.right,2)}</td><td>{fmt(h.delta,2)}</td></tr>)}</tbody></BusinessTable></div></>}<p className="research-help">{result.data.notice}</p></>}</Panel>;
}
