import {useEffect,useRef,useState} from 'react';
import {operationKey,request,useResource} from './api';
import {EnergyLine,type Line} from './EnergyCharts';
import {moduleName} from './EnergyDetail';
import type {EContext,Module} from './energyTypes';
import './styles/energy-analysis-entry.css';

type Entry={state:string;message:string;phase_name:string;requested_context_key:string;plan_id?:string;job_id?:string;scope:{source_id:string;day:string;cutoff:string;mode:string;purpose:string;module:Module}};

export default function EnergyAnalysisEntry({ctx,module,selected,choose,ready,back}:{ctx:EContext;module:Module;selected:string;choose:(start:string)=>void;ready:(id:string)=>void;back:()=>void}){
 const identity=JSON.stringify([ctx.context_key,ctx.bundle_id,module]);
 return <EntryPanel key={identity} ctx={ctx} module={module} selected={selected} choose={choose} ready={ready} back={back}/>;
}

function EntryPanel({ctx,module,selected,choose,ready,back}:Parameters<typeof EnergyAnalysisEntry>[0]){
 const [entry,setEntry]=useState<Entry|null>(null),[revision,setRevision]=useState(0),[error,setError]=useState('');
 const onReady=useRef(ready),delivered=useRef(''),attempt=useRef<{retry:boolean;key:string}|null>(null);onReady.current=ready;
 const intraday=module.endsWith('update'),power=module.startsWith('pv');
 const task=useResource<{state:string;message:string;plan_id?:string;scope?:{source_id:string;day:string;cutoff:string;mode:string}}>(entry?.job_id?'/api/v1/energy/tasks/'+encodeURIComponent(entry.job_id):null,0,1800);
 useEffect(()=>{
  const controller=new AbortController();let alive=true;setError('');setEntry(null);
  const retry=revision>0;if(!attempt.current||attempt.current.retry!==retry)attempt.current={retry,key:operationKey()};
  const payload={source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode,context_key:ctx.context_key,module,...(ctx.bundle_id?{bundle_id:ctx.bundle_id}:{}),...(retry?{retry:true}:{})};
  void request<Entry>('/api/v1/energy/analysis-workspace',{key:attempt.current.key,payload},controller.signal).then(result=>{
   if(!alive||controller.signal.aborted)return;
   if(result.requested_context_key!==ctx.context_key||result.scope.source_id!==ctx.source_id||result.scope.day!==ctx.day||Date.parse(result.scope.cutoff)!==Date.parse(ctx.cutoff)||result.scope.mode!==ctx.mode||result.scope.module!==module||result.scope.purpose!==(module.endsWith('update')?'intraday':'day_ahead'))throw new Error('返回分析与当前预测范围不同，未切换到其他对象。');
   setEntry(result);if(result.plan_id&&result.state==='ready'){delivered.current=result.plan_id;onReady.current(result.plan_id);}
  }).catch(e=>{if(alive&&!controller.signal.aborted)setError((e as Error).message);});
  return()=>{alive=false;controller.abort();};
 },[revision]);
 useEffect(()=>{
  if(!task.data||!entry?.job_id)return;
  if(task.data.scope&&(['source_id','day','mode'].some(k=>task.data!.scope![k as 'source_id'|'day'|'mode']!==ctx[k as 'source_id'|'day'|'mode'])||Date.parse(task.data.scope.cutoff)!==Date.parse(ctx.cutoff))){setError('任务回执与当前范围不同，原结果保留。');return;}
  if(task.data.state==='succeeded'&&task.data.plan_id&&delivered.current!==task.data.plan_id){delivered.current=task.data.plan_id;onReady.current(task.data.plan_id);}
 },[task.data,entry?.job_id]);
 const failed=!!error||!!task.error||entry?.state==='failed'||task.data?.state==='failed';
 const missing=entry?.state==='missing_predictions'||entry?.state==='permission_required';
 const lines:Line[]=[...(intraday?[{name:'日前基线',style:'reference' as const,values:ctx.points.map(p=>p.predictions[power?'pv_day':'price_day']?.value??null)}]:[]),{name:intraday?'当前日内参考':'日前预测',style:'model',tone:power?(intraday?'update':'power'):'price',values:ctx.points.map(p=>p.predictions[power?(intraday?'pv_update':'pv_day'):(intraday?'price_update':'price_day')]?.value??null)}];
 return <section className="energy-section energy-analysis-entry" aria-label="量价分析工作区"><header><div><h2>{intraday?'日内量价分析':'日前量价分析'}</h2><p>{ctx.day} · {ctx.mode==='reconstruction'?'读取原保存预测':'按严格信息截止核验'} · {moduleName[module]}</p></div><button onClick={back}>返回预测核对</button></header>
  <div className="energy-analysis-status" role={failed?'alert':'status'}><strong>{failed?'本轮分析尚未完成':missing?'当前不能形成量价建议':entry?.state==='ready'?'正在打开保存分析':'量价结果已就位，正在核对风险与依据'}</strong><p>{error||task.error||task.data?.message||entry?.message||'系统按当前预测轮次和业务阶段整理建议，无需填写任务说明。'}</p>{failed&&<button onClick={()=>{attempt.current=null;setRevision(n=>n+1);}}>重试本轮分析</button>}</div>
  <EnergyLine label="分析中固定量价参考" labels={ctx.points.map(p=>p.hour)} selected={selected.slice(11,16)} unit={power?'MW':'美元/MWh'} lines={lines} height={300} onPoint={i=>ctx.points[i]&&choose(ctx.points[i].start)}/>
  <div className="energy-analysis-sources">{ctx.coverage.filter(c=>intraday||c.key.endsWith('day')).map(c=><span key={c.key}><b>{c.name}</b>{c.count}/{c.expected} 小时</span>)}</div>
 </section>;
}
