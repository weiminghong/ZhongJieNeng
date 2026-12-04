import {useEffect,useId,useRef,useState} from 'react';
import {fmt,operationKey,request,useResource} from './api';
import BusinessSelect from './BusinessSelect';
import type {EPlan} from './energyTypes';
import './styles/energy-saved-valuation.css';

type Candidate='baseline'|'updated'|'adopted';
type ValuePoint={start:string;end:string;power_mw:number|null;duration_h:number;estimated_energy_mwh:number|null;price_usd_mwh:number|null;unsettled_gross_usd:number|null};
type Receipt={id:string;plan_id:string;source_id:string;plan_version:number;day:string;cutoff:string;mode:string;created_at:string;candidate:Candidate;reason:string;points:ValuePoint[];selected_count:number;energy_count:number;gross_count:number;estimated_energy_mwh:number|null;unsettled_gross_usd:number|null;include_gross:boolean;is_whole_saved_day:boolean;state:string};
type History={items:Receipt[];total:number;page:number;page_size:number};
type Session={authenticated:boolean;user:{username:string}|null};
type Payload={source_id:string;day:string;cutoff:string;mode:string;candidate:Candidate;starts:string[];power_is_interval_average:true;include_gross:boolean;gross_is_unsettled?:true;reason:string};
export type EnergySavedValuationProps={plan:EPlan;selected:string;choose:(start:string)=>void;changed?:()=>void};
const names:Record<Candidate,string>={baseline:'日前基线',updated:'日内修订',adopted:'当前采用'};
const utc=(value:string)=>Number.isFinite(Date.parse(value))?new Date(value).toISOString().slice(0,19).replace('T',' '):'时间待核对';
const interval=(p:{start:string;end:string})=>utc(p.start).slice(11,16)+'–'+utc(p.end).slice(11,16);
const sameTime=(a:string,b:string)=>Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b);
const scopeKey=(p:EPlan)=>JSON.stringify([p.id,p.source_id,p.day,p.cutoff_at,p.mode,p.version]);
const matches=(r:Receipt,p:EPlan)=>r.plan_id===p.id&&r.source_id===p.source_id&&r.day===p.day&&sameTime(r.cutoff,p.cutoff_at)&&r.mode===p.mode&&r.plan_version===p.version&&Array.isArray(r.points)&&r.points.every(x=>p.points.some(y=>sameTime(x.start,y.start)));

function Pages({page,total,label,change}:{page:number;total:number;label:string;change:(p:number)=>void}){
 const pages=Math.max(1,Math.ceil(total/5));
 return <nav className="energy-saved-valuation-pages" aria-label={label}><button type="button" disabled={page===0} onClick={()=>change(page-1)}>上一页</button><span>第{page+1} / {pages}页 · {total}项</span><button type="button" disabled={page+1>=pages} onClick={()=>change(page+1)}>下一页</button></nav>;
}

