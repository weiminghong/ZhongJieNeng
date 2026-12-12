import {useRef,useState} from 'react';
import {operationKey,request} from './api';
import type {PlanBusinessState} from './EnergyPlanBusinessFields';

export type Performance={payment_status?:string;ready:boolean;green:boolean;stale:boolean;record:null|{
 revision:number;payment_reference:string;due_at:string;paid_at:string|null;currency:string;
 paid:number;recovery:number;penalty:number;adjustment:number;receivable:number;balance:number;matched:boolean;
 basis:string;reason:string;operator_name:string;green:null|{count:number;unit_price:number;mwh_per_certificate:number;carry_mwh:number;proof:string;amount:number};
}};
const basic=[['payment_reference','收付凭据行号'],['basis','费用与折算依据'],['reason','登记或补正理由']];
const numeric=[['paid','累计实收（支出填负）'],['recovery','另扣回收额'],['penalty','另扣考核额'],['adjustment','补退金额（补收为正）']];
const certs=[['count','已核销张数'],['mwh_per_certificate','每张折算 MWh'],['unit_price','每张单价'],['carry_mwh','结转电量 MWh']];
const fmt=(v:number)=>v.toLocaleString('zh-CN',{maximumFractionDigits:2});
export default function EnergyPerformance({planId,state,changed}:{planId:string;state:PlanBusinessState;changed:()=>void}){
 const value=state.performance,record=value?.record;
 const [form,setForm]=useState<Record<string,string>|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[separate,setSeparate]=useState(false);
 const attempt=useRef<{signature:string;key:string}|null>(null);
 if(!value||!value.ready&&!record)return null;
 const names=value.green?[...basic,['proof','绿证核销凭据行号']]:basic,nums=value.green?[...numeric,...certs]:numeric;
 const put=(k:string,v:string)=>setForm(x=>({...x,[k]:v}));
 function edit(){
  const entries=Object.entries({...record,...record?.green}).map(([k,v])=>[k,String(v??'')]);
  setForm({...Object.fromEntries(entries),due_at:record?.due_at.slice(0,19)||'',paid_at:record?.paid_at?.slice(0,19)||'',reason:'',reversal:'',review_id:state.reconciliation?.id||'',version:String(record?.revision||0)});
  setSeparate(false);setError('');
 }
 async function submit(){
  if(!form||busy)return;
  if(!form.due_at||names.some(([k])=>(form[k]||'').trim().length<2)||nums.some(([k])=>!form[k]?.trim()||!Number.isFinite(Number(form[k])))){setError('请补齐原件字段和金额，未发生的分项也需明确零值。');return;}
  const payload={review_id:form.review_id,expected_revision:Number(form.version),payment_reference:form.payment_reference,
   due_at:form.due_at+'Z',paid_at:form.paid_at?form.paid_at+'Z':null,paid:Number(form.paid),recovery:Number(form.recovery),penalty:Number(form.penalty),
   adjustment:Number(form.adjustment),currency:state.draft?.body.quote_currency,basis:form.basis,reason:form.reason,confirmed:true,charges_separate:separate,
   ...(record&&form.reversal?.trim()?{reversal:{reference:form.reversal.trim(),prior_revision:record.revision,reason:form.reason}}:{}),
   green:value?.green?{count:Number(form.count),unit_price:Number(form.unit_price),mwh_per_certificate:Number(form.mwh_per_certificate),carry_mwh:Number(form.carry_mwh),proof:form.proof}:null};
  const signature=JSON.stringify(payload);if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};
  setBusy(true);setError('');
  try{await request('/api/v1/energy/plans/'+planId+'/business/performance',{key:attempt.current.key,payload});attempt.current=null;setForm(null);changed();}
  catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 return <section className="review-business-form" aria-label="收付与权益核销">
 <header className="plan-business-options"><h3>收付与权益核销</h3>{value.ready&&state.can_review&&!form&&<button type="button" onClick={edit}>{record?'补正收付及核销':'登记收付及核销'}</button>}</header>
 {value.stale&&<div role="alert">旧收付依据已变化，请重新核对。</div>}
 {record&&<dl className="plan-business-contract"><div><dt>凭据 · 第{record.revision}版</dt><dd>{record.payment_reference}</dd></div>
 <div><dt>应收 / 实收</dt><dd>{fmt(record.receivable)} / {fmt(record.paid)} {record.currency==='USD'?'美元':'人民币'}</dd></div>
 <div><dt>待结差额</dt><dd>{record.matched?'已核平':fmt(record.balance)+' · '+(value.payment_status||'待核')}</dd></div>
 <div><dt>收款到期 · UTC</dt><dd>{record.due_at.slice(0,16).replace('T',' ')}</dd></div>
 {record.green&&<div><dt>绿证核销</dt><dd>{record.green.count} 张 · 结转 {fmt(record.green.carry_mwh)} MWh</dd></div>}</dl>}
 {form&&<><div className="review-business-fields">
 {names.map(([k,n])=><label key={k}>{n}<input value={form[k]||''} maxLength={360} onChange={e=>put(k,e.target.value)}/></label>)}
 {record&&<label>冲正凭据（冲正时填写）<input value={form.reversal||''} onChange={e=>put('reversal',e.target.value)} /></label>}
 <label>收款到期 · UTC<input type="datetime-local" step="1" value={form.due_at} onChange={e=>put('due_at',e.target.value)}/></label>
 <label>收付时间 · UTC<input type="datetime-local" step="1" value={form.paid_at} onChange={e=>put('paid_at',e.target.value)}/></label>
 {nums.map(([k,n])=><label key={k}>{n}<input type="number" step={k==='count'?1:'any'} value={form[k]??''} onChange={e=>put(k,e.target.value)}/></label>)}</div>
 <label><input type="checkbox" checked={separate} onChange={e=>setSeparate(e.target.checked)}/>已核对费用无重复，按凭据确认收付</label>
 {error&&<div role="alert" className="energy-error">{error}</div>}
 <div className="review-business-actions"><button type="button" disabled={busy} onClick={()=>setForm(null)}>取消</button>
 <button type="button" className="primary-button" disabled={busy||!separate||!value.ready} onClick={()=>void submit()}>保存收付记录</button></div></>}
 </section>;
}
