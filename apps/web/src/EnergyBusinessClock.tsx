import {useCallback,useEffect,useId,useMemo,useRef,useState} from 'react';
import {operationKey,request} from './api';
import {businessError} from './presentation';
import EnergyDialog from './EnergyDialog';
import type {EPlan} from './energyTypes';
import {EnergyTimeFacts} from './EnergyTimeContext';
import {utcLabel} from './energyTimePresentation';
import './styles/energy-business-clock.css';

type Scope={plan_id:string;source_id:string;family_id:string};
type ClockMode='simulation'|'business';
type Clock={scope:Scope;initialized:boolean;revision:number;event_id:string|null;counterfactual_lineage:boolean;clock_mode:ClockMode|null;clock_name:string;system_time:string;business_time:string|null;adjustment_cutoff:string|null;original_decision_cutoff:string;selected_decision_cutoff:string;review_observed_until:string|null;model_records:{model_executed_at:string|null}[]};
type Hour={start:string;end:string;state:'future'|'locked'|'counterfactual';reason:string;execution_time_allowed:boolean};
type Eligibility={scope:Scope;clock:Clock;hours:Hour[]};
type Session={authenticated:boolean;user:{username:string;display_name:string}|null};
type Snapshot={clock:Clock;hours:Hour[];session:Session};
type Advance={clock_mode:ClockMode;advance_to?:string;expected_revision:number;reason:string;confirmed:true};
type Receipt={state:'advanced';clock:Clock};
export type EnergyBusinessClockProps={plan:EPlan;selected:string;changed:()=>void;readOnly?:boolean};
const endpoint='/api/v1/energy/business-clock';
const scopeKey=(scope:Scope)=>JSON.stringify([scope.plan_id,scope.source_id,scope.family_id]);
const utc=utcLabel;
const hourLabel=(value:string)=>utc(value).slice(11,16);
const hourState=(hour:Hour)=>hour.state==='counterfactual'?'仅限反事实研究':hour.execution_time_allowed?'未来时段 · 可继续核验':'已锁定执行调整';