function ReceiptDetail({value:r,selected,choose}:{value:Receipt;selected:string;choose:(start:string)=>void}){
 const [page,setPage]=useState(0),index=Math.min(page,Math.max(0,Math.ceil(r.points.length/5)-1));
 const complete=r.is_whole_saved_day&&r.energy_count===r.selected_count&&(!r.include_gross||r.gross_count===r.selected_count);
 return <section className="energy-saved-valuation-detail" aria-label="研究回执详情">
  <h4>已保存的研究回执</h4><p>{utc(r.created_at)} UTC · 第{r.plan_version}版 · {names[r.candidate]??'参考待核对'}</p>
  <dl><div><dt>估算电量{complete?'合计':'小计'}（MWh）</dt><dd>{fmt(r.estimated_energy_mwh)}</dd></div>{r.include_gross&&<div><dt>未结算毛额{complete?'合计':'小计'}（美元）</dt><dd>{fmt(r.unsettled_gross_usd)}</dd></div>}<div><dt>有效覆盖</dt><dd>电量 {r.energy_count} / {r.selected_count} 时段{r.include_gross&&<> · 毛额 {r.gross_count} / {r.selected_count} 时段</>}</dd></div></dl>
  <p className="energy-saved-valuation-note">{complete?'覆盖原保存方案全部时段；不证明全天数据完整。':'仅为所选有效时段小计，不能作为全天金额。'} 缺项不补零、不借用其他参考。净收益暂不可用，不影响本次研究估算。</p>
  <p>假设：按原区间平均功率 × 区间小时数估算电量{r.include_gross?'，再乘该参考的原价格；毛额未扣费用，不是结算净收益':'，未计算毛额'}。<br/>说明：{r.reason}</p>
  <div className="energy-saved-valuation-table" tabIndex={0} role="region" aria-label="原输入与估算结果，可横向浏览"><table><caption>原方案输入与本次结果 · UTC{r.include_gross?' · 价格为美元/MWh':''}</caption><thead><tr><th scope="col">时段</th><th scope="col">功率<br/>MW</th><th scope="col">时长<br/>小时</th><th scope="col">电量<br/>MWh</th>{r.include_gross&&<><th scope="col">价格<br/>美元/MWh</th><th scope="col">毛额<br/>美元</th></>}</tr></thead><tbody>{r.points.slice(index*5,index*5+5).map(p=><tr key={p.start} className={sameTime(p.start,selected)?'energy-saved-valuation-current':undefined}><th scope="row"><button type="button" aria-pressed={sameTime(p.start,selected)} onClick={()=>choose(p.start)}>{interval(p)}</button></th><td>{p.power_mw===null?'缺功率':fmt(p.power_mw)}</td><td>{fmt(p.duration_h)}</td><td>{p.estimated_energy_mwh===null?'不可估算':fmt(p.estimated_energy_mwh)}</td>{r.include_gross&&<><td>{p.price_usd_mwh===null?'缺价格':fmt(p.price_usd_mwh)}</td><td>{p.unsettled_gross_usd===null?'不可估算':fmt(p.unsettled_gross_usd)}</td></>}</tr>)}</tbody></table></div>
  <Pages page={index} total={r.points.length} label="研究结果时段翻页" change={setPage}/>
 </section>;
}

