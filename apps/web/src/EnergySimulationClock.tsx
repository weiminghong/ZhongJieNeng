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
 async function act(kind:'control'|'retry'|'start'){
  if(!sim||busy)return;const expected=sim.id;setBusy(true);setError('');
  try{
   await request(kind==='start'?'/api/v1/energy/simulations/start':`/api/v1/energy/simulations/${encodeURIComponent(expected)}/${kind}`,
    {key:operationKey(),payload:kind==='start'?{source_id:ctx.source_id,restart:true}:kind==='control'?{paused:!sim.paused,expected_revision:sim.current_revision??sim.revision}:{expected_revision:sim.current_revision??sim.revision}});
   if(identity.current===expected){setConfirm(false);changed();}
  }catch(e){if(identity.current===expected)setError((e as Error).message);}finally{if(identity.current===expected)setBusy(false);}
 }
 return <div className="energy-simulation-clock"><span role="status">第{sim.round}轮 · {running==='queued'?'正在处理当前时点':running==='blocked'?'预测条件缺项':running==='failed'?'本次处理未完成':running==='ended_incomplete'?'本轮结束，部分预测未完成':running==='ended'?'本轮已结束':sim.paused?'已暂停':'逐时推进'}</span>
  {canControl&&<><button disabled={busy} onClick={()=>void act('control')}>{sim.paused?'继续仿真':'暂停推进'}</button>{['failed','blocked'].includes(running)&&<button disabled={busy} onClick={()=>void act('retry')}>重试本时点</button>}<button disabled={busy} onClick={()=>setConfirm(v=>!v)}>新一轮</button></>}
  {confirm&&<div className="energy-simulation-confirm"><span>重新从日前截止开始计算，保留本轮所有记录。</span><button disabled={busy} onClick={()=>void act('start')}>确认开始新一轮</button><button disabled={busy} onClick={()=>setConfirm(false)}>取消</button></div>}
  {error&&<span role="alert">{error}</span>}
 </div>;
}
