import {useState} from 'react';
import {useResource,stamp} from './api';
import {Status} from './components';
import BusinessTable from './BusinessTable';
import SimulationDialog from './SimulationDialog';
import {cutoffQuery} from './simulationTime';
import type {RuntimeState} from './simulationTypes';
const stateName=(s:string)=>({queued:'等待执行',running:'正在推理',succeeded:'已保存',failed:'等待重试',blocked:'需要处理'}[s]||'待核对');
export default function SimulationRuntime({day,until,batchId,knowledgeMode,configure,retry}:{day:string;until:string;batchId?:string;knowledgeMode:string;configure:()=>void;retry:(id:string)=>void}){
 const [open,setOpen]=useState(false);
 const query=new URLSearchParams({day,...cutoffQuery(until),knowledge_mode:knowledgeMode,...(batchId?{batch_id:batchId}:{})});
 const state=useResource<RuntimeState>(day&&until.includes('T')?'/api/v1/simulation/tasks?'+query:null,0,5000);
 const d=state.data,auto=d?.automatic;
 const fresh=!!d?.checked_at&&Date.now()-Date.parse(d.checked_at)<120000;
 const label=!d?.enabled?'自动推理未启用':auto?.error?'自动检查需要处理':!fresh?'自动任务状态待核':auto?.input_state==='blocked'?'缺少可用模型或基线':auto?.input_state==='partially_ready'?'部分自动任务需要处理':auto?.enabled===false?'自动任务未启用':auto?.input_state==='input_unchanged'?'输入未变，沿用保存结果':'已检查当前输入';
 return <><div className="simulation-runtime-line"><span>{label}</span>{auto?.day&&<span>自动目标 {auto.day}</span>}<button className="simulation-text-button" onClick={()=>setOpen(true)}>任务状态</button><button className="simulation-text-button" onClick={configure}>自动目标设置</button></div>{open&&<SimulationDialog title="模型任务状态" close={()=>setOpen(false)}><Status loading={state.loading} error={state.error}/><p>当前目标日 {day} · 信息截止 {until.replace('T',' ')}</p>{d?.checked_at&&<p>最近自动检查 {stamp(d.checked_at)}</p>}<div className="table-wrap"><BusinessTable><thead><tr><th>任务</th><th>状态</th><th>最近结果</th><th>更新时间</th><th>操作</th></tr></thead><tbody>{d?.tasks.map(t=><tr key={t.id}><td>{t.name}</td><td>{stateName(t.state)}</td><td>{t.message||'—'}{t.result.revised_points!==undefined?' · 修订'+t.result.revised_points+'点':''}</td><td>{stamp(t.updated_at)}</td><td>{['failed','blocked'].includes(t.state)?<button onClick={()=>{setOpen(false);retry(t.id);}}>重试任务</button>:'—'}</td></tr>)}</tbody></BusinessTable></div>{d&&!d.tasks.length&&<p>当前范围没有队列任务；页面上的既有保存参考仍可查阅。</p>}{auto?.blocked?.filter(b=>b.category!=='outside_stage').map((b,i)=><p key={i}><strong>{b.name}</strong>：{b.reason}</p>)}</SimulationDialog>}</>;
}
