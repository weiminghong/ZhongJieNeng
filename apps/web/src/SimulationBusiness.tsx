import {cutoffQuery,cutoffLocal,cutoffMatches} from './simulationTime';
import {replaySession,replayStorageKey,liveMode} from './replayContext';
import SimulationRuntime from './SimulationRuntime';
import useViewedPredictions,{earliestPredictionTime} from './useViewedPredictions';
import usePredictionBinding from './usePredictionBinding';
import HistoricalBackcasts,{type Backcasts} from './HistoricalBackcasts';
import SimulationData from './SimulationData';
import SimulationOverview from './SimulationOverview';
import SimulationPlanView from './SimulationPlanView';
import {useEffect,useRef,useState} from 'react';
import {fmt,request,useResource,stamp} from './api';
import {Panel,Status} from './components';
import BusinessSelect from './BusinessSelect';
import {requestKey} from './requestKey';
import {businessText} from './presentation';
import SimulationPrediction from './SimulationPrediction';
import SimulationDialog from './SimulationDialog';
import EvidenceOriginalDialog from './EvidenceOriginalDialog';
import type {EvidenceItem} from './evidenceTypes';
import type {Theme} from './types';
import {simTime,type SimContext,type SimAdvice as Advice,type SimDetail as Detail} from './simulationTypes';
import './styles/simulation-business.css';
import './styles/desktop-workspace.css';

type Props={holdLive?:()=>void;day:string;until:string;setUntil:(v:string)=>void;stage:string;task:string;slot:number|null;theme:Theme;navigate:(stage:string,task?:string,slot?:number)=>void;selectTask:(v:string)=>void;selectSlot:(v:number)=>void;selectDay:(date:string,task:string)=>void;nextDay?:string;versionChangeToken?:number;batchId?:string;setBatch?:(id:string)=>void};
type Action={title:string;action:string;extra?:Record<string,unknown>;advice?:Advice};

