import {useEffect,useRef,useState} from 'react';
import './styles/energy-plan-checks.css';
import EnergyDialog from './EnergyDialog';
import {factName,factValue,reading} from './energyPlanReadings';
import {operationKey,request} from './api';
import {Pages} from './EnergyDetail';
import {businessText} from './presentation';
import type {Evidence} from './energyTypes';
import {fullTime,type WorkbenchPlan} from './energyPlanWorkbenchState';

type CheckRecord={item_key:string;title:string;state:string;state_name:string;reason:string;actor_name:string;at:string};
const checkedAt=(value:string)=>fullTime(value).replace(/(\d{2}:\d{2}:\d{2})\.\d+/,'$1');
type CheckItem={review_revision:number;outside_scope?:boolean;key:string;group:string;title:string;text:string;details?:{action:string;condition:string;alternative:string}|null;evidence:Evidence[];evidence_complete:boolean;review:CheckRecord|null};
export type PlanChecks={review_token:string;can_review?:boolean;plan_id:string;version:number;digest:string;items:CheckItem[];ready:boolean;passed:number;total:number;all_passed:boolean;history:CheckRecord[];history_total:number;history_page:number};
type Props={plan:WorkbenchPlan;data:PlanChecks|null;error:string;disabled:boolean;scope:Record<string,unknown>;actorName:string;onBusy:(busy:boolean)=>void;saved:()=>void;historyPage:number;setHistoryPage:(page:number)=>void;page?:number;onPageChange?:(page:number)=>void};

