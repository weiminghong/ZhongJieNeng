import EnergyDialog from './EnergyDialog';
import EnergyDisclosure from './EnergyDisclosure';
import {useEffect,useRef,useState} from 'react';
import {Pages} from './EnergyDetail';
import {operationKey,request,useResource} from './api';
import './styles/energy-adopted-risk.css';

export type AdoptedWarning={key:string;rule?:string;quantity?:'pv'|'price';start:string|null;end:string|null;name:string;text:string;state:'attention'|'missing';requires_human:boolean;transition:'new'|'continuing'|'resolved';resolution?:string};
export type AdoptedRisk={reference_digest:string;purpose:string;cutoff:string;intent:string;evaluated_points:number;analysis_current:boolean;requires_review:boolean;warnings:AdoptedWarning[];resolved:AdoptedWarning[];automatic_actions:unknown[];notice:string};

type RiskScope={planId:string;sourceId:string;day:string;cutoff:string;mode:string};
export default function EnergyAdoptedRisk({report,selected,choose,scope,changed}:{report?:AdoptedRisk;selected:string;choose:(s:string)=>void;scope?:RiskScope;changed?:()=>void}){
 const [page,setPage]=useState(0),[resolvedPage,setResolvedPage]=useState(0),[chosen,setChosen]=useState(''),[disposition,setDisposition]=useState(''),[reason,setReason]=useState(''),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[actionPage,setActionPage]=useState(0),[revision,setRevision]=useState(0);
 const alive=useRef(true),working=useRef(false),attempt=useRef<{body:string;key:string}|null>(null);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 const history=useResource<{items:{at:string;state_name:string;name:string;start:string;reason:string}[];page:number;page_size:number;total:number}>(scope?'/api/v1/energy/plans/'+encodeURIComponent(scope.planId)+'/risk-actions?page='+actionPage:null,revision);
 const warning=report?.warnings.find(w=>w.key===chosen);
 useEffect(()=>{const index=report?.warnings.findIndex(w=>w.start===selected)??-1;if(index>=0)setPage(Math.floor(index/5));},[selected,report?.reference_digest]);
 async function handle(){
  if(!scope||!report||!warning||working.current||!confirmed||!disposition||reason.trim().length<3)return;
  working.current=true;setBusy(true);setError('');setMessage('');
  const payload={source_id:scope.sourceId,day:scope.day,cutoff:scope.cutoff,mode:scope.mode,risk_key:warning.key,risk_digest:report.reference_digest,state:disposition,reason:reason.trim(),confirmed:true};
  const body=JSON.stringify(payload);if(attempt.current?.body!==body)attempt.current={body,key:operationKey()};
  try{const result=await request<{message:string}>('/api/v1/energy/plans/'+encodeURIComponent(scope.planId)+'/risk-actions',{key:attempt.current.key,payload});attempt.current=null;if(alive.current){setMessage(result.message);setChosen('');setConfirmed(false);setActionPage(0);setRevision(x=>x+1);changed?.();}}
  catch(e){if(alive.current)setError((e as Error).message);}
  finally{working.current=false;if(alive.current)setBusy(false);}
 }
 if(!report)return <p className="energy-empty">此历史版本没有保存采用值风险核对；原版本保持不变。</p>;
 const pages=Math.max(1,Math.ceil(report.warnings.length/5)),current=Math.min(page,pages-1),resolvedPages=Math.max(1,Math.ceil(report.resolved.length/5)),resolvedCurrent=Math.min(resolvedPage,resolvedPages-1);
 const title=(w:AdoptedWarning)=>w.state==='missing'?'资料缺项':w.transition==='new'?'新增警告':'持续警告';
 return <section className="energy-adopted-risk" aria-label="当前采用值风险">
  <header className="energy-section-header"><h3>当前采用值风险</h3><span className="energy-status">{report.warnings.length}项待核对 · {report.resolved.length}项已解除</span></header>
  <p className="energy-muted">自动核对 {report.evaluated_points} 个小时，功率、价格与人工差量分别保留。{!report.analysis_current?'采用值已变更，原文字分析待重新研判。':''}</p>
  {error&&<p role="alert" className="energy-error">{error}</p>}{message&&<p role="status" className="energy-success">{message}</p>}
  {report.warnings.length?<><table><thead><tr><th>UTC小时</th><th>核对事项</th><th>状态</th><th>原因与处理</th></tr></thead><tbody>{report.warnings.slice(current*5,current*5+5).map(w=><tr key={w.key} aria-selected={!!w.start&&w.start===selected}><td>{w.start?<button onClick={()=>choose(w.start!)} aria-label={'定位风险时段 '+w.start.slice(11,16)}>{w.start.slice(11,16)}</button>:'全范围'}</td><th scope="row">{w.name}</th><td>{title(w)}</td><td>{w.text}{scope&&<button disabled={busy} onClick={()=>{setChosen(w.key);setDisposition('');setReason('');setConfirmed(false);setMessage('');if(w.start)choose(w.start);}}>记录处理意见</button>}</td></tr>)}</tbody></table><Pages page={current} pages={pages} total={report.warnings.length} set={setPage}/></>:<p>当前检查未发现已登记条件下的警告；这不代表风险为零。</p>}
  {warning&&<EnergyDialog title="记录风险处理意见" close={()=>setChosen('')}><div className="energy-disclosure-content">{error&&<p role="alert" className="energy-error">{error}</p>}<form className="energy-risk-disposition" aria-label="风险处理意见" onSubmit={e=>{e.preventDefault();void handle();}}><h4>{warning.name}</h4><label>处理结论<select aria-label="风险处理结论" value={disposition} disabled={busy} onChange={e=>{setDisposition(e.target.value);setConfirmed(false);}}><option value="">请选择</option><option value="acknowledged">已知悉</option><option value="needs_review">待复核</option><option value="mitigation_recorded">已记录处理措施</option></select></label><label>核对意见<textarea aria-label="风险核对意见" value={reason} disabled={busy} rows={2} onChange={e=>{setReason(e.target.value);setConfirmed(false);}}/></label><label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>setConfirmed(e.target.checked)}/>记录意见保留当前警告；解除须由新版本的条件重新核验。</label><button className="primary-button" disabled={busy||!confirmed||!disposition||reason.trim().length<3}>保存处理记录</button><button type="button" disabled={busy} onClick={()=>setChosen('')}>取消</button></form></div></EnergyDialog>}
  {!!report.resolved.length&&<EnergyDisclosure title={"本版本已解除 "+(report.resolved.length)+"项"} wide><table><thead><tr><th>UTC小时</th><th>事项</th><th>解除依据</th></tr></thead><tbody>{report.resolved.slice(resolvedCurrent*5,resolvedCurrent*5+5).map(w=><tr key={w.key}><td>{w.start?<button data-dialog-close onClick={()=>choose(w.start!)}>{w.start.slice(11,16)}</button>:'全范围'}</td><th scope="row">{w.name}</th><td>{w.resolution||w.text}</td></tr>)}</tbody></table><Pages page={resolvedCurrent} pages={resolvedPages} total={report.resolved.length} set={setResolvedPage}/></EnergyDisclosure>}
  <p className="energy-muted">仅更新风险提示；人工采用、确认归档和对外操作仍分别确认。</p>
  {scope&&<EnergyDisclosure title={"风险处理记录"} wide>{history.error&&<p role="alert">{history.error}</p>}{history.data?.items.length?<><table><thead><tr><th>记录时间 · UTC</th><th>事项</th><th>处理意见</th></tr></thead><tbody>{history.data.items.map((x,i)=><tr key={x.at+i}><td>{x.at.slice(5,19).replace('T',' ')}</td><th scope="row">{x.name}<small>{x.state_name}</small></th><td>{x.reason}</td></tr>)}</tbody></table><Pages page={history.data.page} pages={Math.max(1,Math.ceil(history.data.total/history.data.page_size))} total={history.data.total} set={setActionPage}/></>:<p>尚无人工处理记录。</p>}</EnergyDisclosure>}
 </section>;
}
