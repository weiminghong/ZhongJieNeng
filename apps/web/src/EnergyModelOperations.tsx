import {businessText} from './presentation';
import {EnergyTimeFacts} from './EnergyTimeContext';
import {utcLabel} from './energyTimePresentation';
import {useEffect,useRef,useState} from 'react';
import {fmt,operationKey,request} from './api';
import {businessError} from './presentation';
import EnergyDialog from './EnergyDialog';
import {moduleName,Pages} from './EnergyDetail';
import type {EContext,Module,Analysis} from './energyTypes';
import './styles/energy-model-operations.css';

export type EnergyModelOperationsProps={ctx:EContext;module:Module;selected:string;planId?:string;changed:()=>void};
type Model={id:string;name:string;module?:Module;registered_state?:string;status?:string;feature_count?:number};
type Scope={source_id:string;day:string;cutoff:string;mode:string;context_key:string;bundle_id?:string;plan_id?:string};
type Selection=Scope & {module:Module;model_id?:string;run_id?:string;baseline_id?:string;operation:string;window_start:string;window_end:string};
type Inspection={model:Model|null;scope:Scope;baseline?:{id:string;origin:string;cutoff:string}|null;historical:{available:boolean;points:number;name:string;origin?:string;model_id?:string};inputs:{ready:boolean;can_prepare:boolean;prepared_points?:number;reason:string};inference:{can_execute:boolean;reasons:string[]};window?:{problems:string[];points:number}};
type Receipt={receipt_id:string;kind:string;state:string;message:string;executed?:boolean;job_id?:string|null;scope:Scope;delegation?:{request:Selection;selection:{model_id:string|null;baseline_id:string|null;bundle_id:string|null};snapshots:string[]};result?:{count?:number;run_id?:string;points?:number};events?:{at:string;state:string;message:string}[]};
type BusinessPrediction={agent_run_id:string;state:string;scope:Scope&{prediction_request?:Selection;selected_start?:string};analysis:Analysis|null;model_receipt:Receipt|null;message:string};
type Results={state:string;origin?:string;reason:string;points:{start:string;end:string;value:number|null;actual:number|null;unit:string}[]};
type Inputs={state:string;reason:string;kind:string;snapshots:{start:string;feature_count:number;items:{index:number;name:string;value:number|null;unit:string}[]}[]};
type Plan={id:string;name:string;enabled:boolean;state:string;state_name:string;message:string;scope:{source_name:string;day:string;cutoff:string;module_name:string;mode_name:string;window_start:string;window_end:string};check_seconds:number;output_interval_minutes:number;check_count:number;delegation_count:number;completed_count:number;receipt_id:string|null;events:{at:string;message:string;state_name:string}[];total:number;page:number;page_size:number;worker_note:string};
type Plans={plans:Plan[];page:number;page_size:number;total:number};
const MODEL='/api/v1/energy/model-services',SCHEDULE='/api/v1/energy/schedules';
const stateNames:Record<string,string>={pending:'等待执行',running:'正在执行',succeeded:'真实结果已保存',failed:'执行失败',blocked:'条件未满足',prepared:'输入已准备'};
const utc=(value:string)=>value.slice(0,16).replace('T',' ')+' UTC';
const sameTime=(a:string,b:string)=>Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b);
const stable=(value:unknown)=>JSON.stringify(value,(_key,item)=>item&&typeof item==='object'&&!Array.isArray(item)?Object.fromEntries(Object.entries(item).sort(([a],[b])=>a.localeCompare(b))):item);
function stored(key:string){try{return sessionStorage.getItem(key)||'';}catch{return '';}}
function save(key:string,value:string){try{if(value)sessionStorage.setItem(key,value);else sessionStorage.removeItem(key);}catch{/* Server receipts remain authoritative when browser storage is unavailable. */}}

