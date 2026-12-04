import {useState} from 'react';
import {operationKey,request} from './api';
import type {EContext} from './energyTypes';
import './styles/energy-simulation-clock.css';
export default function EnergySimulationClock({ctx,canControl,changed}:{ctx:EContext;canControl:boolean;changed:()=>void}){
 const sim=ctx.simulation;const [busy,setBusy]=useState(false),[error,setError]=useState('');if(!sim)return null;
 const state=sim.current_state||sim.state;
 async function retry(){if(!sim||busy)return;setBusy(true);setError('');try{await request('/api/v1/energy/simulations/'+encodeURIComponent(sim.id)+'/retry',{key:operationKey(),payload:{expected_revision:sim.current_revision??sim.revision}});changed();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <div className="energy-simulation-clock"><span role="status">{sim.wall_clock?'每日自动预测 · 下次更新 '+sim.wall_clock.next_update_at.slice(11,16):'预测记录'} · {state==='queued'?'模型计算中':state==='blocked'?'预测条件缺项':state==='failed'?'本次处理未完成':state==='ended'?'当天模拟已结束':'按北京时间运行'}</span>{canControl&&['failed','blocked'].includes(state)&&<button disabled={busy} onClick={()=>void retry()}>重试本次预测</button>}{error&&<span role="alert">{error}</span>}</div>;
}