export default function EnergyPlanChecks({plan,data,error,disabled:blocked,scope,onBusy,saved,historyPage,setHistoryPage,page:controlledPage,onPageChange}:Props){
 const [openedRevision,setOpenedRevision]=useState(0);
 const [localPage,setLocalPage]=useState(0),[selected,setSelected]=useState(''),[state,setState]=useState(''),[note,setNote]=useState(''),[saving,setSaving]=useState(false),[failure,setFailure]=useState(''),[message,setMessage]=useState(''),[history,setHistory]=useState(false),[evidencePage,setEvidencePage]=useState(0);
 const disabled=(blocked&&!saving)||data?.can_review===false;
 const alive=useRef(true),working=useRef(false),attempt=useRef<{body:string;key:string}|null>(null);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useEffect(()=>{setSelected('');setState('');setNote('');setFailure('');},[data?.digest]);

 const page=controlledPage??localPage,setPage=(value:number)=>{setLocalPage(value);onPageChange?.(value);};
 const items=data?.items||[],current=Math.min(page,Math.max(0,Math.ceil(items.length/5)-1)),item=items.find(x=>x.key===selected);
 const conflict=!!item&&item.review_revision!==openedRevision;
 const canSave=!conflict&&!!item&&!!state&&!disabled&&!saving&&!error&&!!data?.ready&&(state!=='verified'||item.evidence_complete)&&(state==='verified'||note.trim().length>=3);
 function open(row:CheckItem){setOpenedRevision(row.review_revision);setSelected(row.key);setState('');setNote('');setFailure('');setMessage('');setEvidencePage(0);}
 function close(){if(working.current)return;clearForm();}
 function clearForm(){setSelected('');setState('');setNote('');setFailure('');}
 async function save(){
  if(!canSave||working.current||!data||!item)return;
  const payload={...scope,digest:data.digest,item_key:item.key,review_revision:openedRevision,state,reason:note.trim(),confirmed:true};
  const signature=JSON.stringify(payload);if(attempt.current?.body!==signature)attempt.current={body:signature,key:operationKey()};
  working.current=true;setSaving(true);onBusy(true);setFailure('');
  try{
   const result=await request<{message:string}>('/api/v1/energy/plans/'+encodeURIComponent(plan.id)+'/checks',{key:attempt.current.key,payload});
   if(!alive.current)return;
   attempt.current=null;setMessage(result.message);clearForm();saved();
  }catch(e){if(alive.current){setFailure((e as Error).message);saved();}}finally{working.current=false;if(alive.current){setSaving(false);onBusy(false);}}
 }
 const times=new Set(item?.evidence.map(f=>f.start));
 const sameTime=times.size===1&&item?.evidence[0]?.start;
 const panel=item&&<EnergyDialog className="plan-check-dialog" title={businessText(item.title)} description={plan.day+' · 第'+plan.version+'版 · '+item.group+(sameTime?' · '+fullTime(sameTime).slice(11,16)+' UTC':'')} close={close}
  footer={!disabled&&<><button type="button" disabled={saving} onClick={close}>取消</button><button type="button" className="primary-button" disabled={!canSave} onClick={()=>void save()}>{saving?'正在保存…':'确认本条校验'}</button></>}>
  <section className="plan-check-body" aria-label="本条校验">
   <div className="plan-original"><strong>研判原文　</strong>{businessText(item.text)}</div>
   <dl className="plan-fact-lines">{item.evidence.slice(evidencePage*5,evidencePage*5+5).map(f=><div key={f.id}><dt>{!sameTime&&f.start&&<time>{fullTime(f.start).slice(0,16)} UTC</time>}{f.background_only?'仅作背景 · ':''}{factName(f)}</dt><dd className={f.value==null?'plan-fact-text':undefined}>{factValue(f)}</dd></div>)}</dl>
   {item.evidence.length>5&&<Pages page={evidencePage} pages={Math.ceil(item.evidence.length/5)} total={item.evidence.length} set={setEvidencePage}/>}
   {item.outside_scope?<div className="energy-error">含范围外或已失效的风险，请重新研判</div>:!item.evidence_complete&&<div className="energy-error">引用依据不完整，暂不能通过</div>}
   {item.review&&<p className="plan-office-muted">最近结论：{item.review.state_name} · {item.review.actor_name} · {checkedAt(item.review.at)}{item.review.reason?' · '+businessText(item.review.reason):''}</p>}
   {item.details&&<dl className="plan-decision-lines">{([["action","处理建议"],["condition","适用条件"],["alternative","备选方案"]] as const).map(([key,label])=><div key={key}><dt>{label}</dt><dd>{businessText(item.details![key])}</dd></div>)}</dl>}

   {!disabled&&<><div className="plan-office-review-fields"><fieldset disabled={saving||conflict}><legend>校验结论</legend>{[['verified','通过'],['needs_review','待补充'],['rejected','不通过']].map(([value,label])=><label key={value}><input type="radio" name={'plan-check-'+plan.id} value={value} disabled={value==='verified'&&!item.evidence_complete} checked={state===value} onChange={()=>setState(value)}/>{label}</label>)}</fieldset><label>校验意见<input aria-label="本条校验意见" value={note} maxLength={1200} disabled={saving} placeholder="通过可不填，其他结论至少填三个字" onChange={e=>setNote(e.target.value)}/></label></div></>}
   {conflict&&!saving?<div role="alert" className="energy-error">本条审核结论已更新<button type="button" onClick={()=>{setOpenedRevision(item.review_revision);setState('');setFailure('');}}>按最新结论重审</button></div>:failure&&<p className="energy-error" role="alert">{failure}</p>}
  </section></EnergyDialog>;
 return <section className="plan-office-section plan-office-checks" aria-label="方案条目与人工校验">
  <header><h3>方案审阅</h3><div>{(!data||data.total>0)&&<span>{data?`${data.passed}/${data.total} 项通过`:'正在读取条目…'}{data&&data.total>0&&<progress aria-label="方案审核进度" value={data.passed} max={data.total}/>}</span>}{!!data?.history_total&&<button type="button" className="energy-text-button" onClick={()=>setHistory(true)}>校验记录</button>}</div></header>
  {error&&<p className="energy-error" role="alert">{error}</p>}{message&&<p className="plan-office-message" role="status">{message}</p>}
  {!items.length?<p className="plan-office-empty">{data?'暂无完整建议':'正在读取校验状态…'}</p>:<><ol className="mq-check-list" aria-label="本版方案输出审核" start={current*5+1}>
   {items.slice(current*5,current*5+5).map(row=>{
    const facts=reading(plan,row.evidence);
    return <li key={row.key} data-selected={selected===row.key}>
    <div className="mq-check-name">
     <div><small>{row.group}</small><strong>{businessText(row.title)}</strong></div></div>
    <div>{facts&&<strong className="plan-reading">{facts}</strong>}<p>{businessText(row.text)}</p>
     {(!row.evidence_complete||row.review)&&<small>{row.outside_scope?'风险不适用于本版，请重新研判 ':!row.evidence_complete?'依据待补齐 ':''}{row.review?row.review.actor_name+' · '+checkedAt(row.review.at):''}</small>}</div>
    <div className="mq-check-action"><span className="plan-office-conclusion" data-state={row.review?.state||'pending'}>{!row.evidence_complete&&row.review?.state==='verified'?'须重审':row.review?.state_name||'未校验'}</span>
     <button type="button" disabled={saving} aria-label={(disabled?'查看条目：':'校验条目：')+businessText(row.title)} onClick={()=>open(row)}>{disabled?'查看依据':'校验本条'}</button></div>

   </li>})}
  </ol>{items.length>5&&<Pages page={current} pages={Math.ceil(items.length/5)} total={items.length} set={n=>{if(!saving){close();setPage(n);}}}/>}</>}
  {panel}
  {history&&data&&<EnergyDialog title={'第'+plan.version+'版校验记录'} close={()=>setHistory(false)}><section className="plan-office-history" aria-label="本版校验记录">{data.history.map((record,i)=><article key={record.at+i}><header><strong>{businessText(record.title)} · {record.state_name}</strong><span>{record.actor_name} · {checkedAt(record.at)}</span></header><p>{record.reason?businessText(record.reason):'未另附意见'}</p></article>)}{data.history_total>5&&<Pages page={historyPage} pages={Math.ceil(data.history_total/5)} total={data.history_total} set={setHistoryPage}/>}</section></EnergyDialog>}
 </section>;
}
