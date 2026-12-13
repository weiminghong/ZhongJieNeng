import {useEffect,useRef,useState} from 'react';
import {operationKey,request} from './api';
import EnergyDialog from './EnergyDialog';
import BusinessSelect from './BusinessSelect';
import {Pages} from './EnergyDetail';
import type {EPlan} from './energyTypes';
import type {PlanBusinessState} from './EnergyPlanBusinessFields';
import './styles/energy-business-calculation.css';
import EnergyFeeItems,{type FeeItem} from './EnergyFeeItems';
import EnergyAmountPolicy,{type AmountPolicy} from './EnergyAmountPolicy';

export type BusinessCalculation={rounded_amounts?:{policy:{decimals:number;mode:string;scope:string;basis:string};totals:{gross:string|null;cost:string|null;net_reference:string|null};residual:string|null};currency?:string;scope?:{kind:string;starts:string[]};id:string;created_at:string;business_draft_id:string;phase:string;observed_until:string|null;reason:string;
 totals:{gross:number|null;cost:number|null;net_reference:number|null;covered:number;expected:number;comparison_count:number;complete:boolean;comparisons:{name:string;gross:number|null}[]};
 rows:{start:string;end:string;inputs:{quantity:number|null;target_quantity:number|null};outputs:{deviation_exposure?:{amount:number;quantity:number;spread:number}|null;day_ahead:number|null;real_time_difference:number|null;contract_difference:number|null;green_attribute?:number|null;green_applicability?:string;gross:number|null;missing:string[]}}[]};
