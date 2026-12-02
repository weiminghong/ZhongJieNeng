import SimulationData from './SimulationData';
import SimulationOverview from './SimulationOverview';
import SimulationPlanView from './SimulationPlanView';
import {useEffect,useState} from 'react';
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

type Props={day:string;until:string;setUntil:(v:string)=>void;stage:string;task:string;slot:number|null;theme:Theme;navigate:(stage:string,task?:string,slot?:number)=>void;selectTask:(v:string)=>void;selectSlot:(v:number)=>void;selectDay:(date:string,task:string)=>void;nextDay?:string};
type Action={title:string;action:string;extra?:Record<string,unknown>;advice?:Advice};

export default function SimulationBusiness({day,until,setUntil,stage,task,slot,theme,navigate,selectTask,selectSlot,selectDay,nextDay}:Props){
 const [revision,setRevision]=useState(0),[selected,setSelected]=useState(()=>sessionStorage.getItem('sim-plan:'+day)||''),[candidateId,setCandidateId]=useState(''),[view,setView]=useState('as_of'),[action,setAction]=useState<Action|null>(null),[reason,setReason]=useState(''),[value,setValue]=useState(''),[comment,setComment]=useState(''),[kind,setKind]=useState('uncertain'),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[original,setOriginal]=useState<EvidenceItem|null>(null),[boundVersion,setBoundVersion]=useState(''),[boundCandidate,setBoundCandidate]=useState('');
 const contextParams=new URLSearchParams({day,until,view_mode:view});if(boundVersion){contextParams.set('plan_version_id',boundVersion);if(boundCandidate)contextParams.set('candidate_id',boundCandidate);}
 const state=useResource<SimContext>(day?'/api/v1/simulation/context?'+contextParams:null,revision,30000);
 const detail=useResource<Detail>(selected?'/api/v1/simulation/plans/'+encodeURIComponent(selected):null,revision);
 const data=state.data?.day===day&&state.data.until===until?state.data:null;
 const d=!detail.loading&&detail.data?.version.id===selected&&detail.data.version.day===day?detail.data:null;
 const tasks=data?.tasks||[],current=tasks.find(t=>t.id===task)||tasks.find(t=>t.id===(stage==='intraday'?'pv_intraday_reference':'pv_day_ahead_reference'))||tasks[0];
 const candidate=d?.candidates.find(c=>c.id===candidateId)||d?.candidates[0];
 const originalUntil=d?.version.logical_cutoff.slice(11,16);const cutoffMismatch=!!originalUntil&&originalUntil!==until;
 const archived=!!d?.archives.length;const isLatest=!d||d.version.version===Math.max(...d.versions.map(v=>v.version));

 useEffect(()=>{setAction(null);},[until]);
 useEffect(()=>{if(!message)return;const timer=setTimeout(()=>setMessage(''),5000);return()=>clearTimeout(timer);},[message]);
 useEffect(()=>{if(!['forecast','intraday'].includes(stage)){setBoundVersion('');setBoundCandidate('');}},[stage]);
 useEffect(()=>{if(selected)sessionStorage.setItem('sim-plan:'+day,selected);},[selected,day]);
 useEffect(()=>{if(action){setReason('');setValue(action.advice?.reference_value?.toString()||'');setError('');}},[action]);
 function open(action:string,title:string,extra?:Record<string,unknown>,advice?:Advice){setAction({action,title,extra,advice});}
 async function submit(){
  if(!action||busy)return;setBusy(true);setError('');
  try{
   const changes=action.advice?[{point_id:action.advice.point_id,reference_value:Number(value),reason:reason.trim()}]:undefined;
   const out=await request<{version_id?:string;archive_id?:string;review_id?:string}>('/api/v1/simulation/commands',{action:action.action,day,until,reason:reason.trim(),key:requestKey(),...action.extra,...(changes?{changes}:{}),...(action.action==='confirm_review'?{text:comment.trim(),case_kind:kind}:{})});
   if(out.version_id)setSelected(out.version_id);setCandidateId('');setRevision(n=>n+1);setMessage(action.action==='plan'?'方案已生成':action.action==='revise'?'新版本已保存':action.action==='archive'?'方案已归档':action.action==='review'?'实际已配对':action.action==='confirm_review'?'复盘意见已保存':'预测已保存');
   const target=['archive','review','confirm_review'].includes(action.action)?'review':action.action==='predict'?'forecast':'plan';navigate(target);setAction(null);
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
 const ready=tasks.filter(t=>t.points.length).length;

 return <div className="simulation-business">

  <Status loading={state.loading} error={state.error}/>{message&&<p className="simulation-operation-message" role="status">{message}</p>}
  {data&&<>
   {['overview','forecast','intraday'].includes(stage)&&<div className="simulation-page-toolbar"><div className="simulation-toolbar-context">{['forecast','intraday'].includes(stage)&&<label><span className="sr-only">实际值查看范围</span><select aria-label="实际值查看范围" value={view} onChange={e=>setView(e.target.value)}><option value="as_of">按查看时刻核对</option><option value="historical">事后实绩复盘</option></select></label>}{['raw','overview'].includes(stage)&&view==='historical'&&<button onClick={()=>setView('as_of')}>返回截至可见</button>}<button className="simulation-text-button" onClick={()=>setShowNotes(true)}>数据口径</button></div><div className="business-page-actions">{['forecast','intraday'].includes(stage)&&<button disabled={!data} onClick={()=>open('predict','运行所选日的现有模型')}>执行预测</button>}{['forecast','intraday','plan'].includes(stage)&&<button className={stage==='plan'?'':'primary-button'} disabled={!ready||view==='historical'} title={view==='historical'?'返回按查看时刻核对后再形成方案':undefined} onClick={()=>open('plan','形成分析方案')}>{stage==='plan'?'新建方案':'形成方案'}</button>}{stage==='overview'&&<button className="primary-button" onClick={()=>navigate('forecast','pv_day_ahead_reference')}>核对预测</button>}{stage==='review'&&<button onClick={()=>navigate('plan')}>查看方案</button>}</div></div>}
   {stage==='raw'&&<SimulationData theme={theme} day={day} until={until} view={view} slot={slot} selectSlot={selectSlot} navigate={navigate} notes={()=>setShowNotes(true)}/>}
   {stage==='overview'&&<SimulationOverview data={data} theme={theme} navigate={navigate} choosePlan={p=>{setSelected(p.id);navigate(p.archived?'review':'plan');}}/>}
   {['forecast','intraday'].includes(stage)&&<>{data.prediction_binding&&<div className="simulation-mismatch"><strong>第{data.prediction_binding.version}版方案 · 保存预测</strong><span>截止 {data.prediction_binding.until}</span><button onClick={()=>{setBoundVersion('');setBoundCandidate('');}}>返回当前保存预测</button></div>}<SimulationPrediction key={current?.id} day={day} until={until} view={view} task={current} all={tasks} slot={slot} selectTask={selectTask} selectSlot={selectSlot} theme={theme} modify={d&&!archived&&!cutoffMismatch&&isLatest?modify:undefined} editableSlots={candidate?.advice.filter(a=>a.task_id===current?.id&&a.run_id===current?.run_id).map(a=>a.slot)} navigate={navigate} selectDay={selectDay}/></>}
   {['plan','review'].includes(stage)&&<>
    <div className="simulation-plan-select"><label>{stage==='review'?'归档与复盘对象':'当前方案'}<BusinessSelect aria-label="当前业务方案" value={selected} onChange={e=>{setSelected(e.target.value);setCandidateId('');}}><option value="">请选择保存方案</option>{plans.filter(p=>stage!=='review'||p.archived).map(p=><option key={p.id} value={p.id}>{p.logical_cutoff.slice(11,16)} · 第{p.version}版 · {p.archived?'已归档':'待确认'} · {stamp(p.created_at)}</option>)}</BusinessSelect></label><div className="business-page-actions"><button className="simulation-text-button" onClick={()=>setShowNotes(true)}>数据口径</button>{stage==='plan'?<button disabled={!ready} onClick={()=>open('plan','形成分析方案')}>新建方案</button>:<button onClick={()=>navigate('plan')}>查看方案</button>}</div></div><Status loading={detail.loading} error={detail.error}/>
    {!selected&&<Panel title={stage==='review'?'暂无所选归档':'尚未选择方案'}><p>{stage==='review'?'从上方选择已归档方案。':'选择已有方案，或点击“新建方案”。'}</p><button onClick={()=>navigate('forecast')}>核对当前预测</button></Panel>}
    {d&&cutoffMismatch&&<div className="simulation-mismatch" role="status"><strong>当前查看截止 {until}，这份方案保存于 {originalUntil}</strong><p>原方案继续按保存时的数值展示。修改、归档和复盘操作前请恢复其截止。</p><button onClick={()=>setUntil(originalUntil!)}>恢复到方案截止 {originalUntil}</button><button onClick={()=>open('plan','按当前截止形成新方案')}>按当前截止新建方案</button></div>}
    {d&&<SimulationPlanView detail={d} stage={stage} task={current?.id||task} slot={slot} theme={theme} candidateId={candidateId} chooseCandidate={setCandidateId} selectTask={selectTask} selectSlot={selectSlot} disabled={cutoffMismatch||(stage==='plan'&&!isLatest)} archived={archived} open={open} modify={modify} original={setOriginal} nextAnalysis={nextDay?()=>selectDay(nextDay,'pv_day_ahead_reference'):undefined} curve={a=>{setBoundVersion(selected);setBoundCandidate(candidate?.id||'');navigate(a.task_id.includes('intraday')?'intraday':'forecast',a.task_id,a.slot);}}/>}

   </>}

  </>}
  {showNotes&&<SimulationDialog title="数据口径" close={()=>setShowNotes(false)}><dl className="simulation-methods"><div><dt>数据来源</dt><dd>已有21列山东区域公开历史数据，按原尺度保留，不代表实际场站生产数据；没有天气、设备及真实发布时间。</dd></div><div><dt>业务时点</dt><dd>业务日期是预测目标日，查看时刻是该日的历史模拟信息范围，不是模型出具时间；右侧另列预测时点。当前不支持任意D-1查看截止，不把事后偏差当作日前已知。</dd></div><div><dt>截至可见</dt><dd>实际观测按一小时模拟延迟展示。截止后才可用的预测不参与当前方案；尚无实际的时段不计算误差。</dd></div><div><dt>事后对照</dt><dd>展示后来实际，仅用于研究复盘，不改变预测和方案的输入截止。</dd></div><div><dt>价格与价差</dt><dd>日前价取原生小时值，实时价取四个完整季度均值。{data?.price_notice}</dd></div><div><dt>历史日历</dt><dd>各日最新保存的同任务预测，与主图按同一批次、粒度和查看时刻匹配实际值；归档复盘仍保留自己的配对快照。每日模型可能不同，不代表同模型的统一历史评估。</dd></div><div><dt>预计电量</dt><dd>按区间平均功率×时长估算，非真实计量。源文件预测、本模型预测、实际与人工参考分别保留。</dd></div><div><dt>依据与规则</dt><dd>背景数值不是模型贡献。政策引用不等于规则适用；缺少真实依据的费用、容量不自动补值。</dd></div></dl></SimulationDialog>}
  {action&&<SimulationDialog title={action.title} close={()=>{if(!busy)setAction(null);}}><div className="simulation-action-body"><p>{day} · 当前截止 {until}。操作人使用当前登录身份。</p>{action.advice&&<><p>原模型预测 {fmt(action.advice.prediction,2)} {action.advice.unit.replace('CNY','元')}。修改只生成新的人工参考版本。</p><label>人工参考值<input type="number" value={value} onChange={e=>setValue(e.target.value)}/></label></>}{action.action==='confirm_review'&&<><label>本次结论<select value={kind} onChange={e=>setKind(e.target.value)}><option value="uncertain">尚不确定</option><option value="supported">本次对照支持</option><option value="counterexample">本次对照不支持</option></select></label><label>复盘意见<textarea value={comment} onChange={e=>setComment(e.target.value)}/></label></>}<label>本次操作依据<textarea value={reason} onChange={e=>setReason(e.target.value)} placeholder="说明为什么执行本次操作"/></label>{error&&<p role="alert">{error}</p>}<button className="primary-button" disabled={busy||!reason.trim()||(!!action.advice&&(!value||!Number.isFinite(Number(value))))||(action.action==='confirm_review'&&!comment.trim())} onClick={()=>void submit()}>{busy?'正在保存…':action.action==='revise'?'另存版本并重算差值':action.action==='archive'?'确认方案并归档':action.action==='predict'?'运行已有模型':'确认执行'}</button></div></SimulationDialog>}
  {original&&<EvidenceOriginalDialog evidence={original} close={()=>setOriginal(null)}/>}
 </div>;
}