/** Read-only POST queries and GET polling both discard late scope responses. */
function useRead<T>(path:string|null,payload:unknown=undefined,revision=0,period=0){
 const serial=payload===undefined?'':JSON.stringify(payload),binding=JSON.stringify([path,serial]);
 const [state,setState]=useState<{binding:string;data:T|null;error:string;loading:boolean}>({binding:'',data:null,error:'',loading:false});
 useEffect(()=>{if(!path)return;let alive=true,inFlight=false,controller:AbortController|undefined;
  const check=async()=>{if(inFlight)return;inFlight=true;controller?.abort();const current=new AbortController();controller=current;setState(s=>({binding,data:s.binding===binding?s.data:null,error:'',loading:true}));
   try{const value=await request<T>(path,serial?{key:operationKey(),payload:JSON.parse(serial)}:undefined,current.signal);if(alive&&!current.signal.aborted)setState({binding,data:value,error:'',loading:false});}
   catch(e){if(alive&&!current.signal.aborted)setState({binding,data:null,error:businessError(e),loading:false});}finally{inFlight=false;}};
  void check();const timer=period?window.setInterval(()=>{if(document.visibilityState==='visible')void check();},period):undefined;
  return()=>{alive=false;controller?.abort();if(timer)clearInterval(timer);};
 },[path,serial,binding,revision,period]);
 return state.binding===binding?state:{binding,data:null,error:'',loading:!!path};
}

/** Preserve the operation key after an uncertain response, never on success. */
function useCommand(binding:string,changed:()=>void){
 const live=useRef(true),working=useRef(false),keys=useRef(new Map<string,string>());
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 async function run<T>(path:string,payload:unknown,done:(value:T)=>void){if(working.current)return;working.current=true;setBusy(true);setError('');setMessage('');
  const slot='cecep-model-operation:'+stable([binding,path,payload]);
  try{const key=keys.current.get(slot)||stored(slot)||operationKey();keys.current.set(slot,key);save(slot,key);
   const result=await request<T>(path,{key,payload});
   if(live.current){done(result);save(slot,'');keys.current.delete(slot);changed();}}
  catch(e){if(live.current)setError(businessError(e)+' 本次未认定成功；再次提交相同内容会沿用原操作标记。');}
  finally{working.current=false;if(live.current)setBusy(false);}}
 return {run,busy,error,message,setMessage};
}

export default function EnergyModelOperations(props:EnergyModelOperationsProps){
 const {ctx,module,selected,planId}=props;
 if(ctx.simulation)return <section className="energy-model-operations" aria-label="自动预测运行记录"><header><h2>原模型自动预测</h2><span>本轮已实际调用 {ctx.simulation.successful_model_calls} 次</span></header><p>后台按业务时点运行已有预测 skill，经模型执行工具调用原模型；每个新小时追加支持窗口内的修订。</p><table><thead><tr><th>业务任务</th><th>已生成 / 全日</th><th>本次预测完成时间</th><th>当前状态</th></tr></thead><tbody>{ctx.coverage.map(c=><tr key={c.key}><td>{moduleName[c.key]}</td><td>{c.count} / {c.expected}</td><td>{c.prediction_generated_at?utc(c.prediction_generated_at):'尚未返回'}</td><td>{c.count?c.status:'等待本轮模型结果'}</td></tr>)}</tbody></table><p className="energy-model-note">原日前基线和旧版本保留；风险及量价建议与生成版本对应。人工采用及归档在量价方案中完成。</p></section>;
 const identity=JSON.stringify([ctx.source_id,ctx.day,ctx.cutoff,ctx.mode,ctx.context_key,ctx.bundle_id,module,selected,planId,ctx.coverage.map(x=>x.run_id)]);
 if(!ctx.bundle_id)return <section className="energy-model-operations" aria-label="模型操作"><h2>模型与持续计划</h2><p className="energy-model-note">请先固定当前预测范围，再检查、准备或委托模型。当前页面不会自动选择最新结果。</p></section>;
 if(!ctx.points.some(p=>sameTime(p.start,selected)))return <section className="energy-model-operations"><p role="alert">请选择当前来源中的有效小时，再操作固定模型。</p></section>;
 return <ModelPanel key={identity} {...props}/>;
}

