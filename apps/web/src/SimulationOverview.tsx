import {type CSSProperties} from 'react';
import useBusinessViewState from './useBusinessViewState';
import {ArrowUpRight} from 'lucide-react';
import {fmt,stamp} from './api';
import type {Theme} from './types';
import {simTime,simTaskName,type SimContext,type SimPlan,type SimTask,type SimPoint} from './simulationTypes';
import './styles/simulation-overview.css';

type Props={data:SimContext;theme:Theme;navigate:(page:string,task?:string,slot?:number)=>void;choosePlan:(plan:SimPlan)=>void};
const choices=[['pv_day_ahead_reference','光伏出力'],['da_price_reference','日前价格'],['prebid_spread_reference','申报前价差']];
const route=(task:string)=>task.includes('intraday')?'intraday':'forecast';
const finitePoints=(task:SimTask|undefined)=>task?.points.filter(p=>Number.isFinite(p.prediction))||[];
export function overviewExtrema(tasks:SimTask[]){
 const pv=tasks.find(t=>t.id==='pv_day_ahead_reference'),da=tasks.find(t=>t.id==='da_price_reference'),spread=tasks.find(t=>t.id==='prebid_spread_reference');
 const pick=(task:SimTask|undefined,compare:(a:SimPoint,b:SimPoint)=>boolean)=>finitePoints(task).reduce<SimPoint|null>((a,b)=>!a||compare(b,a)?b:a,null);
 return [{title:'光伏预测峰值',task:pv,point:pick(pv,(a,b)=>a.prediction>b.prediction),note:'保存光伏日前预测'},
  {title:'日前预测最低价',task:da,point:pick(da,(a,b)=>a.prediction<b.prediction),note:'原生小时口径'},
  {title:'预测价差绝对值最大',task:spread,point:pick(spread,(a,b)=>Math.abs(a.prediction)>Math.abs(b.prediction)),note:'实时减日前，保留正负'}];
}
export function overviewHours(task:SimTask|undefined){
 return Array.from({length:24},(_,hour)=>{
  const slots=task?.hourly?[hour*4+3]:[hour*4,hour*4+1,hour*4+2,hour*4+3];
  const points=slots.map(slot=>task?.points.find(p=>p.slot===slot));
  const complete=points.every(p=>p&&Number.isFinite(p.prediction));
  return {hour,value:complete?points.reduce((sum,p)=>sum+p!.prediction,0)/slots.length:null,slot:slots[0],count:points.filter(Boolean).length,expected:slots.length};
 });
}
export function overviewScale(values:(number|null)[]){
 const finite=values.filter((value):value is number=>value!==null&&Number.isFinite(value));
 if(!finite.length)return {low:0,high:1,step:1,ticks:[] as number[]};
 const lowest=Math.min(0,...finite),highest=Math.max(0,...finite),span=highest-lowest||1;
 const raw=span/5,power=10**Math.floor(Math.log10(raw));
 const step=([1,2,2.5,5,10].find(n=>n>=raw/power)||10)*power;
 const low=Math.floor(lowest/step)*step,high=Math.ceil((highest===lowest?lowest+1:highest)/step)*step;
 const ticks=Array.from({length:Math.round((high-low)/step)+1},(_,i)=>Number((low+i*step).toPrecision(12)));
 return {low,high,step,ticks};
}
function Sparkline({task,tone='primary'}:{task:SimTask|undefined;tone?:string}){
 const grid=task?.hourly?Array.from({length:24},(_,h)=>h*4+3):Array.from({length:96},(_,s)=>s);
 const values=grid.map(slot=>task?.points.find(p=>p.slot===slot)?.prediction??null),valid=values.filter((v):v is number=>v!==null&&Number.isFinite(v));
 const low=Math.min(0,...valid),high=Math.max(0,...valid),range=high-low||1;
 const sections:string[][]=[[]];values.forEach((value,i)=>{if(value===null||!Number.isFinite(value)){if(sections.at(-1)!.length)sections.push([]);}else sections.at(-1)!.push(`${4+i/(grid.length-1)*272},${54-(value-low)/range*44}`);});
 return <svg className="overview-sparkline" viewBox="0 0 280 62" role="img" aria-label={task?task.name+'小趋势':'暂无保存预测'} style={{'--overview-series':`var(--ce-color-${tone})`} as CSSProperties}><line x1="4" x2="276" y1={54-(0-low)/range*44} y2={54-(0-low)/range*44}/>{valid.length?sections.filter(s=>s.length).map((points,i)=><polyline key={i} points={points.join(' ')}/>):<text x="4" y="38">暂无保存预测</text>}</svg>;
}
export default function SimulationOverview({data,navigate,choosePlan}:Props){
 const [chartTask,setChartTask]=useBusinessViewState('overview-distribution:'+data.day,['pv_day_ahead_reference','da_price_reference','prebid_spread_reference'],'pv_day_ahead_reference');
 const [workspaceTab,setWorkspaceTab]=useBusinessViewState('overview-panel:'+data.day,['focus','tasks','records'],'focus');
 const task=data.tasks.find(t=>t.id===chartTask),extrema=overviewExtrema(data.tasks),hours=overviewHours(task);
 const pending=data.plans.filter(p=>p.is_latest&&!p.archived),waiting=data.plans.filter(p=>p.archived&&!p.reviews),recent=data.plans.filter(p=>p.is_latest).slice(0,4);
 const cutoff=data.scope?.information_cutoff||data.cutoff_at||data.day+'T'+data.until;
 const intradayStage=cutoff.slice(0,10)===data.day;
 const applicable=data.tasks.filter(t=>!t.id.includes('intraday')||intradayStage),incomplete=applicable.filter(t=>t.points.length<t.expected);
 const activeDeviation=data.attention.find(a=>a.task===chartTask),axis=overviewScale(hours.map(h=>h.value)),range=axis.high-axis.low;
 const position=(value:number)=>(axis.high-value)/range*120,zeroY=position(0);
 const axisDecimals=axis.step>=1?0:Math.min(4,Math.ceil(-Math.log10(axis.step))+1);
 const axisTitle=chartTask==='pv_day_ahead_reference'?'小时平均功率 / MW':chartTask==='da_price_reference'?'电价 / 元/MWh':'价差 / 元/MWh';
 const complete=applicable.length>0&&incomplete.length===0;
 const action=incomplete.length?{title:'先补齐当前预测',text:`当前阶段${incomplete.length}项任务覆盖未完整，进入任务核对已有模型与输入。`,label:'核对预测任务',run:()=>navigate(route(incomplete[0].id),incomplete[0].id)}:pending.length?{title:'参考方案待核对',text:'核对重点时段与依据，修改保留原模型值，确认后归档。',label:'进入方案核对',run:()=>choosePlan(pending[0])}:waiting.length?{title:'归档方案待复盘',text:'按保存方案与同区间实际配对，核对人工修改及缺失范围。',label:'进入归档复盘',run:()=>choosePlan(waiting[0])}:complete?{title:'预测已备齐',text:'可以核对重点时段，或按当前信息截止形成分析方案。',label:'查看量价方案',run:()=>navigate('plan')}:{title:'先核对已有数据',text:'当前范围尚无保存结果，先检查数据与可执行任务。',label:'查看运行数据',run:()=>navigate('raw')};
 const currentPlan=!incomplete.length?(pending[0]||waiting[0]):undefined;
 return <div className="simulation-overview overview-dashboard">
  <section className="overview-highlights" aria-label="所选日量价摘要">{extrema.map((item,i)=><button key={item.title} className="overview-highlight" disabled={!item.task||!item.point} onClick={()=>item.task&&item.point&&navigate('forecast',item.task.id,item.point.slot)}><span>{item.title}</span><strong>{fmt(item.point?.prediction,1)}<small>{item.task?.unit|| (i===0?'MW':'元/MWh')}</small></strong><p>{item.point?simTime(item.point)+' · '+(item.task?.hourly?'原生小时':'15分钟'):'暂无保存结果'}{item.task?' · '+item.task.points.length+'/'+item.task.expected+'点':''}</p><Sparkline task={item.task} tone={i===2?'warning':'primary'}/></button>)}</section>
  <nav className="overview-workspace-tabs" role="tablist" aria-label="首页工作分区">{[['focus','重点时段'],['tasks','六任务'],['records','最近方案与范围']].map(([id,name],index)=><button id={'overview-tab-'+id} key={id} role="tab" tabIndex={workspaceTab===id?0:-1} aria-selected={workspaceTab===id} aria-controls={'overview-panel-'+id} onClick={()=>setWorkspaceTab(id)} onKeyDown={event=>{const next=event.key==='ArrowRight'?(index+1)%3:event.key==='ArrowLeft'?(index+2)%3:event.key==='Home'?0:event.key==='End'?2:null;if(next!==null){event.preventDefault();setWorkspaceTab(['focus','tasks','records'][next]);(event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role=tab]')[next])?.focus();}}}>{name}</button>)}</nav>
  <div className="overview-workspace"><div className="overview-primary">
   <section className="overview-focus" role="tabpanel" id="overview-panel-focus" aria-labelledby="overview-tab-focus" hidden={workspaceTab!=='focus'} aria-label="重点核对时段"><header><div><h2>重点核对时段</h2><p>从量价极值与可见偏差定位。</p></div><span>按保存结果核对</span></header>
    <nav className="overview-task-switch" aria-label="首页时段分布任务">{choices.map(([id,name])=><button key={id} aria-pressed={chartTask===id} onClick={()=>setChartTask(id)}>{name}</button>)}</nav>
    <div className="overview-hour-chart" role="group" aria-label={axisTitle+'，24小时分布'}>
     <div className="overview-hour-unit">{axisTitle}</div>
     <div className="overview-hour-yaxis" aria-label="纵轴刻度">{axis.ticks.map(tick=><span key={tick} style={{top:position(tick)/120*100+'%'}}>{fmt(tick,axisDecimals)}</span>)}</div>
     <div className="overview-hour-plot"><div className="overview-hour-grid" aria-hidden="true">{axis.ticks.map(tick=><i key={tick} className={tick===0?'is-zero':''} style={{top:position(tick)/120*100+'%'}}/>)}</div>
      <div className="overview-hour-distribution">{hours.map(h=><button key={h.hour} disabled={h.value===null} data-state={h.value===null?'missing':h.value<0?'negative':h.value===0?'zero':'positive'} title={`${String(h.hour).padStart(2,'0')}:00—${String(h.hour+1).padStart(2,'0')}:00 · ${h.value===null?'缺少完整保存点':fmt(h.value,2)+' '+task?.unit} · ${h.count}/${h.expected}点`} aria-label={`${String(h.hour).padStart(2,'0')}时 ${h.value===null?'缺少完整保存点':fmt(h.value,2)+' '+task?.unit}`} onClick={()=>task&&navigate('forecast',task.id,h.slot)}><svg viewBox="0 0 20 120" preserveAspectRatio="none" aria-hidden="true">{h.value===null?<text x="10" y="66">—</text>:<rect x="3" width="14" y={Math.min(zeroY,position(h.value))} height={Math.max(h.value===0?1:0,Math.abs(zeroY-position(h.value)))}/>}</svg></button>)}</div>
     </div>
     <div className="overview-hour-axis"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div>
    </div>
    <div className="overview-focus-list">{activeDeviation&&<div><time>{activeDeviation.time}</time><div><strong>可见范围内偏差最大</strong><p>{simTaskName(chartTask)} · 预测减实际 {fmt(activeDeviation.value,2)} {activeDeviation.unit} · 配对 {task?.paired||0} 点</p></div><button onClick={()=>navigate('forecast',chartTask,activeDeviation.slot)}>核对原值<ArrowUpRight size={14}/></button></div>}{!finitePoints(task).length&&!activeDeviation&&<p>当前范围没有可定位的保存预测。</p>}</div>
   </section>
   <section className="overview-task-coverage" role="tabpanel" id="overview-panel-tasks" aria-labelledby="overview-tab-tasks" hidden={workspaceTab!=='tasks'} aria-label="六项预测与可用范围"><header><h2>预测任务与可用范围</h2><span>覆盖与新修订分别核对</span></header><div>{data.tasks.map(t=>{
    const adopted=!!t.revision||t.execution_method==='baseline_revision',count=t.points.length,outside=t.id.includes('intraday')&&!intradayStage&&!count;
    return <button key={t.id} onClick={()=>navigate(route(t.id),t.id)}><div><strong>{simTaskName(t.id)}</strong><b>{count}<small>/{t.expected}</small></b></div><span className="overview-coverage-track"><i style={{width:Math.min(100,count/Math.max(1,t.expected)*100)+'%'}}/></span><p>{adopted?`采用覆盖 · 本次新修订 ${t.revision?.revised_points??t.points.filter(p=>p.revision_status==='revised').length} 点`:outside?'等待目标日内信息':t.id.includes('intraday')?'历史保存结果，未登记基线修订':'日前保存结果'} · {t.hourly?'小时':'15分钟'}<span>{adopted?`新预测配对 ${t.evaluation?.fresh.paired??0} 点 · ${t.evaluation?.fresh.paired?'新预测误差 '+fmt(t.evaluation.fresh.mae,2)+' '+t.unit:'待实绩'}`:`配对 ${t.paired} 点 · 平均绝对误差 ${fmt(t.mae,2)} ${t.unit}`}</span>{data.attention.find(a=>a.task===t.id)&&<span>最大偏差 {data.attention.find(a=>a.task===t.id)!.time} · {fmt(data.attention.find(a=>a.task===t.id)!.value,2)} {t.unit}</span>}</p></button>;
   })}</div></section>
   <div className="overview-records-panel" role="tabpanel" id="overview-panel-records" aria-labelledby="overview-tab-records" hidden={workspaceTab!=='records'}>   <section className="overview-recent" aria-label="最近方案"><header><h2>最近方案</h2><button onClick={()=>navigate('plan')}>全部<ArrowUpRight size={14}/></button></header>{recent.length?recent.map(p=><button key={p.id} onClick={()=>choosePlan(p)}><span><strong>第{p.version}版 · {p.archived?p.reviews?'已复盘':'已归档':'待确认'}</strong><small>{stamp(p.created_at)}</small></span><ArrowUpRight size={14}/></button>):<p>尚未形成方案。</p>}</section>
   <section className="overview-boundaries" aria-label="当前研究范围"><h2>当前使用范围</h2><div><span><strong>已有公开数据</strong><small>区域量价 · 21列来源</small></span><b>研究</b></div><div><span><strong>天气与设备</strong><small>当前来源没有这些输入</small></span><b>未接入</b></div><div><span><strong>正式申报与收益</strong><small>合同、计量及结算依据未齐</small></span><b>条件不足</b></div><button onClick={()=>navigate('raw')}>核对运行数据<ArrowUpRight size={14}/></button></section>
   </div>
  </div><aside className="overview-secondary" aria-label="当天待办">
   <section className="overview-next-action"><span>当前工作</span><h2>{action.title}</h2><p>{action.text}</p><div className="overview-stage-progress" aria-label="当前工作进度"><i className={data.tasks.some(t=>t.points.length)?'complete':''}/><i className={!incomplete.length&&applicable.length?'complete':''}/><i className={currentPlan?.archived?'complete':''}/><i className={currentPlan?.reviews?'complete':''}/></div><p>预测缺项 {incomplete.length} 项 · 待确认 {pending.length} 份 · 待复盘 {waiting.length} 份</p><button className="primary-button" onClick={action.run}>{action.label}</button></section>

  </aside></div>
  <footer className="overview-footnote"><span>预计电量 {fmt(data.summary.estimated_energy,1)} MWh · 功率乘时长的研究估算</span><button onClick={()=>navigate('raw')}>查看来源与原值<ArrowUpRight size={14}/></button></footer>
 </div>;
}
