import {useEffect,useState} from 'react';
import {fmt,request,useResource,stamp} from './api';
import BusinessSelect from './BusinessSelect';
import BusinessTable from './BusinessTable';
import SimulationDialog from './SimulationDialog';
import {Status} from './components';
import {businessText} from './presentation';
import {replayBusinessUrl} from './replayContext';
import './styles/replay.css';

type Catalog={capabilities:{write:boolean};dates:string[];sessions:{id:string;day:string;clock:string;state:string;created_at:string}[];fields:{key:string;name:string;unit:string}[]};
type Snapshot={session:{id:string;target_day:string;start_at:string;end_at:string};clock:{clock_at:string;state:string};stage:string;released:number;total_events:number;notice:string;tasks:{id:string;name:string;intraday:boolean;points:unknown[];expected:number;new_points:number;message:string}[];events:{seq:number;day:string;slot:number;available_at:string;kind:string;reason:string;values:{name:string;field:string;value:number|null;unit:string}[]}[]};
const slotTime=(n:number)=>`${String(Math.floor(n/4)).padStart(2,'0')}:${String(n%4*15).padStart(2,'0')}`;
const clockText=(s:string)=>s.slice(0,16).replace('T',' ');
const idempotency=()=>crypto.randomUUID();

export default function ReplayWorkbench(){
 const query=new URLSearchParams(location.search);
 const [mode,setMode]=useState(query.has('session')||query.get('mode')==='historical'?'historical':'live');
 useEffect(()=>{if(mode==='live')location.replace('/?data_mode=live&source=market%3Ashandong&tab=overview');},[mode]);
 function choose(value:string){setMode(value);history.replaceState(null,'','/replay?mode='+value);}
 return <><nav className="live-mode-tabs" aria-label="实时预测模拟方式"><button aria-current={mode==='live'?'page':undefined} onClick={()=>choose('live')}>一月连续预测</button><button aria-current={mode==='historical'?'page':undefined} onClick={()=>choose('historical')}>单日历史场景</button></nav>{mode==='live'?<p role="status">正在进入主工作台的连续预测模式…</p>:<HistoricalReplay/>}</>;
}
function HistoricalReplay(){
 const [revision,setRevision]=useState(0),[sid,setSid]=useState(()=>new URLSearchParams(location.search).get('session')||sessionStorage.getItem('cecep-replay-session')||''),[day,setDay]=useState(''),[seed,setSeed]=useState('0'),[speed,setSpeed]=useState<15|60|240>(60),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[injecting,setInjecting]=useState(false),[field,setField]=useState('pv_actual'),[injectDay,setInjectDay]=useState(''),[arrival,setArrival]=useState(''),[slot,setSlot]=useState(0),[value,setValue]=useState(''),[reason,setReason]=useState('');
 const catalog=useResource<Catalog>('/api/v1/replay/catalog',revision);
 const state=useResource<Snapshot>(sid?'/api/v1/replay/sessions/'+sid:null,revision,3000);
 const d=state.data?.session.id===sid?state.data:null,canWrite=!!catalog.data?.capabilities.write;
 useEffect(()=>{if(sid){sessionStorage.setItem('cecep-replay-session',sid);history.replaceState(null,'','/replay?session='+encodeURIComponent(sid));}setInjecting(false);},[sid]);
 useEffect(()=>{if(!message)return;const timer=setTimeout(()=>setMessage(''),6000);return()=>clearTimeout(timer);},[message]);
 async function create(random:boolean){
  if(busy||!canWrite)return;setBusy(true);setError('');
  try{if(!random&&(!day||!catalog.data?.dates.includes(day)))throw Error('请选择满足现有模型与历史窗口的日期。');const out=await request<{id:string}>('/api/v1/replay/sessions',{day:random?null:day,seed:Number(seed),key:idempotency()});setSid(out.id);setRevision(n=>n+1);setMessage('模拟输入已准备，可进入原业务工作台核对预测。');}catch(e){setError(businessText((e as Error).message));}finally{setBusy(false);}
 }
 async function act(action:string,extra:Record<string,unknown>={}){
  if(!d||busy||!canWrite)return;setBusy(true);setError('');
  try{const out=await request<{session_id?:string}>('/api/v1/replay/sessions/'+sid+'/commands',{action,key:idempotency(),expected_clock:d.clock.clock_at,...extra});if(out.session_id)setSid(out.session_id);setRevision(n=>n+1);setInjecting(false);setMessage(action==='inject'?'模拟观测已追加；到达后参与对应输入。':'模拟输入时刻已更新。');}catch(e){setError(businessText((e as Error).message));}finally{setBusy(false);}
 }
 function openInput(){if(!d)return;setError('');setValue('');setReason('');setInjectDay(d.session.target_day);setArrival(d.clock.clock_at.slice(0,16));setInjecting(true);}
 return <main className="replay-page">
  <header className="replay-top"><div><strong>中节能</strong><span>模拟数据接入</span><b>独立输入范围</b></div><a href="/">返回普通业务</a></header>
  <section className="replay-setup"><h1>模拟数据接入</h1><p>把已有历史数据按到达时刻逐步送入。预测分析、方案修改、归档和复盘继续在原业务工作台完成。</p><div className="replay-setup-fields"><label>目标业务日<input type="date" value={day} min={catalog.data?.dates[0]} max={catalog.data?.dates.at(-1)} onChange={e=>setDay(e.target.value)}/></label><label>随机种子<input type="number" min="0" max="2147483647" value={seed} onChange={e=>setSeed(e.target.value)}/></label><button disabled={busy||!canWrite} onClick={()=>void create(true)}>随机选历史场景</button><button disabled={busy||!canWrite||!day} onClick={()=>void create(false)}>按选定日期创建</button></div><Status loading={catalog.loading} error={catalog.error}/><p className="replay-note">随机的是历史日期，预测由已有模型计算。日前从目标日前一日09:00准备；这是当前模型输入条件，不是官方申报时刻。</p></section>
  {!!catalog.data?.sessions.length&&<label className="replay-session-select">保存的模拟输入<BusinessSelect value={sid} onChange={e=>setSid(e.target.value)}><option value="">选择已有会话</option>{catalog.data.sessions.map(s=><option key={s.id} value={s.id}>{s.day} · {clockText(s.clock)} · {s.state==='playing'?'播放中':s.state==='finished'?'已结束':'暂停'} · {stamp(s.created_at)}</option>)}</BusinessSelect></label>}
  <Status loading={state.loading} error={state.error}/>{error&&<p className="replay-error" role="alert">{error}</p>}{message&&<p className="replay-message" role="status">{message}</p>}
  {d&&<><section className="replay-time"><div className="replay-time-heading"><div><small>模拟时钟 · {d.stage}</small><strong>{clockText(d.clock.clock_at)}</strong><span>目标业务日 {d.session.target_day}</span></div>{d.clock.state==='playing'?<button disabled={busy||!canWrite} onClick={()=>void act('pause')}>暂停后进入业务工作台</button>:<a className="replay-business-link" href={replayBusinessUrl(sid,d.session.target_day,d.clock.clock_at)}>进入业务工作台 →</a>}</div><div className="replay-controls"><label>播放倍率<select value={speed} onChange={e=>setSpeed(Number(e.target.value) as 15|60|240)}><option value="15">每秒15分钟</option><option value="60">每秒1小时</option><option value="240">每秒4小时</option></select></label><button disabled={busy||!canWrite||d.clock.state==='finished'} onClick={()=>void act(d.clock.state==='playing'?'pause':'play',{speed})}>{d.clock.state==='playing'?'暂停':'播放'}</button><button disabled={busy||!canWrite||d.clock.state!=='paused'} onClick={()=>void act('advance',{minutes:15})}>推进15分钟</button><button disabled={busy||!canWrite||d.clock.state!=='paused'} onClick={()=>void act('next_event')}>下一到达事件</button><button disabled={busy||!canWrite||d.clock.state!=='paused'} onClick={()=>void act('advance',{minutes:1440})}>推进一天</button><button disabled={busy||!canWrite||d.clock.state!=='paused'} onClick={openInput}>录入模拟观测</button><button disabled={busy||!canWrite||d.clock.state!=='finished'} onClick={()=>void act('next_day')}>下一业务日</button></div><p>已到达 {d.released}/{d.total_events} 条事件 · 观测模拟延迟一小时。推进时调用已有模型，未到达数据不会提前进入分析。</p></section>
  <section className="replay-handoff"><h2>接回现有业务流程</h2><p>运行数据 → 日前预测核对 → 日内跟踪 → 量价方案 → 复盘与证据</p><p className="replay-note">进入工作台后保留当前目标日和查看时刻。模拟结果单独保存；返回本页推进输入，再继续同一批业务。</p><div className="replay-task-state">{d.tasks.filter(t=>!t.intraday||d.stage!=='日前准备').map(t=><div key={t.id}><span>{t.name}</span><strong>{t.points.length}/{t.expected}</strong><small>{t.intraday?'本次新修订 '+t.new_points+' 个时段':t.message}</small></div>)}</div></section>
  <section className="replay-table"><h2>最近到达的数据</h2><p>保留公开原值。人工录入另记为模拟输入，可以在主工作台核对有效值及原件。</p><BusinessTable><thead><tr><th>业务区间</th><th>到达时刻</th><th>来源</th><th>数据</th><th>说明</th></tr></thead><tbody>{d.events.flatMap(ev=>ev.values.map(v=><tr key={ev.seq+v.field}><td>{ev.day} {slotTime(ev.slot)}—{slotTime(ev.slot+1)}</td><td>{clockText(ev.available_at)}</td><td>{ev.kind==='manual'?'人工模拟值':'已有公开原值'}</td><td>{v.name} {fmt(v.value,2)} {v.unit}</td><td>{ev.reason}</td></tr>))}</tbody></BusinessTable>{!d.events.length&&<p>本阶段尚无新到达事件，已有历史窗口用于日前准备。</p>}</section>
  <footer className="replay-note">未连接真实场站实时消息流；模拟不代表真实经营记录。</footer></>}
  {injecting&&d&&<SimulationDialog title="录入模拟观测" close={()=>{if(!busy)setInjecting(false);}}><div className="replay-form"><p>追加到当前模拟输入，使用登录身份留痕；不改写公开原件。</p><label>业务日期<input type="date" min={d.session.start_at.slice(0,10)} max={d.session.target_day} value={injectDay} onChange={e=>setInjectDay(e.target.value)}/></label><label>区间开始<input type="time" step="900" value={slotTime(slot)} onChange={e=>{const [h,m]=e.target.value.split(':').map(Number);setSlot(h*4+m/15);}}/></label><label>观测字段<BusinessSelect value={field} onChange={e=>setField(e.target.value)}>{catalog.data?.fields.map(f=><option key={f.key} value={f.key}>{f.name} · {f.unit}</option>)}</BusinessSelect></label><label>模拟到达时间<input type="datetime-local" step="900" value={arrival} onChange={e=>setArrival(e.target.value)}/></label><label>观测值（留空表示缺失）<input type="number" step="any" value={value} onChange={e=>setValue(e.target.value)}/></label><label>录入说明<textarea value={reason} onChange={e=>setReason(e.target.value)}/></label><p>到达不得早于区间结束加一小时，也不能回写过去。</p>{error&&<p className="replay-error" role="alert">{error}</p>}<button className="primary-button" disabled={busy||!canWrite||!reason.trim()||!arrival} onClick={()=>void act('inject',{day:injectDay,slot,field,value:value===''?null:Number(value),arrival:arrival+':00+08:00',reason})}>{busy?'正在保存…':'追加模拟输入'}</button></div></SimulationDialog>}
 </main>;
}
