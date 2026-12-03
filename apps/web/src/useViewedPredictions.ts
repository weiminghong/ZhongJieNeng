import {useEffect,useRef,useState} from 'react';
import {request} from './api';
import {businessText} from './presentation';
import {cutoffLocal,cutoffQuery} from './simulationTime';
import {requestKey} from './requestKey';
import type {SimContext} from './simulationTypes';

type Queued={tasks:{state:string}[];blocked:{name:string;reason:string;category?:string}[]};
type Progress={signature:string;pending:boolean;message:string};
export function viewedPredictionTasks(data:SimContext){
 const sameDay=(data.cutoff_at||'').slice(0,10)===data.day;
 return data.tasks.filter(t=>!t.id.includes('intraday')||sameDay).filter(t=>t.points.length<t.expected).map(t=>t.id).sort();
}
export function earliestPredictionTime(day:string){return new Date(new Date(day+'T00:00:00Z').getTime()-86400000).toISOString().slice(0,10)+'T09:00';}

export default function useViewedPredictions(data:SimContext|null,active:boolean,refresh:()=>void){
 const attempts=useRef(new Set<string>()),refreshRef=useRef(refresh);refreshRef.current=refresh;
 const [progress,setProgress]=useState<Progress>({signature:'',pending:false,message:''});
 const day=data?.day||'',cutoff=data?.cutoff_at||'',batch=data?.scope?.batch_id||'';
 const missing=data?viewedPredictionTasks(data):[];
 const signature=[batch,day,cutoff,missing.join(',')].join('|');
 const replay=new URLSearchParams(location.search).has('replay_session')||new URLSearchParams(location.search).get('data_mode')==='live';
 const enabled=active&&!replay&&!!data?.capabilities?.edit&&!data.prediction_binding&&!!missing.length;
 const tooEarly=!!day&&!!cutoff&&cutoffLocal(cutoff)<earliestPredictionTime(day);
 const jobs=data?.runtime?.tasks.filter(t=>missing.includes(t.task_id))||[];
 const queued=jobs.some(t=>['queued','running','failed'].includes(t.state));
 const blocked=jobs.filter(t=>t.state==='blocked');
 const queueKey=jobs.map(t=>t.id+':'+t.state).sort().join('|');
 useEffect(()=>{
  if(!enabled||tooEarly||queued||blocked.length||attempts.current.has(signature))return;
  let cancelled=false;const controller=new AbortController();
  const timer=window.setTimeout(()=>{
   attempts.current.add(signature);setProgress({signature,pending:true,message:''});
   void request<Queued>('/api/v1/simulation/commands',{action:'predict',day,...cutoffQuery(cutoff),batch_id:batch,task_ids:missing,reason:'按用户当前查看日期自动补齐已有模型预测；不训练、不生成或确认方案',key:requestKey()},controller.signal).then(out=>{
    if(cancelled)return;
    const pending=out.tasks.some(t=>['queued','running','failed'].includes(t.state));
    const reasons=[...new Set(out.blocked.filter(b=>b.category!=='outside_stage').map(b=>businessText(b.reason)))];
    setProgress({signature,pending,message:pending?'':reasons.join('；')});refreshRef.current();
   }).catch(error=>{if(!cancelled)setProgress({signature,pending:false,message:businessText((error as Error).message)});});
  },500);
  return()=>{cancelled=true;window.clearTimeout(timer);controller.abort();};
 },[enabled,tooEarly,signature,queued,queueKey]);
 const pending=enabled&&!tooEarly&&!blocked.length&&(queued||progress.signature===signature&&progress.pending);
 useEffect(()=>{if(!pending)return;const timer=window.setInterval(()=>refreshRef.current(),2000);return()=>window.clearInterval(timer);},[pending]);
 if(!enabled)return {pending:false,tooEarly:false,notice:''};
 if(tooEarly)return {pending:false,tooEarly:true,notice:'信息截止早于现有模型可预测时间：'+earliestPredictionTime(day).replace('T',' ')+'。'};
 if(blocked.length)return {pending:false,tooEarly:false,notice:[...new Set(blocked.map(t=>businessText(t.message)))].join('；')};
 return {pending,tooEarly:false,notice:pending?'正在补齐 '+day+' 的预测，结果将自动显示。':progress.signature===signature?progress.message:''};
}