function useClock(plan:EPlan,changed:()=>void){
 const scope=useMemo(()=>({plan_id:plan.id,source_id:plan.source_id,family_id:plan.family_id}),[plan.id,plan.source_id,plan.family_id]);
 const pointKey=JSON.stringify(plan.points.map(p=>p.start));
 const targets=useMemo<string[]>(()=>JSON.parse(pointKey),[pointKey]);
 const [data,setData]=useState<Snapshot|null>(null),[error,setError]=useState(''),[message,setMessage]=useState(''),[loading,setLoading]=useState(true),[busy,setBusy]=useState(false);
 const alive=useRef(false),inFlight=useRef(false),read=useRef<AbortController|null>(null),write=useRef<AbortController|null>(null),generation=useRef(0),onChanged=useRef(changed);
 const attempt=useRef<{fingerprint:string;key:string}|null>(null);onChanged.current=changed;
 const accepted=useRef<Clock|null>(null);
 const load=useCallback(async(force=false)=>{
  if(inFlight.current&&!force)return;
  read.current?.abort();const controller=new AbortController();read.current=controller;const ticket=++generation.current;
  try{
   const [session,current,eligibility]=await Promise.all([request<Session>('/api/v1/auth/session',undefined,controller.signal),request<Clock>(endpoint+'?'+new URLSearchParams(scope),undefined,controller.signal),targets.length?request<Eligibility>(endpoint+'/can-adjust',{...scope,target_hours:targets,intent:'execution'},controller.signal):Promise.resolve(null)]);
   if(!alive.current||controller.signal.aborted||ticket!==generation.current)return;
   if(scopeKey(current.scope)!==scopeKey(scope)||eligibility&&(scopeKey(eligibility.scope)!==scopeKey(scope)||scopeKey(eligibility.clock.scope)!==scopeKey(scope)||eligibility.hours.length!==targets.length||new Set(eligibility.hours.map(h=>Date.parse(h.start))).size!==targets.length||eligibility.hours.some(h=>!targets.some(t=>Date.parse(t)===Date.parse(h.start)))))throw new Error('返回的时钟范围与当前方案不同，请停止推进并联系维护人员。');
   // The eligibility response carries the exact clock used for its checks.
   if(eligibility&&current.revision>eligibility.clock.revision)throw new Error('时钟正在推进，本次时段核验已失效；系统会自动重新核对。');
   const next=eligibility?.clock??current,prior=accepted.current;
   if(prior&&(next.revision<prior.revision||next.revision===prior.revision&&(['business_time','adjustment_cutoff'] as const).some(k=>prior[k]&&(!next[k]||Date.parse(next[k]!)<Date.parse(prior[k]!)))))throw new Error('收到的时钟记录早于已确认时点，暂不采用；系统会自动重新核对。');
   accepted.current=next;setData({clock:next,hours:eligibility?.hours??[],session});setError('');
  }catch(e){if(alive.current&&!controller.signal.aborted&&ticket===generation.current)setError(businessError(e));}
  finally{if(alive.current&&!controller.signal.aborted&&ticket===generation.current)setLoading(false);}
 },[scope,targets]);
 useEffect(()=>{
  alive.current=true;void load();const timer=window.setInterval(()=>{if(document.visibilityState==='visible')void load();},30000);
  const visible=()=>{if(document.visibilityState==='visible')void load();};document.addEventListener('visibilitychange',visible);
  return()=>{alive.current=false;generation.current++;read.current?.abort();write.current?.abort();window.clearInterval(timer);document.removeEventListener('visibilitychange',visible);};
 },[load]);
 async function advance(payload:Advance,account:string):Promise<string|null>{
  if(inFlight.current||!alive.current)return '本次推进正在提交，请等待回执。';
  inFlight.current=true;setBusy(true);setMessage('');read.current?.abort();generation.current++;
  const controller=new AbortController();write.current=controller;
  const timeout=window.setTimeout(()=>controller.abort(),30000);
  try{
   const session=await request<Session>('/api/v1/auth/session',undefined,controller.signal);
   if(!alive.current)return null;
   if(!session.authenticated||!account||session.user?.username!==account)throw new Error('登录身份已变化或失效，本次确认已取消；请关闭弹窗并核对当前登录身份。');
   const body={...scope,...payload},fingerprint=JSON.stringify([account,body]);
   if(attempt.current?.fingerprint!==fingerprint)attempt.current={fingerprint,key:operationKey()};
   const result=await request<Receipt>(endpoint+'/advance',{key:attempt.current.key,payload:body},controller.signal);
   if(!alive.current)return null;
   if(result.state!=='advanced'||scopeKey(result.clock.scope)!==scopeKey(scope))throw new Error('推进回执与当前方案不一致，请核对原方案的时钟记录。');
   if(!accepted.current||result.clock.revision>accepted.current.revision)accepted.current=result.clock;
   setMessage('时钟推进已保存，时段资格正在重新核对。');attempt.current=null;
   await load(true);
   if(alive.current)onChanged.current();return null;
  }catch(e){
   if(!alive.current)return null;
   const text=controller.signal.aborted?'尚未收到推进回执，请核对自动更新的时钟；重试相同内容会复用本次操作记录。':businessError(e);
   await load(true);return text;
  }finally{window.clearTimeout(timeout);inFlight.current=false;if(alive.current)setBusy(false);}
 }
 return {data,error,message,loading,busy,advance};
}

