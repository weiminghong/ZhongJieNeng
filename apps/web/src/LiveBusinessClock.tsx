import {useEffect,useState} from 'react';
import {request} from './api';
import BusinessSelect from './BusinessSelect';
import {Status} from './components';
import './styles/live-business-clock.css';
export type ContinuousClock={clock_at:string;day:string;cutoff_at:string;observed_until:string;state:string;period_seconds:number;server_epoch:number;next_due_epoch:number|null;can_control:boolean;tick_state:string;history:{id:string;simulated_at:string;ordinal:number;target_day:string}[]};
const text=(v:string)=>v.slice(0,16).replace('T',' ');
export default function LiveBusinessClock({data,following,until,choose,changed}:{data:ContinuousClock;following:boolean;until:string;choose:(day:string,cutoff:string,follow:boolean)=>void;changed:()=>void}){
 const [now,setNow]=useState(Date.now()),[offset,setOffset]=useState(0),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer);},[]);
 useEffect(()=>setOffset(data.server_epoch*1000-Date.now()),[data.server_epoch]);
 const remain=data.next_due_epoch?Math.max(0,Math.ceil(data.next_due_epoch-(now+offset)/1000)):null;
 const value=following?'current':data.history.find(h=>text(h.simulated_at)===text(until))?.id||'saved';
 async function control(){setBusy(true);setError('');try{await request('/api/v1/replay/live/control',{action:data.state==='paused'?'resume':'pause',reason:data.state==='paused'?'用户在主工作台继续连续数据推进':'用户在主工作台暂停连续数据推进'});changed();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className="live-business-clock" aria-label="连续预测业务时间"><div><strong>模拟时间 {text(data.clock_at)}</strong><span>{data.state==='paused'?'已暂停':data.state==='finished'?'资料已播完，保留记录':'后台持续运行'} · 观测至 {text(data.observed_until)}</span></div><label>预测记录<BusinessSelect aria-label="连续预测记录" value={value} onChange={e=>{const h=data.history.find(h=>h.id===e.target.value);choose(h?.target_day||data.day,h?.simulated_at||data.cutoff_at,!h);}}><option value="current">跟随后台最新预测</option>{value==='saved'&&<option value="saved" disabled>保存方案的固定预测</option>}{data.history.map(h=><option value={h.id} key={h.id}>{text(h.simulated_at)} · 第{h.ordinal}轮</option>)}</BusinessSelect></label><span className="live-clock-cadence">每15分钟一轮{remain!==null?' · 下轮 '+Math.floor(remain/60)+'分'+String(remain%60).padStart(2,'0')+'秒':''}</span>{!following&&<span className="live-clock-held">本页固定 {text(until)}</span>}{data.can_control&&data.state!=='finished'&&<button disabled={busy} onClick={()=>void control()}>{data.state==='paused'?'继续推进':'暂停推进'}</button>}<a href="/?data_mode=historical&source=market%3Ashandong&tab=overview">历史研究</a>{data.tick_state==='failed'&&<p role="alert">本轮预测未完成，保留上轮成功结果，后台稍后重试。</p>}<Status error={error}/></section>;
}
