import {useEffect,useId,useRef,useState} from 'react';
import type {EChartsOption} from 'echarts';
import {fmt,operationKey,request,useResource} from './api';
import Chart,{baseOption,color} from './Chart';
import EnergyDialog from './EnergyDialog';
import {businessError,businessText} from './presentation';
import type {Theme} from './types';
import './styles/energy-daily-review.css';

type Target='power'|'day_price'|'rt_price'|'spread';
type Metric={count:number;mae:number|null;rmse:number|null;bias:number|null};
type Comparison={key:string;target:Target;name:string;unit:string;left:string;left_name:string;right:string|null;right_name:string|null;actual:string;count:number;starts:string[];left_metrics:Metric;right_metrics:Metric|null;mae_change:number|null};
type Adoption={plan_id:string;plan_version:number;purpose:string;reason:string;simulated_confirmed_at:string;actual_confirmed_at:string;effective_at:string};
type Point={start:string;end:string;adoption:Adoption|null;values:Record<string,number|null>;actual_status:Record<string,{state:string;reason:string;role_name:string}>;model_refs:{module:string;name:string;run_id:string;input_cutoff:string;created_at:string;point_available:boolean}[];price_anchor:{state:string;value:number|null;reason:string}|null;manual_reasons:Record<string,string>;source_forecast_power:number|null;gaps:string[]};
type Coverage={expected:number;elapsed:number;adopted:number;paired:number;versions:number};
type Summary={id:string;source_id:string;session_id:string;source_day:string;cycle_day:string|null;round:number;observed_until:string;created_at:string;state:string;coverage:Coverage;reason:string};
type Report=Omit<Summary,'id'|'created_at'|'reason'> & {id:string|null;created_at:string|null;reason:string|null;protocol:string;source_mode:string;clock_policy:string;available_until:string;points:Point[];comparisons:Comparison[];can_save:boolean;notice:string};
type History={items:Summary[];total:number;page:number;page_size:5};
type Session={authenticated:boolean;user:{username:string}|null};
export type EnergyDailyReviewProps={sessionId:string;sourceId:string;observedUntil:string;selected:string;choose:(start:string)=>void;revision?:number|string;changed?:()=>void;openPlan?:(planId:string,start:string)=>void;theme?:Theme};
const endpoint='/api/v1/energy/daily-reviews';
const targets:Record<Target,string>={power:'功率',day_price:'日前价格',rt_price:'实时价格',spread:'实时减日前价差'};
const utc=(v:string)=>Number.isFinite(Date.parse(v))?new Date(v).toISOString().slice(0,19).replace('T',' '):'时间待核对';
const hour=(v:string)=>utc(v).slice(11,16);
const beijing=(v:string)=>Number.isFinite(Date.parse(v))?new Date(v).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'时间待核对';
const same=(a:string,b:string)=>Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b);
const signed=(v:number|null)=>v===null?'—':(v>0?'+':'')+fmt(v);
const stateName=(state:string)=>state==='complete'?'全天观察已覆盖':state==='partial'?'部分观察 / 部分配对':'尚无共同样本';
const bound=(r:{source_id:string;session_id:string},p:EnergyDailyReviewProps)=>r.source_id===p.sourceId&&r.session_id===p.sessionId;

function Pages({page,total,label,change}:{page:number;total:number;label:string;change:(page:number)=>void}){
 const pages=Math.max(1,Math.ceil(total/5));
 return <nav className="energy-daily-review-pages" aria-label={label}><button type="button" disabled={!page} onClick={()=>change(page-1)}>上一页</button><span>{page+1} / {pages} · {total}项</span><button type="button" disabled={page+1>=pages} onClick={()=>change(page+1)}>下一页</button></nav>;
}