function AdvanceDialog({plan,snapshot,current,session,busy,advance,close}:{plan:EPlan;snapshot:Snapshot;current:Clock;session:Session;busy:boolean;advance:(body:Advance,account:string)=>Promise<string|null>;close:()=>void}){
 const initial=snapshot.clock,account=snapshot.session.user?.username??'';
 const id=useId(),[mode,setMode]=useState<ClockMode>(initial.clock_mode??'simulation'),[target,setTarget]=useState(''),[reason,setReason]=useState(''),[confirmed,setConfirmed]=useState(false),[error,setError]=useState('');
 const floor=initial.business_time??initial.original_decision_cutoff;
 const identityChanged=!session.authenticated||session.user?.username!==account;
 const stale=current.revision!==initial.revision||identityChanged;
 const parsed=target?new Date(target+'Z'):null;
 const targetValid=!!parsed&&Number.isFinite(parsed.getTime())&&parsed.toISOString().slice(0,target.length)===target&&(initial.initialized?parsed.getTime()>Date.parse(floor):parsed.getTime()>=Date.parse(floor));
 async function submit(){
  if(stale||busy||!confirmed||reason.trim().length<3||mode==='simulation'&&!targetValid)return;
  setError('');const result=await advance({clock_mode:mode,...(mode==='simulation'?{advance_to:parsed!.toISOString()}:{}),expected_revision:initial.revision,reason:reason.trim(),confirmed:true},account);
  if(result){setError(result);setConfirmed(false);}else close();
 }
 return <EnergyDialog title={initial.initialized?'推进业务时钟':'启用业务时钟'} close={()=>{if(!busy)close();}}>
  <form className="energy-business-clock-form" onSubmit={event=>{event.preventDefault();void submit();}} aria-busy={busy}>
   <p>{plan.day} · 第{plan.version}版。此次操作绑定当前方案族，后续版本沿用同一时钟。</p>
   <p>确认身份：{snapshot.session.user?.display_name||'未登录'}。操作由服务端关联当前登录身份。</p>
   <p className="energy-business-clock-note">原决策截止：{utc(initial.original_decision_cutoff)} UTC<br/>已保存业务时点：{initial.business_time?utc(initial.business_time)+' UTC':'尚未启用'}</p>
   <fieldset disabled={busy||initial.initialized}><legend>时钟方式{initial.initialized?'（已固定）':''}</legend>
    <label><input type="radio" name={id+'-mode'} checked={mode==='simulation'} onChange={()=>{setMode('simulation');setConfirmed(false);}}/>模拟时钟：明确选择历史研究时点</label>
    <label><input type="radio" name={id+'-mode'} checked={mode==='business'} onChange={()=>{setMode('business');setConfirmed(false);}}/>真实业务时钟：以服务器时间推进</label>
   </fieldset>
   {mode==='simulation'?<label htmlFor={id+'-target'}>模拟推进至（UTC）<input id={id+'-target'} aria-label="模拟推进至（UTC）" aria-describedby={id+'-time-help'} type="datetime-local" step="1" min={new Date(floor).toISOString().slice(0,19)} value={target} disabled={busy} required onChange={e=>{setTarget(e.target.value);setConfirmed(false);}}/><small id={id+'-time-help'}>按 UTC 输入，不使用本机时区。{initial.initialized?'须晚于已保存时点。':'不能早于原决策截止。'}</small>{target&&!targetValid&&<span className="energy-business-clock-error">请填写有效且向前推进的 UTC 时点。</span>}</label>:<p>最近核对的服务器时间：{utc(current.system_time)} UTC。提交时由服务器取实际时间；历史业务日可能全部被锁定。</p>}
   <label htmlFor={id+'-reason'}>推进理由<textarea id={id+'-reason'} rows={3} minLength={3} maxLength={1200} value={reason} disabled={busy} required onChange={e=>{setReason(e.target.value);setConfirmed(false);}}/></label>
   <label className="energy-business-clock-confirm"><input type="checkbox" checked={confirmed} disabled={busy||stale} onChange={e=>setConfirmed(e.target.checked)}/>我确认推进后已开始时段不能再作执行调整；模拟时间不证明资料已经发布。</label>
   {stale&&<p role="alert" className="energy-business-clock-error">{identityChanged?'登录身份已变化，当前确认已失效。请关闭弹窗并核对当前身份。':'时钟已被推进，当前确认已失效。请关闭弹窗，核对最新时点后重新填写。'}</p>}
   {error&&<p role="alert" className="energy-business-clock-error">{error}</p>}
   <p className="energy-business-clock-note">推进需要编辑权限，服务端会核验身份、原范围和时钟版本。</p>
   <div className="energy-business-clock-actions"><button type="button" disabled={busy} onClick={close}>取消</button><button className="primary-button" type="submit" disabled={busy||stale||!confirmed||reason.trim().length<3||mode==='simulation'&&!targetValid}>{busy?'正在保存推进…':'确认并保存推进'}</button></div>
  </form>
 </EnergyDialog>;
}