function ModelPanel({ctx,module,selected,planId,changed}:EnergyModelOperationsProps){
 const point=ctx.points.find(p=>sameTime(p.start,selected))!;
 const [chosen,setChosen]=useState<Model|null>(null),[picker,setPicker]=useState(false),[revision,setRevision]=useState(0);
 const [start,setStart]=useState(point.start.slice(0,16)),[end,setEnd]=useState(point.end.slice(0,16));
 const baselineModule=module==='pv_update'?'pv_day':module==='price_update'?'price_day':null;
 const baseline=ctx.coverage.find(x=>x.key===baselineModule)?.run_id;
 const runId=ctx.coverage.find(x=>x.key===module)?.run_id;
 const scope:Selection={source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode,context_key:ctx.context_key,bundle_id:ctx.bundle_id,module,
  ...(planId?{plan_id:planId}:{}),
  ...(chosen?{model_id:chosen.id}:{}),...(runId?{run_id:runId}:{}),...(baseline?{baseline_id:baseline}:{}),
  operation:ctx.mode==='reconstruction'?'reconstruction':baselineModule?'rolling_revision':'day_ahead_forecast',window_start:start+':00+00:00',window_end:end+':00+00:00'};
 const windowValid=!!start&&!!end&&Date.parse(scope.window_start)<Date.parse(scope.window_end)&&start.slice(0,10)===ctx.day&&ctx.points.some(p=>sameTime(p.start,scope.window_start))&&ctx.points.some(p=>sameTime(p.end,scope.window_end));
 const inspection=useRead<Inspection>(windowValid?MODEL+'/inspect':null,scope,revision,15000);
 const report=inspection.data;
 const fixed=report?.model?{...scope,model_id:report.model.id}:null;
 const selectionKey=stable(fixed);
 const refresh=()=>{setRevision(r=>r+1);changed();};
 return <section className="energy-model-operations" aria-label="模型与持续计划">
  <header><h2>模型与持续计划</h2><span>{moduleName[module]} · {ctx.mode==='reconstruction'?'历史研究复算':'严格事前核验'}</span></header>
  <EnergyTimeFacts className="energy-model-time-scope" items={[{name:"执行信息范围",value:ctx.binding?"当前固定版本":"当前页面范围"},{name:"固定结果保存时间 · UTC",value:ctx.binding?.created_at?utcLabel(ctx.binding.created_at):"尚无固定结果"}]}/>
  <div className="energy-model-selection"><div><strong>{report?.model?.name||chosen?.name||(inspection.loading?'正在核对固定版本中的模型':report?'此固定范围尚无模型引用':'模型条件尚未核对')}</strong><p>{baselineModule?(baseline?'已绑定当前固定结果中的'+moduleName[baselineModule]+'基线':'当前固定结果缺对应日前基线'):'日前任务无需日内修订基线'}</p></div><button onClick={()=>setPicker(true)}>选择本来源模型</button></div>
  <div className="energy-model-window"><label>窗口开始（UTC）<input aria-label="模型窗口开始（UTC）" type="datetime-local" step="3600" min={ctx.day+'T00:00'} max={ctx.day+'T23:00'} value={start} onChange={e=>setStart(e.target.value)}/></label><label>窗口结束（UTC）<input aria-label="模型窗口结束（UTC）" type="datetime-local" step="3600" min={ctx.day+'T01:00'} max={new Date(Date.parse(ctx.day+'T00:00:00Z')+86400000).toISOString().slice(0,16)} value={end} onChange={e=>setEnd(e.target.value)}/></label></div>
  {!windowValid&&<p role="alert">请选择本业务日已有资料覆盖的完整小时窗口，结束须晚于开始。</p>}
  {inspection.error&&<p role="alert" className="energy-model-error">{inspection.error}</p>}
  {inspection.loading&&!report&&<p role="status">正在核对固定模型、原权重和输入条件…</p>}
  {report&&<><dl className="energy-model-capabilities"><div><dt>读取保存结果</dt><dd>{report.historical.available?`${report.historical.origin==='inference'?'已保存推理':'原工程保存'} · ${report.historical.points}点`:'本模型缺对应保存结果'}</dd></div><div><dt>准备模型输入</dt><dd>{report.inputs.ready?`已有${report.inputs.prepared_points??0}个输入点`:report.inputs.can_prepare?'可按固定模型准备':'当前条件不足'}</dd></div><div><dt>执行新推理</dt><dd>{report.inference.can_execute?'条件通过，待明确提交':'尚不能执行'}</dd></div></dl>
   <p className="energy-model-note">{businessText(report.inputs.reason)}</p>
   {!!report.inference.reasons.length&&<ul className="energy-model-reasons" aria-label="新推理缺项">{report.inference.reasons.map((r,i)=><li key={i}>{r}</li>)}</ul>}
   <button disabled={inspection.loading} onClick={()=>setRevision(r=>r+1)}>核对模型资产与输入条件</button>
   {fixed&&<BoundOperations key={selectionKey} selection={fixed} report={report} checking={inspection.loading} selected={selected} changed={refresh}/>}
   {!report.model&&<p className="energy-model-note">此固定范围没有模型引用。请选择已登记的具体版本；不会借用父来源模型。</p>}
  </>}
  {picker&&<ModelPicker sourceId={ctx.source_id} module={module} close={()=>setPicker(false)} choose={model=>{setChosen(model);setPicker(false);}}/>}
 </section>;
}

