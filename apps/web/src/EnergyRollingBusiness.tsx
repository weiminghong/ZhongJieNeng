import {useEffect,useRef,useState} from 'react';
import {operationKey,request,useResource} from './api';
import BusinessSelect from './BusinessSelect';
import EnergyDialog from './EnergyDialog';
import './styles/energy-rolling.css';

type Values={power:number;energy:number;price:number;gap:number;position:number;anchor:number;green:number;green_short:number;contract:number;contract_value:number;physical:number;available:number;uncovered:number;spread:number;offered:number;quote:number;gross:number;net:number;cost:number;exposure:number;risks:string[]};
type Slot={start:string;end:string;before:Values;after:Values;delta:Partial<Values>;reasons:string[];added:string[];cleared:string[]};
type Proposal={hash:string;plan_version:number;draft_revision:number;cutoff:string;prior_cutoff:string;object_name:string;rows:Slot[];paired:number;gross_change:number|null;triggers:{name:string;value:number;unit:string}[];blockers:string[];fee_scope_changed:boolean;source_adopted:boolean;can_prepare:boolean;created_plan?:string;live?:boolean;opened?:boolean};
type Listing={plan_id:string;items:Proposal[];revision:number;issues:string[];can_write:boolean};
const n=(v:number|null|undefined)=>v==null?'—':v.toLocaleString('zh-CN',{maximumFractionDigits:2});
const diff=(v:number|null|undefined)=>v==null?'—':(v>0?'+':'')+n(v);
const hour=(t:string)=>t.slice(11,16);
const scope=(v:Proposal)=>hour(v.rows[0].start)+'–'+(hour(v.rows[v.rows.length-1].end)==='00:00'?'次日00:00':hour(v.rows[v.rows.length-1].end));
function Details({row:r}:{row:Slot}){
 const v=r.after;
 return <section className="rolling-detail">
  <div className="rolling-title"><h3>{hour(r.start)} UTC · {r.reasons.join('、')}</h3><strong>{v.risks.length?'需核对 '+v.risks.length+' 项':'未触发新增限制'}</strong></div>
  <dl className="rolling-metrics">
   {([['原计划报量',v.offered,'MWh'],['原计划报价',v.quote,'美元/MWh'],['固定成交量',v.position,'MWh'],['日前成交价',v.anchor,'美元/MWh'],
      ['合同分解',v.contract,'MWh'],['实物另计',v.physical,'MWh'],['可供上限',v.available,'MWh'],['超出处置量',v.uncovered,'MWh'],
      ['绿电分配',v.green,'MWh'],['绿电缺口',v.green_short,'MWh'],['价差',v.spread,'美元/MWh'],['偏差影响',v.exposure,'美元'],
      ['合同差额',v.contract_value,'美元'],['研究毛额',v.gross,'美元'],['已列费用',v.cost,'美元'],['扣费后参考',v.net,'美元']] as [string,number,string][]).map(([label,val,unit])=>
      <div key={label}><dt>{label}</dt><dd>{n(val)} {val!=null?unit:''}</dd></div>)}
  </dl>
  {v.risks.length>0&&<p className="rolling-risk">{v.risks.join('、')}</p>}
  {r.cleared.length>0&&<p>已解除　{r.cleared.join('、')}</p>}
 </section>;
}