const value=(v:number|null|undefined)=>v==null?'缺项':v.toLocaleString('zh-CN',{maximumFractionDigits:2,maximumSignificantDigits:6});
const phases:Record<string,string>={expected:'方案预估',observed:'已揭示研究核对',execution:'执行原件核对'};
export default function EnergyBusinessCalculation({plan,business,changed}:{plan:EPlan;business:PlanBusinessState|null;changed:()=>void}){
 const [open,setOpen]=useState(false),[phase,setPhase]=useState('expected'),[program,setProgram]=useState(''),[fee,setFee]=useState(''),[fixed,setFixed]=useState(''),[reason,setReason]=useState(''),[receipt,setReceipt]=useState<BusinessCalculation|null>(business?.calculation||null),[page,setPage]=useState(0),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [editing,setEditing]=useState(false),[intent,setIntent]=useState('current');
 const [feeItems,setFeeItems]=useState<FeeItem[]>([]),[allocation,setAllocation]=useState(''),[rounding,setRounding]=useState<AmountPolicy|null>(null);
 const live=useRef(true),working=useRef(false),attempt=useRef<{signature:string;key:string}|null>(null);
 useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 useEffect(()=>{if(!receipt&&business?.calculation)setReceipt(business.calculation);},[business?.calculation?.id]);
 const currencyName=receipt?.currency==='CNY'?'人民币':'美元';
 const inputCurrencyName=business?.draft?.body.quote_currency==='CNY'?'人民币':'美元';
 const draft=business?.draft,current=receipt&&draft&&!!receipt.scope&&receipt.business_draft_id===draft.id;
 async function run(){
  if(working.current||!draft)return;
  const payload={business_draft_id:draft.id,program,phase,intent,...(phase==='expected'?{}:{observed_until:plan.simulation?.current_business_time||plan.coverage_end}),
   fee_per_mwh:feeItems.length||fee.trim()===''?null:Number(fee),fixed_fee:feeItems.length||fixed.trim()===''?null:Number(fixed),fixed_fee_allocation:allocation,...(feeItems.length?{fee_items:feeItems.map(({inclusion,tax_mode,tax_rate,...r})=>({...r,rate:r.rate.trim()?Number(r.rate):null,...(inclusion?{inclusion}:{}),...(tax_mode?{tax_mode}:{}),...(['tax_included','tax_excluded'].includes(tax_mode||'')?{tax_rate:tax_rate?.trim()?Number(tax_rate):null}:{})}))}:{}),...(rounding?{rounding:{...rounding,decimals:rounding.decimals.trim()?Number(rounding.decimals):null}}:{}),reason};
  if([payload.fee_per_mwh,payload.fixed_fee].some(v=>v!==null&&(!Number.isFinite(v)||v<0))){setError('费用请留空或填明确非负数值。');return;}
  const signature=JSON.stringify(payload);if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};
  working.current=true;setBusy(true);setError('');
  try{const saved=await request<BusinessCalculation>('/api/v1/energy/plans/'+plan.id+'/business/calculations',{key:attempt.current.key,payload});if(live.current){setReceipt(saved);setEditing(false);setPage(0);attempt.current=null;changed();}}
  catch(e){if(live.current)setError((e as Error).message);}finally{working.current=false;if(live.current)setBusy(false);}
 }
 return <section className="business-calculation-entry"><span>经营核算 <small>{current?phases[receipt.phase]+' · '+receipt.totals.covered+'/'+receipt.totals.expected+' 个完整区间':'按所选合同与申报草案计算'}</small></span><button type="button" disabled={!business} onClick={()=>setOpen(true)}>{current?'查看核算回执':'量价与合同核算'}</button>
 {open&&<EnergyDialog wide title="量价与合同核算" description={plan.day+' · 量价第'+plan.version+'版'} close={()=>{if(!busy)setOpen(false);}}><div className="business-calculation-reader">
  <p className="energy-status">研究核算 · 正式规则与经营原件待接入</p>
  {!draft?<p>先在“合同与申报”保存业务对象及分时电量。可直接从所选方案采用值取数。</p>:<>
   <p>{draft.body.object_name} · 业务第{draft.revision}版 · 数值直接读取本版，不重复填写模型结果。</p>
   {business?.can_write&&receipt&&<button type="button" onClick={()=>setEditing(v=>!v)}>{editing?"返回保存回执":"设置新的核算参数"}</button>}
   {business?.can_write&&(editing||!receipt)&&<form onSubmit={e=>{e.preventDefault();void run();}} className="business-calculation-form">
    <label>核算用途<select aria-label="核算保存用途" value={intent} disabled={busy} onChange={e=>setIntent(e.target.value)}><option value="current">本版业务核算</option><option value="candidate">独立比较候选</option></select></label><label>核算环节<BusinessSelect aria-label="经营核算环节" value={phase} disabled={busy} onChange={e=>setPhase(e.target.value)}>{Object.entries(phases).map(([k,v])=><option value={k} key={k}>{v}</option>)}</BusinessSelect></label>
    <label>计算依据<select aria-label="研究核算程序" value={program} disabled={busy} onChange={e=>setProgram(e.target.value)}><option value="">请选择计算依据</option><option value="two_settlement_scoped_terms_v6">按采用范围＋固定持仓＋合同及属性条款＋费用分项（研究第6版）</option></select></label>
    <label>单位费用 · {inputCurrencyName}/MWh<input type="number" step="any" min="0" aria-label="研究单位费用" value={fee} disabled={busy} onChange={e=>setFee(e.target.value)} placeholder="留空不计算净额"/></label>
    <label>固定费分配<select aria-label="固定费用分配方式" value={allocation} disabled={busy||!!feeItems.length} onChange={e=>setAllocation(e.target.value)}><option value="">请选择</option><option value="by_energy">按本次目标电量</option><option value="equal_intervals">按本次所选区间等额</option></select></label><label>本次固定费用 · {inputCurrencyName}<input type="number" step="any" min="0" aria-label="研究固定费用" value={fixed} disabled={busy} onChange={e=>setFixed(e.target.value)} placeholder="无费用时须明确填0"/></label>
    <label className="business-calculation-reason">假设与用途<input aria-label="经营核算假设与用途" value={reason} maxLength={1200} disabled={busy} onChange={e=>setReason(e.target.value)}/></label>
    <button className="primary-button" type="submit" disabled={busy||!program||reason.trim().length<3}>{busy?'正在核算…':'按固定版本计算并保存'}</button>
   </form>}
   {business?.can_write&&(editing||!receipt)&&<EnergyFeeItems items={feeItems} set={items=>{setFeeItems(items);if(items.length){setFee("");setFixed("");}}} busy={busy}/>}
   {business?.can_write&&(editing||!receipt)&&<EnergyAmountPolicy value={rounding} set={setRounding} busy={busy}/>}
   {error&&<p role="alert" className="energy-error">{error}</p>}
   {receipt&&<section aria-label="保存的经营核算回执"><header><h3>{phases[receipt.phase]}</h3><span>保存 {receipt.created_at.slice(0,16).replace('T',' ')} UTC{!current?' · 历史业务版本':''}</span></header>
    <p>核算范围：{receipt.scope?({draft:"草案所选区间",effective:"本版当前实际生效区间"}[receipt.scope.kind]||"保存区间"):"历史核算口径"} · {receipt.rows.length} 个时段</p><dl className="business-calculation-totals">{[['研究毛额',receipt.totals.gross],['明确费用',receipt.totals.cost],['扣除已填费用后参考',receipt.totals.net_reference]].map(([name,n])=><div key={String(name)}><dt>{name}</dt><dd>{value(n as number|null)}<small>{currencyName}</small></dd></div>)}</dl>
    {receipt.rounded_amounts&&<div className="business-calculation-comparison"><p>金额按{({row:'每个时段',day:'UTC日',period:'本次整期'} as Record<string,string>)[receipt.rounded_amounts.policy.scope]}、{receipt.rounded_amounts.policy.decimals}位小数{receipt.rounded_amounts.policy.mode==='half_up'?'四舍五入':'五成双'}核对。</p><p>舍入毛额 {receipt.rounded_amounts.totals.gross??'缺项'} · 费用 {receipt.rounded_amounts.totals.cost??'缺项'} · 扣费参考 {receipt.rounded_amounts.totals.net_reference??'缺项'} {currencyName}</p><p>{receipt.rounded_amounts.policy.basis}</p></div>}
    <p>完整区间 {receipt.totals.covered}/{receipt.totals.expected}{!receipt.totals.complete?'，部分合计不能当作全范围金额。':'。'} 费用缺项时只显示毛额，正式净收益尚未核定。</p>
    <table><thead><tr><th>UTC区间</th><th>日前收入</th><th>实时偏差</th><th>合同差额</th><th>环境属性</th><th>研究毛额</th></tr></thead><tbody>{receipt.rows.slice(page*5,page*5+5).map(r=><tr key={r.start}><th>{r.start.slice(11,16)}—{r.end.slice(11,16)}</th><td>{value(r.outputs.day_ahead)}</td><td>{value(r.outputs.real_time_difference)}{r.outputs.deviation_exposure&&<small>偏差 {value(r.outputs.deviation_exposure.quantity)} MWh × 价差 {value(r.outputs.deviation_exposure.spread)}<br/>相对日前价影响 {value(r.outputs.deviation_exposure.amount)}</small>}</td><td>{value(r.outputs.contract_difference)}</td><td>{r.outputs.green_applicability==="not_selected"?"不适用":value(r.outputs.green_attribute)}</td><td>{value(r.outputs.gross)}{r.outputs.missing.length>0&&<small>{r.outputs.missing.join('、')}</small>}</td></tr>)}</tbody></table>
    <Pages page={page} pages={Math.max(1,Math.ceil(receipt.rows.length/5))} total={receipt.rows.length} set={setPage}/>
    {receipt.totals.comparison_count>0&&<><h4>同样本参考比较 · {receipt.totals.comparison_count}个区间</h4><dl className="business-calculation-comparison">{receipt.totals.comparisons.map(c=><div key={c.name}><dt>{c.name}</dt><dd>{value(c.gross)} {currencyName}</dd></div>)}</dl></>}<p>{receipt.reason}</p>
   </section>}
  </>}
 </div></EnergyDialog>}
 </section>;
}