function ModelPicker({sourceId,module,close,choose}:{sourceId:string;module:Module;close:()=>void;choose:(model:Model)=>void}){
 const [query,setQuery]=useState(''),[page,setPage]=useState(0);
 const data=useRead<{models:Model[];total:number;page:number;page_size:number}>(MODEL+'?'+new URLSearchParams({source_id:sourceId,query,page:String(page)}));
 return <EnergyDialog title="选择本来源的具体模型版本" close={close}><div className="energy-model-operations energy-model-picker" onKeyDownCapture={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();}}}><label>搜索模型名称<input type="search" autoFocus maxLength={120} value={query} onChange={e=>{setQuery(e.target.value);setPage(0);}}/></label><p>当前任务：{moduleName[module]}。其他任务的模型不能混用。</p>
 {data.error?<p role="alert">{data.error}</p>:data.loading?<p role="status">正在读取模型版本…</p>:data.data?.models.length?<ul>{data.data.models.map(m=><li key={m.id}><button disabled={m.module!==module} onClick={()=>choose(m)}><strong>{businessText(m.name)}</strong><span>{m.module?moduleName[m.module]:'任务未登记'} · {m.status==='callable_verified'?'已有调用登记，仍须核对本窗口':m.status==='recorded_only'?'仅历史结果':'资格待核对'}</span></button></li>)}</ul>:<p>没有匹配的模型，请调整搜索名称。</p>}
 {data.data&&<Pages page={data.data.page} pages={Math.max(1,Math.ceil(data.data.total/5))} total={data.data.total} set={setPage}/>}</div></EnergyDialog>;
}