function ValuationPanel({plan,selected,choose,changed}:EnergySavedValuationProps){
 const id=useId(),endpoint='/api/v1/energy/plans/'+encodeURIComponent(plan.id)+'/research-values';
 const [range,setRange]=useState('current'),[from,setFrom]=useState(''),[to,setTo]=useState(''),[candidate,setCandidate]=useState<Candidate|''>('');
 const [average,setAverage]=useState(''),[gross,setGross]=useState(false),[unsettled,setUnsettled]=useState(''),[reason,setReason]=useState('');
 const [page,setPage]=useState(0),[revision,setRevision]=useState(0),[detail,setDetail]=useState<Receipt|null>(null);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[expired,setExpired]=useState(false);
 const mounted=useRef(false),writing=useRef(false),controller=useRef<AbortController|null>(null),keys=useRef(new Map<string,string>()),account=useRef<string|null>(null);
 const session=useResource<Session>('/api/v1/auth/session',revision,30000),history=useResource<History>(endpoint+'?page='+page,revision,30000);
 const username=session.data?.authenticated?session.data.user?.username??'':'';
 const sorted=[...plan.points].sort((a,b)=>Date.parse(a.start)-Date.parse(b.start));
 const current=sorted.find(p=>sameTime(p.start,selected)),startIndex=sorted.findIndex(p=>p.start===from),endIndex=sorted.findIndex(p=>p.start===to);
 const points=range==='all'?sorted:range==='current'?(current?[current]:[]):startIndex>=0&&endIndex>=startIndex?sorted.slice(startIndex,endIndex+1):[];
 const body:Payload|null=candidate?{source_id:plan.source_id,day:plan.day,cutoff:plan.cutoff_at,mode:plan.mode,candidate,starts:points.map(p=>p.start),power_is_interval_average:true,include_gross:gross,...(gross?{gross_is_unsettled:true as const}:{}),reason:reason.trim()}:null;
 const fingerprint=JSON.stringify(body);
 const activeFingerprint=useRef(fingerprint);activeFingerprint.current=fingerprint;
 const historical=history.data;
 const historyValid=!!historical&&historical.page===page&&historical.page_size===5&&Array.isArray(historical.items)&&historical.items.every(r=>matches(r,plan));
 const readError=!!history.error||!!session.error||!!historical&&!historyValid;
 const canSave=!busy&&!expired&&!readError&&!!username&&points.length>0&&!!candidate&&average===fingerprint&&(!gross||unsettled===fingerprint)&&reason.trim().length>=3;

 useEffect(()=>{
  mounted.current=true;
  const expire=()=>{controller.current?.abort();setExpired(true);setDetail(null);setAverage('');setUnsettled('');setMessage('');setError('登录已失效，请重新登录后核对方案。');};
  window.addEventListener('cecep-session-expired',expire);
  return()=>{mounted.current=false;controller.current?.abort();window.removeEventListener('cecep-session-expired',expire);};
 },[]);
 useEffect(()=>{
  if(!session.data)return;
  if(account.current!==null&&account.current!==username){controller.current?.abort();setAverage('');setUnsettled('');setDetail(null);setMessage('');setError('登录身份已变化，请核对当前身份并重新确认假设。');keys.current.clear();}
  account.current=username;setExpired(!username);
 },[username,session.data]);
 useEffect(()=>{setMessage('');setError('');},[fingerprint]);

 async function save(){
  if(!canSave||!body||writing.current)return;
  writing.current=true;setBusy(true);setError('');setMessage('');
  const captured=fingerprint,actor=username,abort=new AbortController();controller.current=abort;
  const timer=window.setTimeout(()=>abort.abort(),30000);
  try{
   const identity=await request<Session>('/api/v1/auth/session',undefined,abort.signal);
   if(!identity.authenticated||identity.user?.username!==actor)throw new Error('identity');
   if(!mounted.current||abort.signal.aborted||activeFingerprint.current!==captured)return;
   let key=keys.current.get(JSON.stringify([actor,captured]));
   if(!key){key=operationKey();keys.current.set(JSON.stringify([actor,captured]),key);}
   const result=await request<Receipt>(endpoint,{key,payload:body},abort.signal);
   if(!mounted.current||abort.signal.aborted)return;
   const latest=await request<Session>('/api/v1/auth/session',undefined,abort.signal);
   if(!latest.authenticated||latest.user?.username!==actor)throw new Error('identity');
   if(!matches(result,plan)||result.candidate!==body.candidate||result.points.length!==body.starts.length||result.points.some(p=>!body.starts.some(s=>sameTime(s,p.start)))||result.include_gross!==body.include_gross)throw new Error('receipt');
   keys.current.delete(JSON.stringify([actor,captured]));
   if(mounted.current&&!abort.signal.aborted&&activeFingerprint.current===captured){setDetail(result);setPage(0);setRevision(v=>v+1);setMessage('研究回执已保存，原方案及归档保持原值。');setAverage('');setUnsettled('');}
   if(mounted.current&&!abort.signal.aborted)changed?.();
  }catch(e){
   if(mounted.current){
    const identity=e instanceof Error&&e.message==='identity';
    setError(identity?'登录身份已变化，本次结果未确认。请核对身份和回执记录后重新操作。':'未确认本次保存结果。请检查网络、登录身份及编辑权限；系统会自动核对记录。相同内容再次提交会复用操作记录，避免重复保存。');
    setAverage('');setUnsettled('');setRevision(v=>v+1);
   }
  }finally{window.clearTimeout(timer);writing.current=false;if(mounted.current)setBusy(false);}
 }

 return <section className="energy-saved-valuation" aria-labelledby={id+'-title'}>
  <header><h3 id={id+'-title'}>从保存方案估算电量与毛额</h3><p>{plan.day} · 第{plan.version}版 · {plan.mode==='strict'?'严格信息截止':'事后研究'} · 截止 {utc(plan.cutoff_at)} UTC</p></header>
  <p className="energy-saved-valuation-note">直接使用本版本保存的功率与价格，不需重复填写数值。{plan.archive?'原方案已归档，本次仅追加独立研究回执。':'本次仅保存研究计算，不构成方案审批。'}</p>
  {!sorted.length&&<p role="status">此方案没有原始时段，暂不能估算；请返回核对方案输入。</p>}
  <form aria-label="保存方案研究估算" aria-busy={busy} onSubmit={e=>{e.preventDefault();void save();}}>
   <fieldset disabled={busy||!sorted.length}><legend>选择计算范围与参考</legend><div className="energy-saved-valuation-fields">
    <label>时段范围<select aria-label="时段范围" value={range} onChange={e=>setRange(e.target.value)}><option value="current">当前选中时段</option><option value="all">原方案全部时段</option><option value="range">明确时段范围</option></select></label>
    <label>采用参考<select aria-label="采用参考" value={candidate} onChange={e=>setCandidate(e.target.value as Candidate|'')} required><option value="">请选择参考</option><option value="baseline">日前基线</option>{plan.purpose!=='day_ahead'&&<option value="updated">日内修订</option>}<option value="adopted">当前采用</option></select></label>
    {range==='range'&&<><label>起始时段<BusinessSelect aria-label="起始时段" value={from} onChange={e=>setFrom(e.target.value)}><option value="">请选择起点</option>{sorted.map(p=><option key={p.start} value={p.start}>{interval(p)} UTC</option>)}</BusinessSelect></label><label>结束时段<BusinessSelect aria-label="结束时段" value={to} onChange={e=>setTo(e.target.value)}><option value="">请选择终点</option>{sorted.map((p,i)=><option key={p.start} value={p.start} disabled={startIndex>=0&&i<startIndex}>{interval(p)} UTC</option>)}</BusinessSelect></label></>}
   </div><p className="energy-saved-valuation-note" aria-live="polite">{points.length?`已选 ${points.length} 个原方案时段：${utc(points[0].start)} 至 ${utc(points[points.length-1].end)} UTC。`:'请在原方案中选择有效时段；结束时段须不早于起始时段。'}</p></fieldset>
   <fieldset disabled={busy||!sorted.length}><legend>明确研究假设</legend>
    <label className="energy-saved-valuation-check"><input type="checkbox" checked={gross} onChange={e=>setGross(e.target.checked)}/>同时计算未结算毛额参考（美元）</label>
    <label className="energy-saved-valuation-reason">假设说明<textarea aria-label="假设说明" rows={2} maxLength={1200} minLength={3} required value={reason} onChange={e=>setReason(e.target.value)} placeholder="说明为何将这些原功率值视作区间平均功率，至少三个字"/></label>
    <label className="energy-saved-valuation-check"><input type="checkbox" checked={average===fingerprint} onChange={e=>setAverage(e.target.checked?fingerprint:'')}/>确认按区间平均功率 × 原区间时长估算电量；这不是计量电量。</label>
    {gross&&<label className="energy-saved-valuation-check"><input type="checkbox" checked={unsettled===fingerprint} onChange={e=>setUnsettled(e.target.checked?fingerprint:'')}/>确认毛额按上述电量 × 同参考价格计算，未扣费用，不是结算净收益。</label>}
   </fieldset>
   <div className="energy-saved-valuation-actions"><span>需编辑权限；零值、负价格保留，缺项单列。</span><button type="submit" className="primary-button" disabled={!canSave}>{busy?'正在计算并保存…':'计算并保存研究回执'}</button></div>
  </form>
  {(session.loading||history.loading)&&<p role="status">正在核对登录身份与研究记录…</p>}
  {!session.loading&&!username&&<p className="energy-saved-valuation-note">请登录后保存研究回执。</p>}
  {readError&&<p role="alert" className="energy-saved-valuation-error">研究记录暂不可读取，当前保存已停用。请检查网络或联系管理员核对来源访问权限；系统会自动重试读取。</p>}
  {error&&<p role="alert" className="energy-saved-valuation-error">{error}</p>}
  {message&&!expired&&!readError&&<p role="status" className="energy-saved-valuation-success">{message}</p>}
  {detail&&!expired&&!readError&&<ReceiptDetail key={detail.id} value={detail} selected={selected} choose={choose}/>}
  <section className="energy-saved-valuation-history" aria-label="历史研究回执"><h4>本版本的研究回执</h4>
   {!readError&&!expired&&historyValid&&historical&&<>{historical.items.length?<ol start={page*5+1}>{historical.items.map(r=><li key={r.id}><div><strong>{names[r.candidate]??'参考待核对'} · {r.selected_count}个时段</strong><span>{utc(r.created_at)} UTC · 电量 {r.energy_count}/{r.selected_count}{r.include_gross?` · 毛额 ${r.gross_count}/${r.selected_count}`:''}</span></div><button type="button" aria-pressed={detail?.id===r.id} onClick={()=>setDetail(r)}>查看回执</button></li>)}</ol>:<p role="status">尚无研究回执。明确假设并主动保存后，结果会保留在这里。</p>}<Pages page={page} total={historical.total} label="研究回执历史翻页" change={setPage}/></>}
  </section>
 </section>;
}

// Fixed plan scope owns all pending operations and local form state.
export default function EnergySavedValuation(props:EnergySavedValuationProps){
 return <ValuationPanel key={scopeKey(props.plan)} {...props}/>;
}
