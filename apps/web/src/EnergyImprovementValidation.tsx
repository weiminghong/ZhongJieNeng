import {useEffect,useRef,useState} from 'react';
import {operationKey,request,useResource} from './api';
import BusinessSelect from './BusinessSelect';
import {Pages} from './EnergyDetail';

export type ImprovementValidation={unit?:string;direction_change?:{before:number;after:number;count:number;neutral:number}|null;id:string;target_name:string;count:number;before_mae:number;after_mae:number;change:number;result:string;decision:string;reason:string;created_at:string};
type Link={kind:string;report_id?:string;instance_id?:string;title?:string};
export default function EnergyImprovementValidation({item,sourceId,saved}:{item:{id:string;links?:Link[];validations?:ImprovementValidation[]};sourceId:string;saved:()=>void}){
 const [page,setPage]=useState(0),[report,setReport]=useState(''),[target,setTarget]=useState(''),[decision,setDecision]=useState('observe'),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[open,setOpen]=useState(false);
 const [minimum,setMinimum]=useState(""),[maxIncrease,setMaxIncrease]=useState("");
 const live=useRef(true),working=useRef(false),attempt=useRef<{signature:string;key:string}|null>(null);
 useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 const origin=item.links?.find(l=>l.kind==='period_report_instance');
 const reports=useResource<{items:{id:string;period_start:string;revision:number;observed_until:string}[];total:number}>(open?'/api/v1/energy/period-reports?'+new URLSearchParams({source_id:sourceId,page:String(page)}):null);
 const v=item.validations?.[0],n=(x:number)=>x.toLocaleString('zh-CN',{maximumSignificantDigits:5});
 async function run(){
  if(working.current||!report||!target)return;
  const payload={source_id:sourceId,candidate_report_id:report,target,decision,reason,...(decision==="accept_for_scope"?{minimum_samples:Number(minimum),max_error_increase:Number(maxIncrease)}:{})};
  const signature=JSON.stringify(payload);if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};
  working.current=true;setBusy(true);setError('');
  try{await request('/api/v1/energy/improvements/'+item.id+'/validations',{key:attempt.current.key,payload});if(live.current){attempt.current=null;setOpen(false);saved();}}
  catch(e){if(live.current)setError((e as Error).message);}finally{working.current=false;if(live.current)setBusy(false);}
 }
 if(!origin)return null;
 return <section className="business-matched-validation"><h4>固定实例与改后验证</h4><p>原复盘实例：{origin.title}</p>{v&&<p>{v.target_name} · 同样本 {v.count} 个区间 · {v.unit?'平均未闭环项':'平均绝对误差'} {n(v.before_mae)} → {n(v.after_mae)}{v.direction_change&&<> · 方向命中 {v.direction_change.before} → {v.direction_change.after} / {v.direction_change.count} 段，中性 {v.direction_change.neutral} 段</>} · {({improved:'改善',degraded:'退化',unchanged:'持平'} as Record<string,string>)[v.result]}。{v.reason}</p>}
  <button type="button" onClick={()=>setOpen(!open)}>{open?'收起验证表单':'关联改后报告并验证'}</button>
  {open&&<div className="review-business-form"><p>服务端核对同来源、同期间、同实际与同信息截止。处理关闭与效果验证分别留痕。</p>
   {reports.error&&<p className="energy-error" role="alert">{reports.error}</p>}
   <label>改后保存报告<BusinessSelect aria-label="改后保存报告" value={report} disabled={busy} onChange={e=>setReport(e.target.value)}><option value="">请选择报告</option>{reports.data?.items.filter(r=>r.id!==origin.report_id).map(r=><option value={r.id} key={r.id}>{r.period_start.slice(0,10)} · 第{r.revision}版 · 观察至{r.observed_until.slice(5,16).replace('T',' ')} UTC</option>)}</BusinessSelect></label>
   <Pages page={page} pages={Math.max(1,Math.ceil((reports.data?.total||0)/5))} total={reports.data?.total||0} set={p=>{setReport('');setPage(p);}}/>
   <label>同目标分项<BusinessSelect aria-label="改进验证目标" value={target} disabled={busy} onChange={e=>setTarget(e.target.value)}><option value="">请选择目标</option>{[['baseline_pv','日前出力'],['updated_pv','日内出力'],['baseline_price','日前电价'],['updated_price','实时价格'],['predeclaration_spread','申报前价差'],['spread','日内价差'],['execution_integrity','执行资料与差异闭环'],['rule_compliance','已选规则回执完整性']].map(([k,t])=><option value={k} key={k}>{t}</option>)}</BusinessSelect></label>
   <label>处理结论<select aria-label="改进验证处理结论" value={decision} disabled={busy} onChange={e=>setDecision(e.target.value)}><option value="observe">继续观察</option><option value="accept_for_scope">当前共同样本接受</option><option value="reject">退回</option></select></label>
   {decision==="accept_for_scope"&&<div className="review-business-fields"><label>最少共同样本<input type="number" min="1" step="1" aria-label="最少共同样本" value={minimum} onChange={e=>setMinimum(e.target.value)}/></label><label>最大单点误差允许增加量（同目标单位）<input type="number" min="0" step="any" aria-label="最大单点误差允许增加量" value={maxIncrease} onChange={e=>setMaxIncrease(e.target.value)}/></label></div>}<label>验证意见<textarea aria-label="改进验证意见" rows={2} maxLength={1200} value={reason} disabled={busy} onChange={e=>setReason(e.target.value)}/></label>
   {error&&<p role="alert" className="energy-error">{error}</p>}<button type="button" className="primary-button" disabled={busy||!report||!target||reason.trim().length<3||decision==="accept_for_scope"&&(!minimum.trim()||!maxIncrease.trim())} onClick={()=>void run()}>{busy?'正在核对…':'保存同样本验证'}</button>
  </div>}
 </section>;
}