function BoundOperations({selection,report,checking,selected,changed}:{selection:Selection;report:Inspection;checking:boolean;selected:string;changed:()=>void}){
 const binding=stable(selection),receiptKey='cecep-model-receipt:'+binding;
 const [tab,setTab]=useState<'execute'|'schedule'>('execute'),[receiptId,setReceiptId]=useState(()=>stored(receiptKey)),[confirm,setConfirm]=useState(false),[readView,setReadView]=useState<'saved'|'inputs'|'executed'|null>(null);
 const command=useCommand(binding,changed);
 const workflowKey=receiptKey+':business:'+selected;
 const [workflowId,setWorkflowId]=useState(()=>stored(workflowKey));
 const adoptedWorkflow=useRef(stored(workflowKey+':adopted'));
 const workflow=useRead<BusinessPrediction>(workflowId?'/api/v1/energy/prediction-workflows/'+encodeURIComponent(workflowId):null,undefined,0,1500);
 const workflowActive=!!workflowId&&(!workflow.data||['pending','running'].includes(workflow.data.state));
 const receipt=useRead<Receipt>(receiptId?MODEL+'/receipts/'+encodeURIComponent(receiptId):null,undefined,0,5000);
 const current=receipt.data;
 const diagnosis=useRead<{state:string;analysis?:Analysis|null;message?:string}>(current?.state==='succeeded'?MODEL+'/receipts/'+encodeURIComponent(receiptId)+'/analysis':null,undefined,0,2500);
 const matches=!current||!!current.delegation&&current.delegation.selection.model_id===selection.model_id&&current.delegation.selection.bundle_id===selection.bundle_id&&current.delegation.selection.baseline_id===(selection.baseline_id||null)&&current.delegation.request.module===selection.module&&current.scope.source_id===selection.source_id&&current.scope.day===selection.day&&sameTime(current.scope.cutoff,selection.cutoff)&&current.scope.mode===selection.mode&&current.scope.context_key===selection.context_key&&current.scope.bundle_id===selection.bundle_id&&sameTime(current.delegation.request.window_start,selection.window_start)&&sameTime(current.delegation.request.window_end,selection.window_end)&&current.delegation.request.operation===selection.operation;
 const working=matches&&!!current&&['pending','running'].includes(current.state);
 const accept=(r:Receipt)=>{save(receiptKey,r.receipt_id);setReceiptId(r.receipt_id);setReadView(null);command.setMessage(r.message);};
 const workflowScope=workflow.data?.scope;
 const wfRequest=workflowScope?.prediction_request;
 const workflowMatches=!workflowScope||workflowScope.source_id===selection.source_id&&workflowScope.day===selection.day&&sameTime(workflowScope.cutoff,selection.cutoff)&&workflowScope.mode===selection.mode&&workflowScope.context_key===selection.context_key&&workflowScope.bundle_id===selection.bundle_id&&sameTime(workflowScope.selected_start||'',selected)&&!!wfRequest&&wfRequest.module===selection.module&&wfRequest.model_id===selection.model_id&&(wfRequest.baseline_id||null)===(selection.baseline_id||null)&&sameTime(wfRequest.window_start,selection.window_start)&&sameTime(wfRequest.window_end,selection.window_end);
 useEffect(()=>{const r=workflow.data;if(r&&workflowMatches&&r.model_receipt&&adoptedWorkflow.current!==workflowId){accept(r.model_receipt);adoptedWorkflow.current=workflowId;save(workflowKey+':adopted',workflowId);}},[workflow.data,workflowMatches,workflowId,workflowKey]);
 const disabled=command.busy||checking||working||workflowActive||!!receiptId&&(!current||!matches||!!receipt.error);
 return <div className="energy-model-bound"><nav className="energy-tabs" aria-label="模型业务操作"><button aria-current={tab==='execute'?'page':undefined} onClick={()=>setTab('execute')}>操作与回执</button><button aria-current={tab==='schedule'?'page':undefined} onClick={()=>setTab('schedule')}>持续计划</button></nav>
  {workflowId&&current?.state!=='succeeded'&&<p className="energy-model-note" role="status">{!workflowMatches?'业务研判回执与当前固定窗口不同，未使用该结果。':workflow.error||workflow.data?.analysis?.summary||workflow.data?.message||'正在按当前预测业务核验输入、组织专业模型工具调用。'}</p>}
  {command.error&&<p role="alert" className="energy-model-error">{command.error}</p>}{command.message&&<p role="status">{command.message}</p>}
  {tab==='execute'?<><div className="energy-model-actions"><button disabled={!report.historical.available||command.busy} onClick={()=>setReadView('saved')}>查看本模型保存结果</button><button disabled={disabled||!report.inputs.can_prepare} onClick={()=>void command.run<Receipt>(MODEL+'/prepare',selection,r=>command.setMessage(`${r.message}${r.result?.count!==undefined?' · '+r.result.count+'个输入点':''}`))}>准备固定版本输入</button><button disabled={command.busy} onClick={()=>setReadView('inputs')}>查看选中小时输入</button><button className="primary-button" disabled={disabled||!report.inference.can_execute} onClick={()=>setConfirm(true)}>提交一次新推理</button></div>
   <p className="energy-model-note">准备输入不会调用预测模型；委托提交不等于执行成功。当前输出仍为原生小时。</p>
   {receiptId&&<section className="energy-model-receipt" aria-label="本次执行回执"><h3>本次执行回执</h3>{receipt.error?<p role="alert">{receipt.error}</p>:!matches?<p role="alert">回执与当前固定范围不一致，已停止展示。请返回原范围核对。</p>:current?<><strong>{stateNames[current.state]||'状态待核对'}</strong><p>{current.message}</p>{current.state==='succeeded'&&<p className="energy-model-note">{diagnosis.error||diagnosis.data?.analysis?.summary||diagnosis.data?.message||'正在接续本次输出的风险与依据核对。'}</p>}{current.state==='succeeded'&&current.executed&&<button onClick={()=>setReadView('executed')}>查看本次精确输出</button>}{current.state==='failed'&&current.job_id&&<button disabled={command.busy} onClick={()=>void command.run<Receipt>(MODEL+'/receipts/'+encodeURIComponent(receiptId)+'/retry',{},accept)}>恢复这个固定失败任务</button>}{current.events?.length?<p className="energy-model-note">最近记录：{utc(current.events[current.events.length-1].at)} · {current.events[current.events.length-1].message}</p>:null}</>:<p role="status">正在读取已保存回执…</p>}</section>}
   {readView&&<ReadDetails key={readView+receiptId} kind={readView} selection={selection} selected={selected} receiptId={receiptId} close={()=>setReadView(null)}/>}</>:<SchedulePanel selection={selection} modelName={report.model!.name} changed={changed}/>}
  {confirm&&<EnergyDialog title="确认本次固定模型执行" close={()=>{if(!command.busy)setConfirm(false);}}><div className="energy-model-operations"><p>{report.model!.name} · {moduleName[selection.module]}</p><p>{utc(selection.window_start)} 至 {utc(selection.window_end)}</p><p>使用当前固定来源、输入快照及原日前基线。提交后等待真实执行回执；不训练、不自动形成或归档方案。</p><button className="primary-button" disabled={disabled||!report.inference.can_execute} onClick={()=>{setConfirm(false);void command.run<{agent_run_id:string;message:string}>('/api/v1/energy/prediction-workflows',{...selection,selected_start:selected},r=>{save(workflowKey,r.agent_run_id);setWorkflowId(r.agent_run_id);command.setMessage(r.message);});}}>确认提交固定模型</button></div></EnergyDialog>}
 </div>;
}