export default function SimulationBusiness({holdLive,day,until,setUntil,stage,task,slot,theme,navigate,selectTask,selectSlot,selectDay,nextDay,batchId,setBatch,versionChangeToken}:Props){
 const mode=stage==='review'?'review':'plan';
 const [selections,setSelections]=useState(()=>({plan:sessionStorage.getItem(replayStorageKey('sim-plan:'+day))||'',review:sessionStorage.getItem(replayStorageKey('sim-review:'+day))||''}));
 const selected=selections[mode];
 const setSelected=(id:string,target:'plan'|'review'=mode)=>{sessionStorage.setItem(replayStorageKey('sim-'+target+':'+day),id);setSelections(prior=>({...prior,[target]:id}));};
 const [revision,setRevision]=useState(0),[candidateId,setCandidateId]=useState(''),[view,setView]=useState('as_of'),[action,setAction]=useState<Action|null>(null),[reason,setReason]=useState(''),[value,setValue]=useState(''),[comment,setComment]=useState(''),[kind,setKind]=useState('uncertain'),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[original,setOriginal]=useState<EvidenceItem|null>(null);
 const {binding,pin:pinPrediction,clear:clearPredictionBinding,scopeChanged}=usePredictionBinding(day,until,batchId);
 const boundVersion=binding?.version||'',boundCandidate=binding?.candidate||'';
 const [caseConditions,setCaseConditions]=useState('');
 const [knowledgeMode,setKnowledgeMode]=useState('as_known'),[baselineIds,setBaselineIds]=useState<Record<string,string>>({}),[automaticEnabled,setAutomaticEnabled]=useState(true),[followLatest,setFollowLatest]=useState(true);
 const pendingArchiveSelection=useRef('');
 const contextParams=new URLSearchParams({day,...cutoffQuery(until),view_mode:view,knowledge_mode:knowledgeMode,task_id:task,...(batchId?{batch_id:batchId}:{}),...(baselineIds[task]?{baseline_id:baselineIds[task]}:{})});if(boundVersion){contextParams.set('plan_version_id',boundVersion);if(boundCandidate)contextParams.set('candidate_id',boundCandidate);}
 const state=useResource<SimContext>(day&&until?'/api/v1/simulation/context?'+contextParams:null,revision,liveMode?5000:30000);
 const detail=useResource<Detail>(selected?'/api/v1/simulation/plans/'+encodeURIComponent(selected):null,revision);
 const data=state.data?.day===day&&cutoffMatches(state.data.cutoff_at||state.data.until,until)&&(!batchId||state.data.scope?.batch_id===batchId)?state.data:null;
 const d=!detail.loading&&detail.data?.version.id===selected&&detail.data.version.day===day&&(mode!=='review'||detail.data.archives.length>0)?detail.data:null;
 const tasks=data?.tasks||[],current=tasks.find(t=>t.id===task)||tasks.find(t=>t.id===(stage==='intraday'?'pv_intraday_reference':'pv_day_ahead_reference'))||tasks[0];
 const scopeClock=new Date(cutoffQuery(until).cutoff_at||day+'T'+until+':00+08:00').getTime();
 const planReady=tasks.some(t=>t.points.some(p=>new Date(p.target_start).getTime()>=scopeClock&&(!p.logical_cutoff||new Date(p.logical_cutoff).getTime()<=scopeClock)));
 const candidate=d?.candidates.find(c=>c.id===candidateId)||d?.candidates[0];
 const originalUntil=d?.version.logical_cutoff;const cutoffMismatch=!!originalUntil&&(!cutoffMatches(originalUntil,until)||!!d?.scope&&!!data?.scope&&d.scope.batch_id!==data.scope.batch_id);
 const archived=!!d?.archives.length;const isLatest=!d||d.version.version===Math.max(...d.versions.map(v=>v.version));

 useEffect(()=>{setAction(null);setBaselineIds({});},[until]);
 const previousVersionToken=useRef(versionChangeToken);
 useEffect(()=>{if(previousVersionToken.current!==versionChangeToken){clearPredictionBinding();setSelected('','plan');setSelected('','review');previousVersionToken.current=versionChangeToken;}},[versionChangeToken]);
 useEffect(()=>{if(scopeChanged)setMessage('查看范围已变化，当前显示该范围的保存预测。');},[scopeChanged]);
 useEffect(()=>{if(!message)return;const timer=setTimeout(()=>setMessage(''),5000);return()=>clearTimeout(timer);},[message]);
 useEffect(()=>{if(!['forecast','intraday','raw'].includes(stage))clearPredictionBinding();},[stage]);
 useEffect(()=>{if(stage!=='review'||!data)return;const available=data.plans.filter(p=>p.archived);if(available.some(p=>p.id===selected)){pendingArchiveSelection.current='';return;}if(!!pendingArchiveSelection.current&&pendingArchiveSelection.current===selected||!selected&&!available.length)return;const next=available[0];setSelected(next?.id||'','review');if(next){setUntil(cutoffLocal(next.logical_cutoff));if(next.batch_id)setBatch?.(next.batch_id);}},[stage,data?.plans,selected]);
 useEffect(()=>{if(action){if(action.action==='configure_automatic'){setAutomaticEnabled(data?.runtime?.configuration?.enabled!==0);setFollowLatest(data?.runtime?.configuration?.follow_latest!==0);}setReason('');setValue(action.advice?(action.advice.reference_value??action.advice.prediction).toString():'');setError('');}},[action]);
 function open(action:string,title:string,extra?:Record<string,unknown>,advice?:Advice){holdLive?.();if(data?.capabilities?.edit===false||['archive','confirm_review'].includes(action)&&data?.capabilities?.confirm===false){setMessage('当前账号没有此操作权限，可继续查看已保存资料。');return;}if(action==='plan'&&!planReady){setMessage('当前信息截止后没有可用于新方案的保存预测时段，请调整查看时间。');return;}setAction({action,title,extra,advice});}
 async function submit(){
  if(!action||busy)return;setBusy(true);setError('');
  try{
   const objectAction=['revise','archive','review','confirm_review'].includes(action.action);
   const changes=action.advice?[{point_id:action.advice.point_id,reference_value:Number(value),reason:reason.trim()}]:undefined;
   const out=await request<{version_id?:string;archive_id?:string;review_id?:string}>('/api/v1/simulation/commands',{action:action.action,day,...cutoffQuery(until),knowledge_mode:(objectAction&&d?.scope?d.scope.knowledge_mode==='retrospective_learning'?'retrospective_learning':'as_known':action.action==='configure_automatic'?'as_known':knowledgeMode),baseline_ids:baselineIds,...(d?.scope&&['revise','archive','review','confirm_review'].includes(action.action)?{batch_id:d.scope.batch_id}:data?.scope?{batch_id:data.scope.batch_id}:{}),...(action.action==='configure_automatic'?{automatic_enabled:automaticEnabled,follow_latest:followLatest}:{}),reason:reason.trim(),key:requestKey(),...action.extra,...(changes?{changes}:{}),...(action.action==='confirm_review'?{text:comment.trim(),case_kind:kind,case_conditions:caseConditions.trim()}:{})});
   if(out.version_id)setSelected(out.version_id,'plan');if(action.action==='archive'){pendingArchiveSelection.current=selected;setSelected(selected,'review');}setCandidateId('');setRevision(n=>n+1);setMessage(action.action==='plan'?'方案已生成':action.action==='revise'?'新版本已保存':action.action==='archive'?'方案已归档':action.action==='review'?'实际已配对':action.action==='confirm_review'?'复盘意见已保存':action.action==='predict'?(replaySession?'已核对当前模拟输入的预测结果':'推理任务已排队'):action.action==='configure_automatic'?'自动目标已保存':'任务已重新排队');
   const target=['configure_automatic','retry_task'].includes(action.action)?stage:['archive','review','confirm_review'].includes(action.action)?'review':action.action==='predict'?stage==='intraday'?'intraday':'forecast':'plan';navigate(target);setAction(null);
  }catch(e){setError(businessText((e as Error).message));}finally{setBusy(false);}
 }
 function modify(t:string,s:number){
  if(!d||!candidate){open('plan','形成分析方案');return;}
  const item=candidate.advice.find(a=>a.task_id===t&&a.slot===s);
  if(!item){setMessage('当前方案未包含这个任务和时段，请核对方案覆盖范围。');return;}
  if(cutoffMismatch){setMessage('请先恢复到方案保存截止，再修改参考值。');return;}
  open('revise','修改 '+item.name+' '+simTime(item)+' 的人工参考',{version_id:selected},item);
 }
 const [showNotes,setShowNotes]=useState(false);
 const plans=data?.plans||[];
 const eligiblePlans=plans.filter(p=>stage!=='review'||p.archived);
 function chooseSavedVersion(id:string,target:'plan'|'review'=mode){
  const item=plans.find(p=>p.id===id)||d?.versions.find(v=>v.id===id);
  if(target==='review'&&id&&!plans.some(p=>p.id===id&&p.archived)){target='plan';navigate('plan');}
  setSelected(id,target);setCandidateId('');
  if(item){setUntil(cutoffLocal(item.logical_cutoff));const source='batch_id' in item?item.batch_id:d?.scope?.batch_id;if(source)setBatch?.(source as string);}
 }
 const ready=tasks.filter(t=>t.points.length).length;
 const backcasts=useResource<Backcasts>(!replaySession&&!liveMode&&data&&!ready&&['overview','forecast','intraday'].includes(stage)?'/api/v1/simulation/historical-backcasts?'+new URLSearchParams({day,...(data.scope?{batch_id:data.scope.batch_id}:{})}):null,0,30000);
 const hasBackcasts=!!backcasts.data?.tasks.length;
 const preparation=useViewedPredictions(data,!hasBackcasts&&['overview','forecast','intraday'].includes(stage)&&view==='as_of'&&!boundVersion,()=>setRevision(n=>n+1));
 const earlyRange=!!data&&!ready&&!hasBackcasts&&!boundVersion&&['overview','forecast','intraday'].includes(stage)&&cutoffLocal(until)<earliestPredictionTime(day);

 return <div className="simulation-business">

  <Status loading={state.loading} error={state.error}/>{message&&<p className="simulation-operation-message" role="status">{message}</p>}
  {state.error&&binding&&<p className="simulation-scope-notice">这份保存预测暂不能按当前范围读取。<button onClick={()=>{clearPredictionBinding();setBatch?.('');}}>返回当前可用预测</button></p>}
  {(preparation.notice||earlyRange)&&<p className="simulation-prediction-preparation" role="status" aria-live="polite">{preparation.notice||'当前信息截止早于 '+day+' 的预测可用时间：'+earliestPredictionTime(day).replace('T',' ')+'。'}{(preparation.tooEarly||earlyRange)&&<button onClick={()=>setUntil(day+'T12:00')}>按业务日12:00查看</button>}</p>}
  {data&&hasBackcasts?<HistoricalBackcasts data={backcasts.data!} task={task} selectTask={selectTask} theme={theme}/>:data&&<>
   {['overview','forecast','intraday'].includes(stage)&&<div className="simulation-page-toolbar"><div className="simulation-toolbar-context">{['forecast','intraday'].includes(stage)&&<nav className="desktop-view-tabs" aria-label="实际值查看范围"><button aria-pressed={view==='as_of'} onClick={()=>setView('as_of')}>截至可见</button><button disabled={!!replaySession} title={replaySession?'模拟输入按到达时刻提供，完整实际需先推进时钟':undefined} aria-pressed={view==='historical'} onClick={()=>setView('historical')}>事后复盘</button></nav>}{['raw','overview'].includes(stage)&&view==='historical'&&<button onClick={()=>setView('as_of')}>返回截至可见</button>}<button className="simulation-text-button" onClick={()=>setShowNotes(true)}>数据口径</button></div><div className="business-page-actions">{!liveMode&&['forecast','intraday'].includes(stage)&&<button disabled={!data} onClick={()=>open('predict','运行所选日的现有模型')}>执行预测</button>}{['forecast','intraday','plan'].includes(stage)&&<button className={stage==='plan'?'':'primary-button'} disabled={!planReady||view==='historical'} title={view==='historical'?'返回按查看时刻核对后再形成方案':undefined} onClick={()=>open('plan','形成分析方案')}>{stage==='plan'?'新建方案':'形成方案'}</button>}{stage==='overview'&&<button className="primary-button" onClick={()=>navigate('forecast','pv_day_ahead_reference')}>核对预测</button>}{stage==='review'&&<button onClick={()=>navigate('plan')}>查看方案</button>}</div></div>}
   {stage==='raw'&&<SimulationData theme={theme} day={day} until={until} slot={slot} selectSlot={selectSlot} navigate={navigate} notes={()=>setShowNotes(true)} batchId={data.scope?.batch_id} cutoffLocked={!!boundVersion||!!replaySession} alignCutoff={()=>setUntil(day+'T12:00')}/>}
   {stage==='overview'&&<SimulationOverview data={data} theme={theme} navigate={navigate} choosePlan={p=>{chooseSavedVersion(p.id,p.archived?'review':'plan');navigate(p.archived?'review':'plan');}}/>}
   {['forecast','intraday'].includes(stage)&&<>{data.prediction_binding&&<div className="simulation-mismatch"><strong>第{data.prediction_binding.version}版方案 · {data.scope?.source_name||'保存来源'} · 保存预测</strong><span>截止 {data.prediction_binding.until}</span><button onClick={()=>{clearPredictionBinding();setBatch?.('');}}>返回当前保存预测</button></div>}<SimulationPrediction key={current?.id} day={day} until={until} view={view} task={current} all={tasks} comparison={data.price_comparison} slot={slot} selectTask={selectTask} selectSlot={selectSlot} theme={theme} modify={d&&!archived&&!cutoffMismatch&&isLatest?modify:undefined} editableSlots={candidate?.advice.filter(a=>a.task_id===current?.id&&a.run_id===current?.run_id).map(a=>a.slot)} navigate={navigate} selectDay={selectDay} batchId={data.scope?.batch_id} bound={!!boundVersion} selectBaseline={id=>setBaselineIds(values=>({...values,[current.id]:id}))}/></>}
   {['plan','review'].includes(stage)&&<>
    <div className="simulation-plan-select"><label>{stage==='review'?'归档与复盘对象':'当前方案'}<BusinessSelect aria-label="当前业务方案" value={selected} onChange={e=>chooseSavedVersion(e.target.value)}><option value="">{stage==='review'&&!eligiblePlans.length?'尚无已归档方案':'请选择保存方案'}</option>{eligiblePlans.map(p=><option key={p.id} value={p.id}>{cutoffLocal(p.logical_cutoff).replace('T',' ')} · 第{p.version}版 · {p.archived?'已归档':'待确认'} · {p.source_name||'保存来源'} · {stamp(p.created_at)}</option>)}{d&&!eligiblePlans.some(p=>p.id===d.version.id)&&<option value={d.version.id}>第{d.version.version}版 · 保存历史版本</option>}</BusinessSelect></label><div className="business-page-actions"><button className="simulation-text-button" onClick={()=>setShowNotes(true)}>数据口径</button>{stage==='plan'?<button disabled={!planReady} onClick={()=>open('plan','形成分析方案')}>新建方案</button>:<button onClick={()=>navigate('plan')}>查看方案</button>}</div></div><Status loading={detail.loading||!!selected&&!d&&detail.refreshing} error={detail.error}/>
    {selected&&detail.error&&<p className="simulation-scope-notice"><button onClick={()=>setSelected('')}>返回本日方案列表</button></p>}
    {!selected&&<Panel title={stage==='review'?eligiblePlans.length?'尚未选择归档方案':'当前业务日尚无归档方案':'尚未选择方案'}><p>{stage==='review'?eligiblePlans.length?'请选择上方保存的归档对象。':'方案确认归档后，才能按固定版本配对实际并复盘。':'选择已有方案，或点击“新建方案”。'}</p>{stage==='review'&&<button onClick={()=>navigate('plan')}>查看待确认方案</button>}<button onClick={()=>navigate('forecast')}>核对当前预测</button></Panel>}
    {d&&cutoffMismatch&&<div className="simulation-mismatch" role="status"><strong>当前查看截止 {cutoffLocal(until).replace('T',' ')}，这份方案保存于 {cutoffLocal(originalUntil||'').replace('T',' ')}</strong><p>原方案继续按保存时的数值展示。修改、归档和复盘操作前请恢复其截止。</p><button onClick={()=>{setUntil(cutoffLocal(originalUntil!));if(d?.scope)setBatch?.(d.scope.batch_id);}}>恢复到方案信息截止</button><button onClick={()=>open('plan','按当前截止形成新方案')}>按当前截止新建方案</button></div>}
    {d&&<SimulationPlanView chooseVersion={chooseSavedVersion} detail={d} stage={stage} task={current?.id||task} slot={slot} theme={theme} candidateId={candidateId} chooseCandidate={setCandidateId} selectTask={selectTask} selectSlot={selectSlot} disabled={cutoffMismatch||(stage==='plan'&&!isLatest)} archived={archived} open={open} modify={modify} original={setOriginal} nextAnalysis={nextDay?()=>selectDay(nextDay,'pv_day_ahead_reference'):undefined} curve={a=>{setUntil(cutoffLocal(d.version.logical_cutoff));if(d.scope)setBatch?.(d.scope.batch_id);setSelected(selected,'plan');if(d.archives.length)setSelected(selected,'review');pinPrediction({version:selected,candidate:candidate?.id||'',batch:d.scope?.batch_id||data.scope?.batch_id||'',cutoff:d.version.logical_cutoff});navigate(a.task_id.includes('intraday')?'intraday':'forecast',a.task_id,a.slot);}}/>}

   </>}

   {stage==='runtime'&&<p>当前权限：{data.capabilities?.edit===false?'仅查看':'可创建和修改研究对象'} · {data.capabilities?.confirm===false?'不可确认归档':'可人工确认归档'}</p>}
   {stage!=='raw'&&<SimulationRuntime inline={stage==='runtime'} navigate={navigate} day={day} until={until} batchId={data.scope?.batch_id} knowledgeMode={knowledgeMode} configure={()=>open('configure_automatic','设置自动推理目标')} retry={id=>open('retry_task','重试已有任务',{task_id:id})}/>}
  </>}
  {showNotes&&<SimulationDialog title="数据口径" close={()=>setShowNotes(false)}><dl className="simulation-methods"><div><dt>数据来源</dt><dd>已有21列山东区域公开历史数据，按原尺度保留，不代表实际场站生产数据；没有天气、设备及真实发布时间。</dd></div><div><dt>业务时点</dt><dd>业务日期是预测目标日，查看时刻是该日的历史模拟信息范围，不是模型出具时间；右侧另列预测时点。信息截止包含日期与时间；模型只能在其冻结输入合同满足后执行。不把事后偏差当作日前已知。</dd></div><div><dt>截至可见</dt><dd>实际观测按一小时模拟延迟展示。截止后才可用的预测不参与当前方案；尚无实际的时段不计算误差。</dd></div><div><dt>事后对照</dt><dd>展示后来实际，仅用于研究复盘，不改变预测和方案的输入截止。</dd></div><div><dt>价格与价差</dt><dd>日前价取原生小时值，实时价取四个完整季度均值。{data?.price_notice}</dd></div><div><dt>历史日历</dt><dd>各日最新保存的同任务预测，与主图按同一批次、粒度和查看时刻匹配实际值；归档复盘仍保留自己的配对快照。每日模型可能不同，不代表同模型的统一历史评估。</dd></div><div><dt>预计电量</dt><dd>按区间平均功率×时长估算，非真实计量。源文件预测、本模型预测、实际与人工参考分别保留。</dd></div><div><dt>依据与规则</dt><dd>背景数值不是模型贡献。政策引用不等于规则适用；缺少真实依据的费用、容量不自动补值。</dd></div></dl></SimulationDialog>}
  {action&&<SimulationDialog title={action.title} close={()=>{if(!busy)setAction(null);}}><div className="simulation-action-body"><p>{day} · 信息截止 {cutoffLocal(until).replace('T',' ')}。操作人使用当前登录身份。</p>{action.action==='plan'&&<label>经验使用方式<select aria-label="方案经验使用方式" value={knowledgeMode} onChange={e=>setKnowledgeMode(e.target.value)}><option value="as_known">只用信息截止前已知经验</option><option value="retrospective_learning">回顾研究：允许事后已确认经验</option></select></label>}{action.action==='configure_automatic'&&<><label><input type="checkbox" checked={automaticEnabled} onChange={e=>setAutomaticEnabled(e.target.checked)}/>启用自动目标</label><label><input type="checkbox" checked={followLatest} onChange={e=>setFollowLatest(e.target.checked)}/>跟随现有文件最新业务日</label><p>自动使用现有输入文件的最新版本，只运行数值模型，不代替人工形成、修改、归档或确认方案。</p></>}{action.advice&&<><p>模型原值 {fmt(action.advice.prediction,2)} · 当前采用 {fmt(action.advice.reference_value??action.advice.prediction,2)} {action.advice.unit.replace('CNY','元')}</p><label>人工参考值<input type="number" value={value} onChange={e=>setValue(e.target.value)}/></label>{value&&Number.isFinite(Number(value))&&<p>修改后相对模型差量 {fmt(Number(value)-action.advice.prediction,2)} {action.advice.unit.replace('CNY','元')}</p>}</>}{action.action==='confirm_review'&&<><label>本次结论<select value={kind} onChange={e=>setKind(e.target.value)}><option value="uncertain">尚不确定</option><option value="supported">本次对照支持</option><option value="counterexample">本次对照不支持</option></select></label><label>适用条件补充<textarea value={caseConditions} onChange={e=>setCaseConditions(e.target.value)} placeholder="默认限定本来源、任务和归档窗口；可补充适用情形"/></label><label>复盘意见<textarea value={comment} onChange={e=>setComment(e.target.value)}/></label></>}<label>本次操作依据<textarea value={reason} onChange={e=>setReason(e.target.value)} placeholder="说明为什么执行本次操作"/></label>{error&&<p role="alert">{error}</p>}<button className="primary-button" disabled={busy||!reason.trim()||(!!action.advice&&(!value||!Number.isFinite(Number(value))))||(action.action==='confirm_review'&&!comment.trim())} onClick={()=>void submit()}>{busy?'正在保存…':action.action==='revise'?'另存版本并重算差值':action.action==='archive'?'确认方案并归档':action.action==='predict'?'运行已有模型':'确认执行'}</button></div></SimulationDialog>}
  {original&&<EvidenceOriginalDialog evidence={original} close={()=>setOriginal(null)}/>}
 </div>;
}
