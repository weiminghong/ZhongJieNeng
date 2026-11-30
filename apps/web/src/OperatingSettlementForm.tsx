import BoundedSelect from "./BoundedSelect";
import { useState } from 'react';
import { Panel } from './components';
import { businessText } from './presentation';
import { operatingComponents,type OperatingSummary } from './operatingTypes';
export default function OperatingSettlementForm({profile,records,start,end,busy,calculate,reconcile,startWorkflow}:{profile:OperatingSummary;records:OperatingSummary[];start:string;end:string;busy:boolean;calculate:(body:any)=>void;reconcile:(calculation:string,bill:string)=>void;startWorkflow:(body:any,bill:string)=>void}){
 const [data,setData]=useState<string[]>([]);const [rules,setRules]=useState<string[]>([]);const [tax,setTax]=useState('');const [scopes,setScopes]=useState<Record<string,string>>(()=>Object.fromEntries(Object.keys(operatingComponents).map(k=>[k,'unknown'])));const [basis,setBasis]=useState<Record<string,string>>({});const [calc,setCalc]=useState('');const [bill,setBill]=useState('');
 const active=records.filter(r=>['checked','approved','completed'].includes(r.state));
 const inputs=active.filter(r=>['contract','right','right_use','clearing','meter','reference','assessment','receipt','submission'].includes(r.kind));const ruleRecords=active.filter(r=>r.kind==='rule'&&r.state==='approved');
 function add(value:string,set:(v:string[])=>void,current:string[]){if(value&&!current.includes(value))set([...current,value]);}
 return <>
 <Panel title="按选定版本形成分项核算" subtitle="全部来源、规则与适用性明确绑定。缺项会生成待补清单，不能以零填充完整收益。">
 <div className="research-filters"><label>添加已核对业务输入<BoundedSelect value="" onChange={e=>add(e.target.value,setData,data)}><option value="">选择出清、计量、合同、权益或参考价</option>{inputs.map(r=><option key={r.id} value={r.id}>{r.kind_name} · {businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label><label>添加已审核规则<BoundedSelect value="" onChange={e=>add(e.target.value,setRules,rules)}><option value="">选择原文规则版本</option>{ruleRecords.map(r=><option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label><label>本次税价口径<select value={tax} onChange={e=>setTax(e.target.value)}><option value="">请选择</option><option value="inclusive">含税</option><option value="exclusive">不含税</option></select></label></div>
 {[['已选业务输入',data,setData],['已选规则',rules,setRules]].map(([label,ids,setter])=><div key={String(label)}><h3>{String(label)}</h3><ul>{(ids as string[]).map(id=><li key={id}>{businessText(records.find(r=>r.id===id)?.name||'保存记录')}<button onClick={()=>((setter as (v:string[])=>void)((ids as string[]).filter(x=>x!==id)))}>移除</button></li>)}</ul></div>)}
 <div className="business-form-grid">{Object.entries(operatingComponents).map(([key,name])=><div key={key}><label>{name}适用情况<select value={scopes[key]} onChange={e=>setScopes(v=>({...v,[key]:e.target.value}))}><option value="unknown">尚未核对</option><option value="applicable">本期适用，需要对应来源</option><option value="not_applicable">有依据确认不适用</option></select></label><label>{name}适用判断依据<input value={basis[key]||''} onChange={e=>setBasis(v=>({...v,[key]:e.target.value}))}/></label></div>)}</div>
 <p className="research-help">计量、节点、税价、时段、合同/机制资格及精度协议会在工具中再次核对。某些权益互斥分配或费用公式未核准时，明确列为阻断，不套旧研究参数。</p>
 <button className="primary-button" disabled={busy||!tax||!start||!end} onClick={()=>calculate({profile_id:profile.id,period_start:start,period_end:end,data_ids:data,rule_ids:rules,scopes,scope_basis:basis,tax_basis:tax})}>生成分项结果与待补清单</button><button disabled={busy||!tax||!start||!end} onClick={()=>startWorkflow({profile_id:profile.id,period_start:start,period_end:end,data_ids:data,rule_ids:rules,scopes,scope_basis:basis,tax_basis:tax},bill)}>由任务助手核算并接续账单对照</button>
 </Panel>
 <Panel title="与独立官方账单逐项对账" subtitle="比较已保存核算和账单；匹配不等于公式已独立复算或正式业务已确认。">
 <div className="research-filters"><label>保存的分项核算<BoundedSelect value={calc} onChange={e=>setCalc(e.target.value)}><option value="">请选择</option>{records.filter(r=>r.kind==='calculation').map(r=><option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label><label>已核对官方账单<BoundedSelect value={bill} onChange={e=>setBill(e.target.value)}><option value="">请选择</option>{active.filter(r=>r.kind==='bill').map(r=><option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label><button disabled={busy||!calc||!bill} onClick={()=>reconcile(calc,bill)}>保存逐项对账与差异</button></div>
 </Panel></>;
}