function ReadDetails({kind,selection,selected,receiptId,close}:{kind:'saved'|'inputs'|'executed';selection:Selection;selected:string;receiptId:string;close:()=>void}){
 const [page,setPage]=useState(0);
 const path=kind==='executed'?MODEL+'/receipts/'+encodeURIComponent(receiptId)+'/results':MODEL+(kind==='inputs'?'/inputs':'/results');
 const data=useRead<Inputs|Results>(path,kind==='executed'?undefined:{...selection,...(kind==='inputs'?{selected_start:selected}:{})});
 const inputs=data.data&&'snapshots' in data.data?data.data:null,result=data.data&&'points' in data.data?data.data:null;
 const items=inputs?.snapshots.flatMap(s=>s.items.map(f=>({...f,start:s.start})))||[];
 const total=inputs?items.length:result?.points.length||0,pages=Math.max(1,Math.ceil(total/5)),current=Math.min(page,pages-1);
 return <section className="energy-model-reading"><header><h3>{kind==='inputs'?'选中小时输入':kind==='executed'?'本次精确输出':'本模型保存结果'}</h3><button onClick={close}>返回模型操作</button></header>
 {data.error?<p role="alert">{data.error}</p>:data.loading?<p role="status">正在读取固定版本资料…</p>:<><p>{businessText(data.data?.reason)}</p>{total>0?<><table><thead><tr>{inputs?<><th>输入名称</th><th>原输入值</th></>:<><th>UTC小时</th><th>模型值</th><th>可配对实际</th></>}</tr></thead><tbody>{inputs?items.slice(current*5,current*5+5).map(f=><tr key={f.start+f.index}><td>{businessText(f.name)}</td><td>{fmt(f.value)} {f.unit}</td></tr>):result?.points.slice(current*5,current*5+5).map(p=><tr key={p.start}><td>{utc(p.start)}</td><td>{fmt(p.value)} {p.unit}</td><td>{fmt(p.actual)} {p.unit}</td></tr>)}</tbody></table><Pages page={current} pages={pages} total={total} set={setPage}/></>:<p className="energy-model-note">此范围没有可展示的对应记录；不会从其他版本补齐。</p>}</>}
 </section>;
}