function ClockPanel({plan,selected,changed,readOnly=false}:EnergyBusinessClockProps){
 const service=useClock(plan,changed),[dialog,setDialog]=useState<Snapshot|null>(null),[page,setPage]=useState(0),id=useId();
 const clock=service.data?.clock,hours=service.data?.hours??[],pages=Math.max(1,Math.ceil(hours.length/5)),index=Math.min(page,pages-1);
 const selectedHour=hours.find(h=>Date.parse(h.start)===Date.parse(selected));
 const inference=clock?.model_records.map(r=>r.model_executed_at).filter((t):t is string=>!!t).sort((a,b)=>Date.parse(b)-Date.parse(a))[0];
 return <section className="energy-business-clock" aria-labelledby={id+'-title'} aria-busy={service.loading||service.busy}>
  <header><div><h3 id={id+'-title'}>{readOnly?'保存的时钟与时段记录':'业务时钟与可调整时段'}</h3><p>{plan.day} · 第{plan.version}版 · 时段按 UTC 表示</p></div>{readOnly?<span className="energy-muted">历史记录只读</span>:<button type="button" disabled={!clock||!!service.error||service.busy||clock.counterfactual_lineage||!service.data?.session.authenticated||!service.data.session.user?.username} onClick={()=>{if(service.data)setDialog(service.data);}}>{clock?.initialized?'推进时钟':'启用时钟'}</button>}</header>
  {service.loading&&!clock&&<p role="status">正在核对服务端时钟与方案时段…</p>}
  {service.error&&<p role="alert" className="energy-business-clock-error">{service.error} 当前资格暂不可用，系统将自动重新核对。</p>}
  {service.message&&<p role="status" className="energy-business-clock-success">{service.message}</p>}
  {service.data&&!service.data.session.authenticated&&<p className="energy-business-clock-note">请登录后推进时钟；时段资格与编辑权限仍由服务端核验。</p>}
  {clock&&<><EnergyTimeFacts className="energy-business-clock-times" items={[
   {name:'原决策截止 · UTC',value:utc(clock.original_decision_cutoff)},
   {name:clock.clock_name+' · UTC',value:clock.business_time?utc(clock.business_time):readOnly?'无已保存业务时点':'请明确启用时钟'},
   {name:'本次调整边界 · UTC',value:clock.adjustment_cutoff?utc(clock.adjustment_cutoff):'尚未建立'},
   {name:'服务器核对时间 · UTC',value:utc(clock.system_time)},
   {name:'原方案关联的最近模型执行 · UTC',value:inference?utc(inference):'没有新推理记录'},
   {name:'复盘观察截止 · UTC',value:clock.review_observed_until?utc(clock.review_observed_until):'尚无复盘记录'},
  ]}/><p className="energy-business-clock-note">以上时间均为 UTC。业务时钟不改变原决策截止、资料发布时间或复盘范围；未来时段仍须通过输入、模型与业务规则核验。</p>
  {clock.counterfactual_lineage&&<p className="energy-business-clock-note">此方案属于反事实研究及其后续版本，只能保留研究修改，不能推进执行时钟。</p>}
  {selected&&<div className="energy-business-clock-selected"><strong>所选时段 · {hourLabel(selected)} UTC</strong><span>{service.error?'资格待重新核对':selectedHour?hourState(selectedHour):'当前方案没有此时段的核验结果'}</span>{selectedHour&&!service.error&&<p>{selectedHour.reason}</p>}</div>}
  {!!hours.length&&!service.error&&<><table><caption>服务端逐时段核验 · 当前页{index+1} / {pages}</caption><thead><tr><th scope="col">目标小时（UTC）</th><th scope="col">调整状态</th><th scope="col">处理说明</th></tr></thead><tbody>{hours.slice(index*5,index*5+5).map(hour=><tr key={hour.start} className={Date.parse(hour.start)===Date.parse(selected)?'energy-business-clock-current':undefined}><th scope="row">{hourLabel(hour.start)}–{hourLabel(hour.end)}</th><td>{hourState(hour)}</td><td>{hour.reason}</td></tr>)}</tbody></table><nav className="energy-business-clock-pages" aria-label="时钟时段翻页"><button type="button" disabled={index===0} onClick={()=>setPage(index-1)}>上一页</button><span>{index+1} / {pages} · {hours.length}个时段</span><button type="button" disabled={index+1>=pages} onClick={()=>setPage(index+1)}>下一页</button></nav></>}
  {!hours.length&&!service.error&&<p role="status">此方案没有可核验的目标时段，请核对原方案范围。</p>}</>}
  {!readOnly&&dialog&&clock&&service.data&&<AdvanceDialog plan={plan} snapshot={dialog} current={clock} session={service.data.session} busy={service.busy} advance={service.advance} close={()=>setDialog(null)}/>}
 </section>;
}

// Remount the entire operation state when ANY fixed scope member changes. A
// pending old request keeps its original payload and cannot write to a new plan.
export default function EnergyBusinessClock(props:EnergyBusinessClockProps){
 return <ClockPanel key={scopeKey({plan_id:props.plan.id,source_id:props.plan.source_id,family_id:props.plan.family_id})} {...props}/>;
}
