import {useState,useEffect} from 'react';
import {fmt,request,useResource,stamp} from './api';
import {Status} from './components';
import Chart,{baseOption,color} from './Chart';
import BusinessSelect from './BusinessSelect';
import BusinessTable from './BusinessTable';
import SimulationDialog from './SimulationDialog';
import type {Theme} from './types';
import './styles/january-live-prediction.css';
type Point={slot:number;start:string;end:string;prediction:number;actual:number|null;error:number|null;actual_state:string;origin:string};
type Task={key:string;name:string;unit:string;hourly:boolean;intraday:boolean;model_name:string|null;called:boolean;new_points:number;same_numeric_input:boolean;called_at:string|null;paired_points:number;missing_actual_points:number;call_reason:string;mae:number|null;points:Point[]};
type Tick={id:string;ordinal:number;simulated_at:string;target_day:string;created_at:string};
type Context={state:string;tick_state:string;message:string;start_at:string;end_day:string;period_seconds:number;simulated_at:string;observed_until:string;next_due_epoch:number|null;server_epoch:number;selected_tick:Tick|null;history:Tick[];tasks:Task[];events:{state:string;step:string;message:string;created_at:string}[];notice:string};
type Inputs={task_name:string;model_name:string;information_cutoff:string;features:{name:string;value:number|null}[];notice:string};
const names:Record<string,string>={rt_price_day_ahead_reference:'实时电价',pv_day_ahead_reference:'光伏日前',pv_intraday_reference:'光伏日内',da_price_reference:'日前小时电价',prebid_spread_reference:'申报前价差',intraday_spread_reference:'日内价差'};
function actualText(p:Point,unit=''){return p.actual===null?(p.actual_state==='source_missing'?'源文件缺值':'尚未揭示'):fmt(p.actual,2)+(unit?' '+unit:'');}
function clock(s:string){return s.slice(0,16).replace('T',' ');}
function origin(p:Point){return p.origin==='revised'?'本轮日内输出':p.origin==='issued_prediction'?'此前已发预测，保持原值':p.origin==='unsupported_baseline'?'输入不足，沿用日前':p.origin==='executed_baseline'?'历史时段的日前参考':'本轮调用日前模型';}
export default function JanuaryLivePrediction(){
 const [mode,setMode]=useState('current'),[selected,setSelected]=useState(''),[key,setKey]=useState('pv_intraday_reference'),[slot,setSlot]=useState<number|null>(null),[revision,setRevision]=useState(0),[inputSelection,setInputSelection]=useState<{tick:string;task:string;slot:number}|null>(null),[traceOpen,setTraceOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false),[wall,setWall]=useState(Date.now()),[offset,setOffset]=useState(0);
 const resource=useResource<Context>('/api/v1/replay/live/context'+(mode==='history'&&selected?'?tick_id='+encodeURIComponent(selected):''),revision,5000);
 const d=resource.data,task=d?.tasks.find(t=>t.key===key)||d?.tasks[0];
 const p=task?.points.find(p=>p.slot===slot)||task?.points.find(p=>p.start>=(d?.selected_tick?.simulated_at||''))||task?.points[0];
 const input=useResource<Inputs>(inputSelection?'/api/v1/replay/live/inputs?'+new URLSearchParams({tick_id:inputSelection.tick,task_id:inputSelection.task,slot:String(inputSelection.slot)}):null,revision);
 useEffect(()=>{const id=setInterval(()=>setWall(Date.now()),1000);return()=>clearInterval(id);},[]);
 useEffect(()=>{if(d?.server_epoch)setOffset(d.server_epoch*1000-Date.now());},[d?.server_epoch]);
 useEffect(()=>{setSlot(null);setInputSelection(null);},[key,selected,mode,d?.selected_tick?.target_day]);
 const remaining=d?.next_due_epoch?Math.max(0,Math.ceil(d.next_due_epoch-(wall+offset)/1000)):null;
 async function control(){if(!d||busy)return;setBusy(true);setError('');try{await request('/api/v1/replay/live/control',{action:d.state==='paused'?'resume':'pause',reason:d.state==='paused'?'用户继续一月连续预测模拟':'用户暂停一月模拟时间推进'});setRevision(v=>v+1);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 const theme:Theme=document.documentElement.dataset.theme==='high-contrast-light'?'high-contrast-light':'standard-light';
 return <main className="january-live">
  <header className="january-live-heading"><div><strong>中节能</strong><h1>一月连续预测</h1><span>公开历史数据模拟</span></div><a href="/">返回业务工作台</a></header>
  <Status loading={resource.loading} error={resource.error}/>
  {d&&<>
   <section className="january-live-clock">
    <div><span>模拟业务时间</span><strong>{d.simulated_at?clock(d.simulated_at):'正在启动'}</strong><p>{d.state==='running'?'持续运行':d.state==='paused'?'已暂停推进':d.state==='finished'?'已有资料已播完，服务继续待命':'准备中'}</p></div>
    <dl><div><dt>更新节奏</dt><dd>每15分钟推进15分钟</dd></div><div><dt>下一轮</dt><dd>{remaining===null?'等待启动':remaining===0?'等待本轮调度':Math.floor(remaining/60)+'分'+String(remaining%60).padStart(2,'0')+'秒'}</dd></div><div><dt>当前观测揭示到</dt><dd>{d.observed_until?clock(d.observed_until):'等待数据'}</dd></div></dl>
    {['running','paused'].includes(d.state)&&<button type="button" disabled={busy} onClick={()=>void control()}>{d.state==='paused'?'继续运行':'暂停推进'}</button>}
   </section>
   {error&&<p role="alert">{error}</p>}
   {d.tick_state==='failed'&&<p role="alert">{d.message}；原预测保留，系统稍后重试。</p>}
   <nav className="workspace-section-tabs" aria-label="连续预测记录"><button aria-current={mode==='current'?'page':undefined} onClick={()=>setMode('current')}>当前六项预测</button><button aria-current={mode==='history'?'page':undefined} onClick={()=>{setSelected(d.selected_tick?.id||'');setMode('history');}}>历史预测与实绩</button></nav>
   {mode==='history'&&<label className="january-live-history">保存的预测版本<BusinessSelect aria-label="连续预测历史版本" value={selected||d.selected_tick?.id||''} onChange={e=>setSelected(e.target.value)}>{d.history.map(h=><option key={h.id} value={h.id}>{clock(h.simulated_at)} · 第{h.ordinal}轮</option>)}</BusinessSelect></label>}
   <p className="january-live-range">使用已有2026年1月资料，范围至 {d.end_day||'1月14日'}。每轮由智能体准备输入、调用现有权重、保存结果；没有训练或新增采集。</p>
   <div className="january-live-task-tabs">{d.tasks.map(t=><button type="button" key={t.key} aria-pressed={task?.key===t.key} onClick={()=>setKey(t.key)}><strong>{names[t.key]||t.name}</strong><span>{t.points.length}/{t.hourly?24:96}点 · {t.called?'本轮已调用':t.points.length?'本轮无可计算新点':'等待执行'}</span></button>)}</div>
   {task&&task.points.length>0?<div className="january-live-grid">
    <section className="january-live-chart"><header><h2>{task.name}</h2><span>{task.unit} · {d.selected_tick?clock(d.selected_tick.simulated_at):''}</span></header>
     <p>{task.model_name} · 生成于 {task.called_at?stamp(task.called_at):'尚未调用'}{task.same_numeric_input?' · 本次实际重算，数值输入与前次相同':''}</p>
     {!task.called&&<p role="status">{task.call_reason}</p>}
     {task.missing_actual_points>0&&<p role="status">已到可见时点但源文件缺值：{task.missing_actual_points}点。保留缺失，不能用于误差评价。</p>}
     <p>当前已配对 {task.paired_points}/{task.points.length} 点；平均绝对误差 {task.mae===null?'尚无可用实际':fmt(task.mae,2)+' '+task.unit}，仅描述本版同点对照。</p>
     <Chart theme={theme} label="当前和历史保存预测与已揭示实际" onPoint={index=>{const row=task.points[index];if(row)setSlot(row.slot);}} option={()=>({...baseOption(),grid:{left:65,right:24,top:45,bottom:40},xAxis:{type:'category',data:task.points.map(p=>p.start.slice(11,16))},yAxis:{type:'value',name:task.unit,scale:true},series:[{name:mode==='history'?'本版历史预测':'当前保存预测',type:'line',symbol:'none',lineStyle:{width:3,color:color('primary')},data:task.points.map(p=>p.prediction)},{name:'当前已揭示实际',type:'line',symbol:'none',lineStyle:{type:'dashed',color:color('data')},data:task.points.map(p=>p.actual)}]})}/>
     <p className="january-live-note">未到模拟可见时点的实际值留空。日内只更新输入齐备的点，其他未来点延续日前基线，已发预测保持原值。</p>
    </section>
    {p&&<aside className="january-live-point" aria-label="连续预测所选时段"><h2>{p.start.slice(11,16)}—{p.end.slice(11,16)}</h2><dl><div><dt>保存预测</dt><dd>{fmt(p.prediction,2)} {task.unit}</dd></div><div><dt>已揭示实际</dt><dd>{actualText(p,task.unit)}</dd></div><div><dt>预测误差</dt><dd>{p.error===null?'等待实际值':fmt(p.error,2)+' '+task.unit}</dd></div><div><dt>预测来源</dt><dd>{origin(p)}</dd></div><div><dt>本轮新计算点</dt><dd>{task.new_points}个</dd></div></dl><button onClick={()=>d.selected_tick&&setInputSelection({tick:d.selected_tick.id,task:task.key,slot:p.slot})}>查看本次实际输入</button><p>模型预测与实际对照分别保存，过去预测不被新一轮覆盖。</p></aside>}
   </div>:<p className="research-empty">{d.message||'第一轮模型正在准备，结果生成后自动显示。'}</p>}
   {task&&task.points.length>0&&<section className="january-live-table"><h2>逐时段预测与实际</h2><BusinessTable><thead><tr><th>时段</th><th>模型预测 / {task.unit}</th><th>当前已揭示实际</th><th>采用方式</th><th>操作</th></tr></thead><tbody>{task.points.map(row=><tr key={row.slot}><td data-label="时段">{row.start.slice(11,16)}—{row.end.slice(11,16)}</td><td data-label={"预测 / "+task.unit}>{fmt(row.prediction,2)}</td><td data-label="已揭示实际">{actualText(row)}</td><td data-label="采用方式">{origin(row)}</td><td data-label="操作"><button onClick={()=>setSlot(row.slot)}>定位</button></td></tr>)}</tbody></BusinessTable></section>}
   <section className="january-live-agent"><h2>本轮运行记录</h2><p>实际调用 {d.tasks.filter(t=>t.called).length} 项 · 保留参考 {d.tasks.filter(t=>!t.called&&t.points.length).length} 项</p><button onClick={()=>setTraceOpen(true)}>查看本轮执行记录</button></section>
  </>}
  {traceOpen&&<SimulationDialog title="本轮执行记录" close={()=>setTraceOpen(false)}><ol className="january-live-trace">{(d?.events||[]).slice().reverse().map((ev,i)=><li key={i}><span>{stamp(ev.created_at)}</span><strong>{names[ev.step.split(':')[1]]||'本轮调度'}</strong><p>{ev.message}</p></li>)}</ol></SimulationDialog>}
  {inputSelection!==null&&<SimulationDialog title="本轮模型实际输入" close={()=>setInputSelection(null)}><Status loading={input.loading} error={input.error}/>{input.data&&<div className="january-live-inputs"><p>{input.data.task_name} · 输入截止 {clock(input.data.information_cutoff)}</p><p>{input.data.model_name} · {input.data.notice}</p><BusinessTable><thead><tr><th>历史输入与派生特征</th><th>实际数值</th></tr></thead><tbody>{input.data.features.map((f,i)=><tr key={i}><td>{f.name}</td><td>{f.value===null?'缺失，由既有模型合同处理':fmt(f.value,4)}</td></tr>)}</tbody></BusinessTable></div>}</SimulationDialog>}
 </main>;
}