function SchedulePanel({selection,modelName,changed}:{selection:Selection;modelName:string;changed:()=>void}){
 const [name,setName]=useState(''),[seconds,setSeconds]=useState(''),[retries,setRetries]=useState(''),[reason,setReason]=useState('');
 const [page,setPage]=useState(0),[revision,setRevision]=useState(0),[selectedPlan,setSelectedPlan]=useState('');
 const update=()=>{setRevision(r=>r+1);changed();},command=useCommand(stable(selection)+':schedule',update);
 const plans=useRead<Plans>(SCHEDULE+'?'+new URLSearchParams({source_id:selection.source_id,page:String(page)}),undefined,revision,15000);
 const valid=name.trim().length>=3&&reason.trim().length>=3&&seconds!==''&&Number.isInteger(Number(seconds))&&Number(seconds)>=10&&Number(seconds)<=86400&&retries!=='';
 return <div className="energy-model-schedules"><h3>建立当前固定窗口的持续计划</h3><p>{modelName} · {utc(selection.window_start)} 至 {utc(selection.window_end)}</p><p className="energy-model-note">计划仅检查此单日窗口，不会自动跨日或改用新来源。来源变化需要重新绑定；检查次数不等于推理完成次数。创建后先暂停，再明确启用。</p>
 <form onSubmit={e=>{e.preventDefault();if(valid)void command.run<{schedule_id:string;message:string}>(SCHEDULE,{name:name.trim(),request:selection,check_seconds:Number(seconds),retry_limit:Number(retries),reason:reason.trim()},r=>{setSelectedPlan(r.schedule_id);command.setMessage(r.message);});}}>
  <label>计划名称<input aria-label="持续计划名称" value={name} onChange={e=>setName(e.target.value)} minLength={3} maxLength={100} required disabled={command.busy}/></label>
  <label>检查周期（秒）<input aria-label="持续计划检查周期（秒）" type="number" min={10} max={86400} step={1} value={seconds} onChange={e=>setSeconds(e.target.value)} required disabled={command.busy}/></label>
  <label>失败自动重试次数<select aria-label="持续计划失败重试次数" value={retries} onChange={e=>setRetries(e.target.value)} required disabled={command.busy}><option value="">请选择</option>{[0,1,2,3].map(n=><option key={n} value={n}>{n===0?'不自动重试':n+'次'}</option>)}</select></label>
  <label className="energy-model-wide">建立依据<textarea aria-label="持续计划建立依据" value={reason} onChange={e=>setReason(e.target.value)} minLength={3} maxLength={1200} required disabled={command.busy} rows={2}/></label>
  <button type="submit" className="primary-button" disabled={!valid||command.busy}>保存为暂停计划</button>
 </form>{command.error&&<p role="alert">{command.error}</p>}{command.message&&<p role="status">{command.message}</p>}
 <h3>本来源已有计划</h3><p className="energy-model-note">以下计划按各自保存范围运行，未自动改绑到当前所选模型。</p>
 {plans.error?<p role="alert">{plans.error}</p>:!plans.data?<p role="status">正在读取持续计划…</p>:plans.data.plans.length?<><ul className="energy-model-plan-list">{plans.data.plans.map(p=><li key={p.id}><button onClick={()=>setSelectedPlan(p.id)} aria-pressed={selectedPlan===p.id}><strong>{businessText(p.name)}</strong><span>{p.scope.day} · {p.scope.module_name} · {p.state_name}</span></button></li>)}</ul><Pages page={plans.data.page} pages={Math.max(1,Math.ceil(plans.data.total/5))} total={plans.data.total} set={setPage}/></>:<p>本来源尚无持续计划。不会自动创建。</p>}
 {selectedPlan&&<ScheduleDetail key={selectedPlan} id={selectedPlan} changed={update} close={()=>setSelectedPlan('')}/>}
 </div>;
}