function chartOption(report:Report,comparison:Comparison,selected:string):EChartsOption{
 const common=new Set(comparison.starts),rows=report.points;
 const line=(name:string,key:string,token:string,type:'solid'|'dotted'|'dashed')=>({name,type:'line' as const,data:rows.map(p=>common.has(p.start)?p.values[key]:null),connectNulls:false,showSymbol:false,lineStyle:{width:2,type},itemStyle:{color:color(token)}});
 return {...baseOption(),legend:{type:'scroll',top:2,left:0,right:0,textStyle:{color:color('on-surface-variant'),fontSize:11}},grid:{left:56,right:20,top:65,bottom:34},
  tooltip:{trigger:'axis',confine:true,renderMode:'richText',valueFormatter:(v:unknown)=>typeof v==='number'?fmt(v)+' '+comparison.unit:'未配对'},
  xAxis:{type:'category',data:rows.map(p=>hour(p.start)),boundaryGap:false,axisLabel:{interval:3,hideOverlap:true,color:color('on-surface-variant')}},
  yAxis:{type:'value',name:comparison.unit,min:(range:{min:number})=>Math.min(0,range.min),axisLabel:{color:color('on-surface-variant')},splitLine:{lineStyle:{color:color('chart-grid')}}},
  series:[line(comparison.left_name,comparison.left,'chart-baseline','dotted'),...(comparison.right&&comparison.right_name?[line(comparison.right_name,comparison.right,'chart-update','solid')]:[]),
   {...line('同目标实际',comparison.actual,'chart-actual','dashed'),markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{color:color('outline'),type:'dashed'},data:[{yAxis:0},...(rows.some(p=>same(p.start,selected))?[{xAxis:hour(selected)}]:[])]}}]};
}

function PointTrace({point,comparison,openPlan}:{point:Point;comparison:Comparison;openPlan?:EnergyDailyReviewProps['openPlan']}){
 const adoption=point.adoption,status=point.actual_status[comparison.actual];
 const modules=comparison.target==='power'?['pv_day','pv_update']:comparison.target==='day_price'?['price_day']:['price_day','price_update'];
 return <aside className="energy-daily-review-point" aria-label="所选小时的采用出处"><h4>{hour(point.start)}–{hour(point.end)} · 同点核对</h4>
  <dl><div><dt>{comparison.left_name}</dt><dd>{fmt(point.values[comparison.left])}</dd></div>{comparison.right&&<div><dt>{comparison.right_name}</dt><dd>{fmt(point.values[comparison.right])}</dd></div>}<div><dt>同目标实际</dt><dd>{fmt(point.values[comparison.actual])}</dd></div></dl><p className="energy-daily-review-note">单位：{comparison.unit}。{status?.state!=='available'?businessText(status?.reason):'实际值已通过角色和观察截止核验。'}</p>
  {adoption?<><div className="energy-daily-review-version"><strong>当时采用：第{adoption.plan_version}版 · {adoption.purpose==='day_ahead'?'日前方案':'日内方案'}</strong>{openPlan&&<button type="button" onClick={()=>openPlan(adoption.plan_id,point.start)}>查看该采用版本</button>}</div><p>人工确认：{beijing(adoption.actual_confirmed_at)} 北京时间<br/>对应源截止：{utc(adoption.simulated_confirmed_at)} UTC</p><p>确认理由：{businessText(adoption.reason)}</p>
   {!!Object.keys(point.manual_reasons).length&&<p>人工参考说明：{Object.values(point.manual_reasons).map(businessText).join('；')}</p>}
  </>:<p className="energy-daily-review-gap">本小时开始前没有有效采用确认，未用最终版本回填。</p>}
  {!!point.model_refs.filter(r=>modules.includes(r.module)).length&&<ul className="energy-daily-review-models">{point.model_refs.filter(r=>modules.includes(r.module)).map(r=><li key={r.module}><strong>{businessText(r.name)}</strong><span>{r.point_available?'有本版同点输出':'本版缺同点输出'} · 输入截止 {utc(r.input_cutoff)} UTC</span></li>)}</ul>}
  {comparison.target==='rt_price'&&point.price_anchor&&<p>出清锚：{fmt(point.price_anchor.value)} 美元/MWh。{businessText(point.price_anchor.reason)}</p>}
  {comparison.target==='power'&&point.source_forecast_power!==null&&<p className="energy-daily-review-note">源预报：{fmt(point.source_forecast_power)} MW，独立显示，不当作本模型或实绩。</p>}
  {!!point.gaps.length&&<p className="energy-daily-review-gap">{point.gaps.map(businessText).join('；')}</p>}
 </aside>;
}

