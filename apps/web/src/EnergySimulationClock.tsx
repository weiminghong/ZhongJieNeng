import {useRef,useState} from 'react';
import {operationKey,request} from './api';
import type {EContext} from './energyTypes';
import './styles/energy-simulation-clock.css';

export default function EnergySimulationClock({ctx,canControl,changed}:{ctx:EContext;canControl:boolean;changed:()=>void}){
 const sim=ctx.simulation;
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[confirm,setConfirm]=useState(false);
 const identity=useRef(sim?.id);identity.current=sim?.id;
 if(!sim)return null;
 const running=sim.current_state||sim.state;
 async function act(kind:'retry'|'start'){
  if(!sim||busy)return;const expected=sim.id;setBusy(true);setError('');
  try{
   await request(kind==='start'?'/api/v1/energy/simulations/start':`/api/v1/energy/simulations/${encodeURIComponent(expected)}/${kind}`,
    {key:operationKey(),payload:kind==='start'?{source_id:ctx.source_id,restart:true,confirmed:true}:{expected_revision:sim.current_revision??sim.revision}});
   if(identity.current===expected){setConfirm(false);changed();}
  }catch(e){if(identity.current===expected)setError((e as Error).message);}finally{if(identity.current===expected)setBusy(false);}
 }
 return <div className="energy-simulation-clock" aria-label="预测运行操作"><span role="status">{running==='queued'?'正在计算预测':running==='blocked'?'预测资料缺项':running==='failed'?'预测未完成':running==='ended_incomplete'?'当天模拟已结束，部分预测未完成':running==='ended'?'当天模拟已结束':sim.paused?'模拟已暂停':'模拟正在逐时运行'}</span>
  {canControl&&<>{['failed','blocked'].includes(running)&&<button disabled={busy} onClick={()=>void act('retry')}>重试失败的预测</button>}{!confirm&&<button disabled={busy} onClick={()=>setConfirm(true)}>重新模拟这一天</button>}</>}
  {confirm&&<div className="energy-simulation-confirm"><p>重新计算{ctx.day}的日前预测和日内修正。已有预测、人工修改与已归档方案继续保留，不会自动替换采用值。</p><button disabled={busy} onClick={()=>void act('start')}>确认重新模拟</button><button disabled={busy} onClick={()=>setConfirm(false)}>取消</button></div>}
  {error&&<span role="alert">{error}</span>}
 </div>;
}