function ScheduleDetail({id,changed,close}:{id:string;changed:()=>void;close:()=>void}){
 const [page,setPage]=useState(0),[revision,setRevision]=useState(0),[reason,setReason]=useState(''),[showReceipt,setShowReceipt]=useState(false);
 const update=()=>{setRevision(r=>r+1);changed();},command=useCommand('plan:'+id,update);
 const data=useRead<Plan>(SCHEDULE+'/'+encodeURIComponent(id)+'?page='+page,undefined,revision,15000),plan=data.data;
 const control=(action:'enable'|'pause'|'retry')=>void command.run<{message:string}>(SCHEDULE+'/'+encodeURIComponent(id)+'/control',{command:action,reason:reason.trim()},r=>{command.setMessage(r.message);setReason('');});
 if(showReceipt&&plan?.receipt_id)return <ScheduleReceipt key={plan.receipt_id} id={plan.receipt_id} close={()=>setShowReceipt(false)}/>;
 return <section className="energy-model-reading" aria-label="持续计划详情"><header><h3>{plan?.name||'持续计划详情'}</h3><button onClick={close}>关闭计划详情</button></header>
 {data.error?<p role="alert">{data.error}</p>:!plan?<p role="status">正在读取保存计划…</p>:<><p>{businessText(plan.scope.source_name)} · {plan.scope.module_name} · {plan.scope.mode_name}<br/>{utc(plan.scope.window_start)} 至 {utc(plan.scope.window_end)}<br/>信息截止：{utc(plan.scope.cutoff)}</p><strong>{plan.state_name}</strong><p>{plan.message}</p><dl className="energy-model-counts"><div><dt>检查</dt><dd>{plan.check_count}次</dd></div><div><dt>已委托</dt><dd>{plan.delegation_count}次</dd></div><div><dt>推理完成</dt><dd>{plan.completed_count}次</dd></div></dl><p>每{plan.check_seconds}秒检查 · 输出粒度{plan.output_interval_minutes}分钟</p><p className="energy-model-note">{plan.worker_note}</p>
 <label>启停或恢复依据<textarea aria-label="持续计划启停依据" value={reason} onChange={e=>setReason(e.target.value)} minLength={3} maxLength={1200} rows={2} disabled={command.busy}/></label><div className="energy-model-actions"><button disabled={command.busy||data.loading||reason.trim().length<3} onClick={()=>control(plan.enabled?'pause':'enable')}>{plan.enabled?'暂停后续检查':'明确启用计划'}</button>{['execution_failed','submission_failed'].includes(plan.state)&&<button disabled={command.busy||data.loading||reason.trim().length<3} onClick={()=>control('retry')}>恢复此计划失败任务</button>}</div>
 <p className="energy-model-note">暂停停止后续检查，已提交的任务继续保留原回执。浏览器关闭不代表后台计划暂停。</p>
 {plan.receipt_id&&<button onClick={()=>setShowReceipt(true)}>查看此计划执行回执</button>}
 {plan.events.length?<><table><thead><tr><th>记录时间（UTC）</th><th>阶段</th><th>业务记录</th></tr></thead><tbody>{plan.events.map((e,i)=><tr key={e.at+i}><td>{utc(e.at)}</td><td>{e.state_name}</td><td>{e.message}</td></tr>)}</tbody></table><Pages page={plan.page} pages={Math.max(1,Math.ceil(plan.total/5))} total={plan.total} set={setPage}/></>:<p>此计划尚无操作记录。</p>}
 </>}{command.error&&<p role="alert">{command.error}</p>}{command.message&&<p role="status">{command.message}</p>}
 </section>;
}

function ScheduleReceipt({id,close}:{id:string;close:()=>void}){
 const data=useRead<Receipt>(MODEL+'/receipts/'+encodeURIComponent(id),undefined,0,5000),receipt=data.data;
 const [output,setOutput]=useState(false);
 if(output&&receipt?.executed&&receipt.state==='succeeded'&&receipt.delegation)return <ReadDetails kind="executed" selection={receipt.delegation.request} selected={receipt.delegation.request.window_start} receiptId={id} close={()=>setOutput(false)}/>;
 return <section className="energy-model-receipt" aria-label="计划执行回执"><header><h3>计划执行回执</h3><button onClick={close}>返回计划详情</button></header>
 {data.error?<p role="alert">{data.error}</p>:!receipt?<p role="status">正在读取此计划的固定执行回执…</p>:<><strong>{stateNames[receipt.state]||'状态待核对'}</strong><p>{receipt.message}</p><p>目标日 {receipt.scope.day} · 截止 {utc(receipt.scope.cutoff)}</p>
 {receipt.executed&&receipt.state==='succeeded'&&receipt.delegation&&<button onClick={()=>setOutput(true)}>查看计划本次精确输出</button>}
 </>}
 </section>;
}
