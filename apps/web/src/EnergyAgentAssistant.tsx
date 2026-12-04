import {useState} from 'react';
import {useResource,fmt} from './api';
import {Pages} from './EnergyDetail';
import {agentCompletion,type AgentStep} from './energyAgentPresentation';
import './styles/energy-agent.css';

type Agent={id:string;status:string;problem?:string|null;steps:AgentStep[];result:{agent:{native_tool_calls:number;workflow_tool_calls:number}}|null};

export function AgentResult({data}:{data:Agent}){
 const [page,setPage]=useState(0),completion=agentCompletion(data),pages=Math.max(1,Math.ceil(data.steps.length/5)),current=Math.min(page,pages-1);
 return <section className="energy-agent-business-trace" aria-label="本版本实际核查记录">
  <header><h3>本版本实际核查记录</h3><span data-tone={completion.tone}>{completion.label}</span></header>
  {(completion.unfinished.length>0||data.problem)&&<div className="energy-agent-incomplete"><b>未完成项</b><p>{completion.unfinished.map(s=>s.name).join('、')||data.problem}</p></div>}
  {completion.missing.length>0&&<p className="energy-agent-trace-note">已核对但缺资料：{completion.missing.map(s=>s.name).join('、')}</p>}
  <ol>{data.steps.slice(current*5,current*5+5).map((step,i)=><li key={i}><header><b>{step.name}</b><span>{step.state}</span></header>{step.facts.slice(0,3).map((f,j)=><p key={j}>{f.name}{f.value!==null?'：'+fmt(f.value)+' '+f.unit:''}</p>)}{step.selection&&<small>{step.selection}</small>}</li>)}</ol>
  {!data.steps.length&&<p className="energy-agent-trace-note">当前版本尚无返回的核查记录。</p>}
  {data.steps.length>5&&<Pages page={current} pages={pages} total={data.steps.length} set={setPage}/>}
 </section>;
}

export function PlanAgentTrace({planId}:{planId:string}){
 const r=useResource<Agent|{status:string;message:string}>('/api/v1/energy/plans/'+encodeURIComponent(planId)+'/agent');
 if(r.error)return <p className="energy-error" role="alert">{r.error}</p>;
 if(!r.data)return <p role="status">正在读取本版本核查记录…</p>;
 return 'steps' in r.data?<AgentResult key={r.data.id} data={r.data}/>:<p className="energy-empty">{r.data.message}</p>;
}
