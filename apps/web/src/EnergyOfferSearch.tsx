import {useRef,useState} from 'react';
import {request,operationKey,useResource} from './api';
import {Pages} from './EnergyDetail';
import './styles/energy-optimization.css';

type Point={start:string;quantity:number;green:number;physical:number;price:number;cap:number;segments:{price:number;quantity:number}[]};
type Choice={name:string;total:number;green:number;worst:number;mean:number;center:number;best:number;rows:Point[]};
type Impact={reason:string;version:number;name:string;quantity_change?:number;center_change?:number;problem?:string;rows?:{start:string;prior_cap:number;cap:number;prior_adjustment:number;adjustment:number}[]};
type Offer={criterion?:string;gaps?:string[];constraints?:{min_cash?:number;price_step?:number;max_change?:number;max_total?:number};plan_id:string;editable:boolean;eligible:boolean;current:boolean;can_write:boolean;hash?:string;draft_id:string;trigger?:string;problem?:string;impact?:Impact;scenario_count:number;candidates:Choice[];observed_limit:string;applied?:{name:string};strategy_trial?:{name:string;applied:boolean};replay?:{count:number;observed_until:string;values:{index:number;net:number}[]}};
const n=(v?:number|null)=>v==null?'—':v.toLocaleString('zh-CN',{maximumFractionDigits:2});
function Pager({count,page,set}:{count:number;page:number;set:(x:number)=>void}){
 return count>5?<Pages total={count} pages={Math.ceil(count/5)} page={page} set={set}/>:null;
}
function ImpactRows({impact:i}:{impact:Impact}){
 const [p,set]=useState(0),[open,show]=useState(false),rows=i.rows||[];
 return <section className="opt-impact">
  <header><div><strong>{i.reason}</strong>　{i.name} · 第{i.version}版</div>
   {rows.length>0&&<button type="button" onClick={()=>show(!open)}>{open?'收起差量':'查看合同差量'}</button>}</header>
  {i.problem&&<p role="status">{i.problem}</p>}
  {i.center_change!=null&&<div>同策略报量变化 {n(i.quantity_change)} MWh　中心情景变化 {n(i.center_change)} 美元</div>}
  {open&&<><table className="plan-business-table"><thead><tr><th>时段 · UTC</th><th>可报上限 · MWh</th><th>合同分项 · 美元</th></tr></thead><tbody>
   {rows.slice(5*p,5*p+5).map(r=><tr key={r.start}><th>{r.start.slice(11,16)}</th><td data-label="可报上限">{n(r.prior_cap)} → {n(r.cap)}</td><td data-label="合同分项">{n(r.prior_adjustment)} → {n(r.adjustment)}</td></tr>)}
  </tbody></table><Pager page={p} count={rows.length} set={set}/></>}
 </section>;
}
export default function EnergyOfferSearch({pid,revision,changed}:{pid:string;revision:string;changed:()=>void}){
 const url='/api/v1/energy/plans/'+encodeURIComponent(pid)+'/business/optimization';
 const [rev,bump]=useState(0);
 const {data,error}=useResource<Offer>(url,revision+':'+rev,12000);
 if(error)return <p className="energy-error" role="alert">{error}</p>;
 if(!data||data.plan_id!==pid)return null;
 return <section aria-label="合同与策略寻优" className="opt-section">
  {data.impact&&<ImpactRows key={data.impact.version+data.impact.reason} impact={data.impact}/>}
  {data.eligible&&<Choices key={[pid,data.draft_id,data.hash].join(':')} v={data} url={url} saved={()=>{bump(x=>x+1);changed();}}/>}
 </section>;
}
function Choices({v,url,saved}:{v:Offer;url:string;saved:()=>void}){
 const [index,select]=useState(0),[p,page]=useState(0),[s,slot]=useState(0),[op,setOp]=useState(''),[reason,edit]=useState('');
 const [at,setAt]=useState(''),[busy,lock]=useState(false),[error,setError]=useState('');
 const nonce=useRef<{sig:string;key:string}|null>(null);
 const choice=v.candidates[index],values=v.replay?.values;
 const ranked=v.criterion==='worst_then_mean'||v.criterion==='mean_then_worst';
 const limits=v.constraints;
 const rules=[limits?.min_cash!=null?'底线 '+n(limits.min_cash)+' 美元':'',limits?.max_total!=null?'总量上限 '+n(limits.max_total)+' MWh':'',limits?.max_change!=null?'相邻变化上限 '+n(limits.max_change)+' MWh':'',limits?.price_step!=null?'步长 '+n(limits.price_step)+' 美元/MWh':''].filter(Boolean);
 async function submit(){
  if(busy||reason.trim().length<3)return;
  const payload={operation:op,draft_id:v.draft_id,hash:v.hash,reason,...(op==='apply'?{index,confirmed:true}:op==='replay'?{observed_until:at+'Z'}:{})};
  const sig=JSON.stringify(payload);
  if(nonce.current?.sig!==sig)nonce.current={sig,key:operationKey()};
  lock(true);setError('');
  try{await request(url,{key:nonce.current.key,payload});nonce.current=null;setOp('');edit('');saved();}
  catch(e){setError((e as Error).message);}finally{lock(false);}
 }
 return <>
  <header><h3>量价寻优</h3><span>{v.candidates.length} 组 · {v.scenario_count||0} 个情景</span></header>
  {v.problem&&<div role="alert" className="energy-error">{v.problem}</div>}
  {v.applied&&!v.current&&<div>已另存　{v.applied.name} · 待核对业务版本</div>}
  {v.strategy_trial&&<div>复盘参数　{v.strategy_trial.name} · {v.strategy_trial.applied?'已参与排序':'未通过最差情景保护'}</div>}
  {choice&&<>
   <div className="opt-subhead"><strong>{!ranked?'可行方案 · 未指定排序':v.criterion==='worst_then_mean'?'最差情景优先 · 同分比较均值':'均值优先 · 同分比较最差情景'}</strong><span>研究金额 · 美元</span></div>
   {rules.length>0&&<p>{rules.join('　')}</p>}
   {!!v.gaps?.length&&<p role="status">未入选的约束原因　{v.gaps.slice(0,3).join('、')}</p>}
   <table className="plan-business-table" aria-label="报价情景排名"><thead><tr><th>候选</th><th>报量 · MWh</th><th>最差</th><th>均值</th><th>中心</th><th>同样本回放</th></tr></thead><tbody>
    {v.candidates.slice(p*5,p*5+5).map((r,j)=>{const i=p*5+j;return <tr key={i} aria-selected={i===index}>
     <th><button type="button" className="energy-text-button" disabled={busy} onClick={()=>{select(i);slot(0);setOp('');edit('');}}>{ranked&&i===0?'首位 · ':''}{r.name}</button></th>
     <td data-label="报量">{n(r.total)}</td><td data-label="最差">{n(r.worst)}</td><td data-label="均值">{n(r.mean)}</td><td data-label="中心">{n(r.center)}</td><td data-label="回放">{n(values?.find(x=>x.index===i)?.net)}</td>
    </tr>;})}
   </tbody></table><Pager count={v.candidates.length} page={p} set={page}/>
   {v.replay&&<div>回放截止 {v.replay.observed_until.slice(0,16).replace('T',' ')} UTC · 共同 {v.replay.count} 段</div>}
   <div className="opt-subhead"><strong>{choice.name}</strong><span>分配绿电 {n(choice.green)} MWh</span></div>
   <table className="plan-business-table" aria-label="分时报量报价与权益"><thead><tr><th>小时 · UTC</th><th>实物另计</th><th>可报上限</th><th>报量</th><th>绿电</th><th>分段电量 × 报价</th></tr></thead><tbody>
    {choice.rows.slice(s*5,s*5+5).map(r=><tr key={r.start}><th>{r.start.slice(11,16)}</th><td data-label="实物另计">{n(r.physical)}</td><td data-label="上限">{n(r.cap)}</td><td data-label="报量">{n(r.quantity)}</td><td data-label="绿电">{n(r.green)}</td><td data-label="MWh × 美元/MWh">{r.segments.map(x=>n(x.quantity)+' × '+n(x.price)).join('、')}</td></tr>)}
   </tbody></table><Pager count={choice.rows.length} page={s} set={slot}/>
  </>}
  {v.can_write&&!op&&<div className="opt-controls">
   {v.editable&&<button type="button" onClick={()=>setOp('search')}>按冻结参数寻优</button>}
   {choice&&<button type="button" onClick={()=>setOp('replay')}>回放全部候选</button>}
   {choice&&v.current&&v.editable&&<button className="primary-button" type="button" onClick={()=>setOp('apply')}>另存选中候选</button>}
  </div>}
  {op&&<div className="opt-controls">
   {op==='replay'&&<label>观察截止 · UTC<input type="datetime-local" step="1" max={v.observed_limit.slice(0,19)} value={at} onChange={e=>setAt(e.target.value)}/></label>}
   <label>处理依据<input aria-label="寻优处理依据" value={reason} onChange={e=>edit(e.target.value)} maxLength={1200}/></label>
   <button type="button" className="primary-button" disabled={busy||reason.trim().length<3||(op==='replay'&&!at)} onClick={()=>void submit()}>{op==='apply'?'确认另存并重新核算':op==='replay'?'确认回放':'确认寻优'}</button>
   <button type="button" disabled={busy} onClick={()=>{setOp('');edit('');setError('');}}>取消</button>
  </div>}
  {error&&<p role="alert" className="energy-error">{error}</p>}
 </>;
}