export default function EnergyRollingBusiness({planId,revision,locked,pick}:{planId:string;revision:string;locked:boolean;pick:(id:string)=>void}){
 const url='/api/v1/energy/plans/'+encodeURIComponent(planId)+'/business/rolling';
 const resource=useResource<Listing>(url,revision,12000);
 const [fixed,setFixed]=useState<Listing|null>(null),[key,setKey]=useState(''),[at,setAt]=useState('');
 const [busy,setBusy]=useState(false),[reason,setReason]=useState(''),[error,setError]=useState('');
 const live=useRef(true),working=useRef(false),attempt=useRef<{signature:string;key:string}|null>(null);
 useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 const data=resource.data?.plan_id===planId?resource.data:null;
 const first=data?.items[0],view=fixed?.items.find(r=>r.hash===key),selected=view?.rows.find(r=>r.start===at)??view?.rows[0];
 function select(v:Proposal){setKey(v.hash);setAt(v.rows[0].start);setReason('');setError('');}
 function close(){if(!working.current)setFixed(null);}
 async function save(){
  if(!fixed||!view||working.current)return;
  const payload={hash:view.hash,reason,expected_revision:fixed.revision};
  const signature=JSON.stringify(payload);
  if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};
  working.current=true;setBusy(true);setError('');
  try{
   const r=await request<{plan_id:string}>(url,{key:attempt.current.key,payload});
   if(!r.plan_id)throw new Error('未取得调整草案，请核对方案记录');
   if(live.current){setFixed(null);pick(r.plan_id);}
  }catch(e){if(live.current)setError((e as Error).message);}
  finally{working.current=false;if(live.current)setBusy(false);}
 }
 const stale=fixed&&view&&(fixed.revision!==data?.revision||!data?.items.some(x=>x.hash===view.hash&&x.can_prepare===view.can_prepare));
 if(!fixed&&!first){
  const issue=resource.error||data?.issues[0];
  return issue?<p role="alert" className="energy-error">{issue}</p>:null;
 }
 return <>
  {first&&<div className="rolling-line">
    <strong>{first.opened?'本版调整依据':'滚动核对'} · {hour(first.cutoff)} UTC</strong>
    <span>{scope(first)}　{first.rows.length} 段</span>
    {first.paired>0?<span>研究毛额变化 <b>{diff(first.gross_change)} 美元</b> · 配对 {first.paired}/{first.rows.length}</span>:<span>金额依据不全</span>}
    <button type="button" disabled={locked} onClick={()=>{setFixed(data);select(first);}}>查看调整明细</button>
  </div>}
  {fixed&&view&&selected&&<EnergyDialog wide title="滚动调整核对" description={view.object_name+' · '+view.cutoff.slice(0,10)+' · '+hour(view.prior_cutoff)+' → '+hour(view.cutoff)+' UTC'} close={close} className="rolling-dialog">
   {fixed.items.length>1&&<BusinessSelect aria-label="对照业务方案" value={key} disabled={busy} onChange={e=>{const found=fixed.items.find(x=>x.hash===e.target.value);if(found)select(found);}}>
    {fixed.items.map((v,i)=><option key={v.hash} value={v.hash}>{i+1} · {v.source_adopted?'原采用':'草案'} · {v.object_name} · 第{v.plan_version}版</option>)}
   </BusinessSelect>}
   <div className="rolling-title"><h3>{view.source_adopted?'原采用':'原草案'}第{view.plan_version}版 · 业务第{view.draft_revision}版</h3><span>共同核算 {view.paired}/{view.rows.length} 段</span></div>
   {!!view.triggers.length&&<div className="rolling-signals">{view.triggers.map(x=><span key={x.name}>{x.name} <b>{n(x.value)} {x.unit}</b></span>)}</div>}
   <table className="plan-business-table rolling-before"><thead><tr><th>时段 · UTC</th><th>计划出力 · MW</th><th>实时参考 · 美元/MWh</th><th>持仓偏差 · MWh</th><th>毛额变化 · 美元</th></tr></thead><tbody>
    {view.rows.map(r=><tr key={r.start} aria-selected={selected.start===r.start}>
      <th><button className="energy-text-button" type="button" onClick={()=>setAt(r.start)}>{hour(r.start)}</button></th>
      <td data-label="出力 · MW">{n(r.before.power)} → {n(r.after.power)}</td>
      <td data-label="实时参考">{n(r.before.price)} → {n(r.after.price)}</td>
      <td data-label="持仓偏差">{n(r.before.gap)} → {n(r.after.gap)}</td>
      <td data-label="毛额变化">{diff(r.delta.gross)}</td>
    </tr>)}
   </tbody></table>
   <Details row={selected}/>
   {view.fee_scope_changed&&<p className="rolling-risk">调整范围变化，固定费用需重新分配。</p>}
   {view.blockers.map(x=><p key={x} className="rolling-risk">{x}</p>)}
   {view.created_plan?<button type="button" onClick={()=>pick(view.created_plan!)}>查看已另存草案</button>:
    view.opened?<p>按本次起报另存，原成交和已归档记录保留。</p>:
    !view.source_adopted?<p>草案对照，未替换已采用方案。</p>:
    stale||!view.live?<p role="status">该窗口已变化，请关闭后核对当前可用时段。</p>:
    view.can_prepare&&fixed.can_write&&<div className="rolling-actions">
     <label>调整理由<input aria-label="滚动调整理由" maxLength={1200} value={reason} onChange={e=>setReason(e.target.value)} disabled={busy}/></label>
     <button type="button" className="primary-button" disabled={busy||locked||!!resource.error||reason.trim().length<3} onClick={()=>void save()}>另存待研判草案</button>
    </div>}
   {error&&<p className="energy-error" role="alert">{error}</p>}
  </EnergyDialog>}
 </>;
}