function ReviewContent({report,selected,choose,openPlan,theme}:{report:Report;selected:string;choose:EnergyDailyReviewProps['choose'];openPlan?:EnergyDailyReviewProps['openPlan'];theme:Theme}){
 const [target,setTarget]=useState<Target>('power'),[comparisonKey,setComparisonKey]=useState('0'),[page,setPage]=useState(0);
 const options=report.comparisons.filter(c=>c.target===target),comparison=options.find(c=>c.key===comparisonKey)??options[0];
 const current=Math.min(page,Math.max(0,Math.ceil(report.points.length/5)-1)),point=report.points.find(p=>same(p.start,selected));
 if(!comparison)return <p role="alert">本快照缺分项目标，请联系维护人员核对原记录。</p>;
 const common=new Set(comparison.starts);
 return <>
  <div className="energy-daily-review-controls"><label>核对目标<select aria-label="全天复盘核对目标" value={target} onChange={e=>{const next=e.target.value as Target;setTarget(next);setComparisonKey(report.comparisons.find(c=>c.target===next)?.key??'');}}>{Object.entries(targets).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label><label>同目标对照<select aria-label="全天复盘同目标对照" value={comparison.key} onChange={e=>setComparisonKey(e.target.value)}>{options.map(c=><option key={c.key} value={c.key}>{c.name}</option>)}</select></label></div>
  <dl className="energy-daily-review-metrics"><div><dt>共同样本</dt><dd>{comparison.count} / {report.coverage.expected} 小时</dd></div><div><dt>{comparison.left_name}平均绝对误差</dt><dd>{fmt(comparison.left_metrics.mae)} <small>{comparison.unit}</small></dd></div>{comparison.right_metrics&&<><div><dt>{comparison.right_name}平均绝对误差</dt><dd>{fmt(comparison.right_metrics.mae)} <small>{comparison.unit}</small></dd></div><div><dt>平均误差变化</dt><dd>{signed(comparison.mae_change)} <small>{comparison.unit}</small></dd></div></>}</dl>
  <p className="energy-daily-review-note">{comparison.target==='rt_price'?'两侧都与同一实时实际配对。':comparison.target==='day_price'?'日前模型只与日前实际配对。':comparison.target==='spread'?'价差单独与实时减日前实际核对。':'各功率参考都与相同的原始实际功率配对，不对实际截零。'} 误差变化为右侧减左侧，负值表示本范围误差减少。</p>
  <div className="energy-daily-review-layout"><div className="energy-daily-review-chart"><h4>共同样本走势</h4>{comparison.count?<Chart option={()=>chartOption(report,comparison,selected)} theme={theme} label={comparison.name+'与同目标实际'} onPoint={index=>{const p=report.points[index];if(p)choose(p.start);}}/>:<p role="status" className="energy-daily-review-empty">此对照尚无共同样本；缺确认、缺模型和未揭示实绩在逐时记录中分别保留。</p>}<p className="energy-daily-review-note">横轴为轮内小时，对应原数据 UTC 小时；曲线只绘共同样本，空白不补零。</p></div>{point?<PointTrace point={point} comparison={comparison} openPlan={openPlan}/>:<aside className="energy-daily-review-point"><p>请点选曲线或明细中的原始时段，查看当时采用版本。</p></aside>}</div>
  <section aria-label="全天逐时明细"><div className="energy-daily-review-table" tabIndex={0} role="region" aria-label="逐时明细，可横向浏览"><table><caption>逐时采用与同目标实绩 · {comparison.unit} · 每页5条</caption><thead><tr><th scope="col">原始 UTC 区间</th><th scope="col">采用出处</th><th scope="col">{comparison.left_name}</th>{comparison.right&&<th scope="col">{comparison.right_name}</th>}<th scope="col">同目标实际</th><th scope="col">{comparison.right?'绝对误差变化':'预测减实际'}</th></tr></thead><tbody>{report.points.slice(current*5,current*5+5).map(p=>{const matched=common.has(p.start),actual=p.values[comparison.actual],left=p.values[comparison.left],right=comparison.right?p.values[comparison.right]:null;const change=matched&&actual!==null&&left!==null?(comparison.right&&right!==null?Math.abs(right-actual)-Math.abs(left-actual):left-actual):null;return <tr key={p.start} aria-selected={same(p.start,selected)}><th scope="row"><button type="button" aria-pressed={same(p.start,selected)} onClick={()=>choose(p.start)}>{hour(p.start)}–{hour(p.end)}</button></th><td>{p.adoption?<>第{p.adoption.plan_version}版<small>{beijing(p.adoption.actual_confirmed_at)} 确认</small></>:'缺采用确认'}</td><td>{fmt(left)}</td>{comparison.right&&<td>{fmt(right)}</td>}<td>{fmt(actual)}</td><td>{matched?signed(change):'未配对'}</td></tr>;})}</tbody></table></div><Pages page={current} total={report.points.length} label="全天逐时明细翻页" change={setPage}/></section>
 </>;
}

function DailyPanel(props:EnergyDailyReviewProps){
 const {sourceId,sessionId,observedUntil,selected,choose,revision=0,changed,openPlan,theme='standard-light'}=props,id=useId();
 const [snapshotId,setSnapshotId]=useState(''),[page,setPage]=useState(0),[localRevision,setLocalRevision]=useState(0),[dialog,setDialog]=useState(false),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[expired,setExpired]=useState(false);
 const scope=new URLSearchParams({source_id:sourceId,session_id:sessionId}),revisionKey=JSON.stringify([revision,localRevision]);
 const preview=useResource<Report>(sourceId&&sessionId?endpoint+'/preview?'+scope+'&'+new URLSearchParams({observed_until:observedUntil}):null,revisionKey,30000);
 const stored=useResource<Report>(snapshotId?endpoint+'/'+encodeURIComponent(snapshotId)+'?'+scope:null,revisionKey);
 const history=useResource<History>(sourceId&&sessionId?endpoint+'?'+scope+'&page='+page:null,revisionKey,30000);
 const auth=useResource<Session>('/api/v1/auth/session',revisionKey,30000),username=auth.data?.authenticated?auth.data.user?.username??'':'';
 const result=snapshotId?stored:preview,raw=result.data;
 const valid=!!raw&&bound(raw,props)&&raw.protocol==='hourly_adoption_daily_review_v1'&&(snapshotId?raw.id===snapshotId:same(raw.observed_until,observedUntil));
 const historyValid=!history.data||(history.data.page===page&&history.data.page_size===5&&history.data.items.every(r=>bound(r,props)));
 const readError=result.error||history.error||auth.error||raw&&!valid||!historyValid;
 const report=valid&&!expired&&!readError?raw:null;
 const mounted=useRef(false),writing=useRef(false),operation=useRef<AbortController|null>(null),attempts=useRef(new Map<string,string>()),account=useRef<string|null>(null),observation=useRef(observedUntil);observation.current=observedUntil;
 useEffect(()=>{mounted.current=true;const expire=()=>{setExpired(true);setDialog(false);setMessage('');operation.current?.abort();};window.addEventListener('cecep-session-expired',expire);return()=>{mounted.current=false;operation.current?.abort();window.removeEventListener('cecep-session-expired',expire);};},[]);
 useEffect(()=>{setDialog(false);setError('');setMessage('');operation.current?.abort();},[observedUntil]);
 useEffect(()=>{if(!auth.data)return;if(account.current!==null&&account.current!==username){operation.current?.abort();setDialog(false);setMessage('');setError('登录身份已变化，请核对身份后重新保存。');attempts.current.clear();}account.current=username;setExpired(!username);},[auth.data,username]);
 async function save(){
  if(writing.current||!report?.can_save||snapshotId||!username||reason.trim().length<3)return;
  writing.current=true;setBusy(true);setError('');setMessage('');
  const captured=observedUntil,actor=username,payload={source_id:sourceId,session_id:sessionId,observed_until:captured,reason:reason.trim()},fingerprint=JSON.stringify([actor,payload]),abort=new AbortController();operation.current=abort;
  const timer=window.setTimeout(()=>abort.abort(),30000);
  try{
   const session=await request<Session>('/api/v1/auth/session',undefined,abort.signal);
   if(!session.authenticated||session.user?.username!==actor)throw new Error('登录身份已变化，请重新核对。');
   if(!mounted.current||abort.signal.aborted||observation.current!==captured)return;
   let key=attempts.current.get(fingerprint);if(!key){key=operationKey();attempts.current.set(fingerprint,key);}
   const saved=await request<Report>(endpoint,{key,payload},abort.signal);
   const current=await request<Session>('/api/v1/auth/session',undefined,abort.signal);
   if(!current.authenticated||current.user?.username!==actor)throw new Error('登录身份已变化，请从记录中核对保存结果。');
   if(!saved.id||!bound(saved,props)||!same(saved.observed_until,captured))throw new Error('保存回执与本轮观察范围不同，请核对原记录。');
   if(!mounted.current||abort.signal.aborted||observation.current!==captured)return;
   attempts.current.delete(fingerprint);setSnapshotId(saved.id);setPage(0);setLocalRevision(v=>v+1);setDialog(false);setReason('');setMessage('观察快照已保存，早先快照保持原值。');changed?.();
  }catch(e){if(mounted.current&&observation.current===captured){setError(abort.signal.aborted?'尚未确认保存结果，请核对自动更新的记录；原内容重试会复用操作标记。':businessError(e)+' 原内容重试会复用操作标记。');setLocalRevision(v=>v+1);}}
  finally{window.clearTimeout(timer);writing.current=false;if(mounted.current)setBusy(false);}
 }
 return <section className="energy-daily-review" aria-labelledby={id+'-title'}>
  <header><div><h3 id={id+'-title'}>全天逐时采用复盘</h3><p>{report?<>{report.clock_policy==='beijing_daily_wall_v1'?'北京轮次':'历史模拟轮次'} {report.cycle_day??'日期未登记'} · 第{report.round}轮 · 原数据日 {report.source_day}（UTC）</>:'按本轮每小时当时已确认的采用版本核对'}</p></div><div className="energy-daily-review-actions">{snapshotId&&<button type="button" disabled={busy} onClick={()=>{setSnapshotId('');setMessage('');}}>查看当前观察</button>}{!snapshotId&&report?.can_save&&<button type="button" className="primary-button" disabled={busy||!username||!!readError||expired} onClick={()=>{setError('');setDialog(true);}}>保存观察快照</button>}</div></header>
  {result.loading&&<p role="status">正在读取逐时采用和已揭示实绩…</p>}
  {readError&&<p role="alert" className="energy-daily-review-error">全天复盘暂不可读取。{typeof result.error==='string'&&result.error?businessError(result.error):'请检查登录身份、来源权限与服务连接。'} 系统会自动核对当前观察，原快照不被覆盖。</p>}
  {expired&&<p role="alert" className="energy-daily-review-error">请登录后查看本轮内部复盘记录。</p>}
  {error&&!dialog&&<p role="alert" className="energy-daily-review-error">{error}</p>}{message&&!readError&&!expired&&<p role="status">{message}</p>}
  {report&&<><div className="energy-daily-review-scope"><strong>{report.id?'已保存快照':'当前观察预览'} · {stateName(report.state)}</strong><span>观察截止 {utc(report.observed_until)} UTC（原数据时标）</span><span>已结束 {report.coverage.elapsed}/24 小时 · 有确认映射 {report.coverage.adopted}/24 小时 · 共 {report.coverage.versions} 个采用版本</span></div>
   {report.source_mode==='synthetic'&&<p className="energy-daily-review-gap">合成软件验证记录，不代表真实模型、人审或经营结果。</p>}
   {report.reason&&<p className="energy-daily-review-note">保存说明：{businessText(report.reason)} · 保存于 {beijing(report.created_at??'')} 北京时间</p>}
   <ReviewContent report={report} selected={selected} choose={choose} openPlan={openPlan} theme={theme}/><p className="energy-daily-review-note">{businessText(report.notice)}</p></>}
  <section className="energy-daily-review-history" aria-label="全天复盘观察快照"><h4>本轮观察快照</h4>{history.loading&&<p role="status">正在读取快照记录…</p>}{!expired&&!readError&&history.data&&<>{history.data.items.length?<ol>{history.data.items.map(r=><li key={r.id}><div><strong>{utc(r.observed_until)} UTC · {stateName(r.state)}</strong><span>共同配对 {r.coverage.paired}/24 小时 · {r.coverage.versions} 个采用版本 · {beijing(r.created_at)} 北京时间保存</span></div><button type="button" disabled={busy} aria-pressed={snapshotId===r.id} onClick={()=>{setSnapshotId(r.id);setMessage('');}}>查看此快照</button></li>)}</ol>:<p role="status">本轮尚无观察快照。产生共同样本后，可明确保存当前观察。</p>}<Pages page={page} total={history.data.total} label="全天复盘快照翻页" change={setPage}/></>}</section>
  {dialog&&report&&!snapshotId&&<EnergyDialog title="保存全天观察快照" close={()=>{if(!busy)setDialog(false);}}><form className="energy-daily-review-form" onSubmit={e=>{e.preventDefault();void save();}} aria-busy={busy}><p>保存第{report.round}轮截至 {utc(report.observed_until)} UTC 的逐时采用、配对实绩及缺项，早先快照保持不变。</p><label>保存说明<textarea aria-label="全天观察快照保存说明" rows={3} minLength={3} maxLength={1200} required value={reason} disabled={busy} onChange={e=>setReason(e.target.value)}/></label>{error&&<p role="alert" className="energy-daily-review-error">{error}</p>}<div className="energy-daily-review-actions"><button type="button" disabled={busy} onClick={()=>setDialog(false)}>取消</button><button className="primary-button" type="submit" disabled={busy||reason.trim().length<3||!username}>{busy?'正在保存…':'确认保存观察快照'}</button></div></form></EnergyDialog>}
 </section>;
}

export default function EnergyDailyReview(props:EnergyDailyReviewProps){
 return <DailyPanel key={JSON.stringify([props.sourceId,props.sessionId])} {...props}/>;
}
