import {useState,useRef} from 'react';
import {useResource,request,operationKey} from './api';
import EnergyDialog from './EnergyDialog';
import {Pages} from './EnergyDetail';
import BusinessSelect from './BusinessSelect';
import './styles/energy-optimization.css';

type Measure={count:number;before:number;after:number;eligible:boolean;max_regression:number};
type Threshold={count:number;p90:number;eligible:boolean};
type Trial={expired?:boolean;expires_at?:string;report_id:string;minimum:number|null;available:boolean;parts:string[];active:boolean;other:boolean;selected:string[];can_decide:boolean;revision:number;
 model?:Measure;strategy_groups?:{name:string;source_hash:string;object_name:string;count:number;change:number;eligible:boolean}[];strategy?:{name:string;count:number;net:number;change:number;eligible:boolean};thresholds?:Record<string,Threshold>;forecasts:number;runs:number;outcome?:Measure};
const targets:Record<string,string>={pv_day:'日前功率 · MW',pv_update:'日内功率 · MW',price_day:'日前电价 · 美元/MWh',price_update:'实时价格 · 美元/MWh',renewable_gap:'风光偏差 · MW',net_gap:'净负荷偏差 · MW',solar_step:'辐射变化 · W/m²',cloud_step:'云量变化 · 百分点'};
const parts:Record<string,string>={model:'日内出力组合',strategy:'报价策略参数',thresholds:'历史偏差阈值'};
const n=(v?:number|null)=>v==null?'—':v.toLocaleString('zh-CN',{maximumFractionDigits:3});
export default function EnergyFeedbackTrial({rid,hash,archived,disabled}:{rid:string;hash:string;archived:boolean;disabled:boolean}){
 const [open,show]=useState(false),[rev,bump]=useState(0);
 const url='/api/v1/energy/period-reports/'+encodeURIComponent(rid)+'/trial';
 const data=useResource<Trial>(open?url:null,rev,15000);
 const t=data.data?.report_id===rid?data.data:null;
 return <><button type="button" disabled={disabled} onClick={()=>show(true)}>改进试用</button>
 {open&&<EnergyDialog title="复盘候选与后续效果" close={()=>show(false)}>
  {data.error?<p className="energy-error" role="alert">{data.error}</p>:!t?<p role="status">正在核对原报告</p>:!t.available?<p>该报告缺同轮试用依据</p>:
   <Panel key={rid+':'+t.revision} archived={archived} data={t} url={url} hash={hash} saved={()=>bump(x=>x+1)}/>}
 </EnergyDialog>}</>;
}
function Panel({archived,data:v,url,hash,saved}:{archived:boolean;data:Trial;url:string;hash:string;saved:()=>void}){
 const [choices,choose]=useState<string[]>([]),[reason,edit]=useState(''),[busy,lock]=useState(false),[problem,error]=useState(''),[page,set]=useState(0),[strategySource,setStrategySource]=useState('');
 const [expiry,setExpiry]=useState('');
 const attempt=useRef<{sig:string;key:string}|null>(null);
 const list=Object.entries(v.thresholds||{});
 async function send(){
  if(busy||reason.trim().length<3)return;
  const payload={...(!v.active&&expiry?{expires_at:expiry+'Z'}:{}),operation:v.active?'withdraw':'approve',hash,expected_revision:v.revision,parts:v.active?[]:choices,...(!v.active&&choices.includes('strategy')&&strategySource?{strategy_source:strategySource}:{}),confirmed:true,reason};
  const sig=JSON.stringify(payload);
  if(attempt.current?.sig!==sig)attempt.current={sig,key:operationKey()};
  lock(true);error('');
  try{await request(url,{key:attempt.current.key,payload});attempt.current=null;saved();}
  catch(e){error((e as Error).message);}finally{lock(false);}
 }
 return <section className="opt-section">
  <header><h3>{v.active?'试用中':v.other?'其他报告试用中':'本版未启用'}</h3><span>最低样本 {v.minimum||'未设定'}</span></header>
  {v.expires_at&&(v.active||v.expired)&&<p>{v.expired?'试用已到期，沿用原设置':'试用截止'} · {v.expires_at.slice(0,16).replace('T',' ')} UTC</p>}
  {v.model&&<div className="opt-impact">
   <strong>日内出力与日前源预报等权组合</strong>
   <div>{v.model.count} 个同点 · 平均绝对误差 {n(v.model.before)} → {n(v.model.after)} MW</div>
   <div>最大单点误差增量 {n(v.model.max_regression)} MW · {v.model.eligible?'可试用':'继续观察'}</div>
  </div>}
  {v.strategy&&<div className="opt-impact"><strong>{v.strategy.name}</strong><div>共同 {v.strategy.count} 段 · 对原推荐 {n(v.strategy.change)} 美元 · {v.strategy.eligible?'可试用':'保留原策略'}</div></div>}
  {!!v.strategy_groups?.length&&<label>分别核对策略回放组<BusinessSelect aria-label="选择策略回放组" value={strategySource} disabled={busy||v.active} onChange={e=>setStrategySource(e.target.value)}><option value="">请选择同一对象的回放组</option>{v.strategy_groups.filter(g=>g.eligible).map(g=><option key={g.source_hash} value={g.source_hash}>{g.object_name} · {g.name} · {g.count}段</option>)}</BusinessSelect></label>}
  {list.length>0&&<>
   <div className="opt-subhead"><strong>历史偏差第 90 百分位</strong><span>仅收紧已启用目标的阈值</span></div>
   <table className="plan-business-table"><thead><tr><th>目标</th><th>样本</th><th>历史值</th><th>状态</th></tr></thead><tbody>
    {list.slice(page*5,page*5+5).map(([key,r])=><tr key={key}><th>{targets[key]||'监测目标'}</th><td data-label="样本">{r.count}</td><td data-label="历史值">{n(r.p90)}</td><td data-label="状态">{r.eligible?'可复核':'样本不足'}</td></tr>)}
   </tbody></table>
   <Pages page={page} set={set} pages={Math.ceil(list.length/5)} total={list.length}/>
  </>}
  <div className="opt-subhead"><strong>后续起报 {v.runs} 次 · 试算 {v.forecasts} 段</strong><span>{v.outcome?v.outcome.count+' 个时段已配对':'尚无后续实绩配对'}</span></div>
  {v.outcome&&<div>后续平均绝对误差 {n(v.outcome.before)} → {n(v.outcome.after)} MW</div>}
  {v.active&&<div>{v.selected.map(k=>parts[k]).join(' · ')}</div>}
  {!archived?<div>逐条复核归档后可申请试用</div>:v.other?<div>需先撤回原试用版本</div>:!v.can_decide?<div>仅审核及发布人员可以确认</div>:!v.parts.length?<div>未满足试用条件</div>:<>
   {!v.active&&<div className="opt-choices">{v.parts.map(k=><label key={k}><input type="checkbox" disabled={busy} checked={choices.includes(k)} onChange={e=>choose(e.target.checked?[...choices,k]:choices.filter(x=>x!==k))}/>{parts[k]}</label>)}</div>}
   {!v.active&&<label>试用截止（资料时标 UTC）<input type="datetime-local" value={expiry} onChange={e=>setExpiry(e.target.value)} disabled={busy}/></label>}
   <div className="opt-controls"><label>审核依据<input aria-label="试用审核依据" value={reason} onChange={e=>edit(e.target.value)} disabled={busy} maxLength={1200}/></label>
   <button className="primary-button" type="button" disabled={busy||(!v.active&&(!expiry||!choices.length||choices.includes('strategy')&&!!v.strategy_groups?.length&&!strategySource))||reason.trim().length<3} onClick={()=>void send()}>{v.active?'确认撤回':'确认后续试用'}</button></div>
  </>}
  {problem&&<p role="alert" className="energy-error">{problem}</p>}
 </section>;
}
