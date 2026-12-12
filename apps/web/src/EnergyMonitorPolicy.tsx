import {useEffect,useRef,useState} from 'react';
import {request,useResource,operationKey} from './api';
import {Pages} from './EnergyDetail';
import {businessNumber} from './EnergyPlanBusinessFields';
import './styles/energy-rolling.css';

type Rule={target:string;enabled:boolean;threshold:number;cooldown_seconds:number;revision:number};
type Edit={key:string;name:string;unit:string;enabled:boolean;threshold:string;cooldown:string;known:boolean};
type Event={adaptive?:{count:number;threshold:number};policy_revision:number;id:string;name:string;cutoff:string;triggered:boolean;state:string;peak:{error:number;start:string}|null;unit:string;review:{revision:number;result:string;reason:string;handling?:{state:string}}|null};
type Data={policy:{revision:number;rules:Rule[]};targets:{key:string;name:string;unit:string}[];events:Event[];can_write:boolean;can_review:boolean;reviewed:number;accuracy:number|null;feedback_counts:Record<string,number>;unreviewed:number};

export default function EnergyMonitorPolicy({sourceId}:{sourceId:string}){
 return <Monitor key={sourceId} sourceId={sourceId}/>;
}
function Monitor({sourceId}:{sourceId:string}){
 const [version,setVersion]=useState(0),[rows,setRows]=useState<Edit[]>([]),[base,setBase]=useState(0);
 const [reason,setReason]=useState(''),[page,setPage]=useState(0),[chosen,setChosen]=useState<Event|null>(null),[result,setResult]=useState('');
 const [handling,handle]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 const live=useRef(true),working=useRef(false),attempt=useRef<{signature:string;key:string}|null>(null);
 useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 const root='/api/v1/energy/monitor-policy',query='?source_id='+encodeURIComponent(sourceId);
 const data=useResource<Data>(root+query,version),v=data.data,policy=v?.policy;
 const enabled=policy?.rules.filter(r=>r.enabled)||[];
 function edit(){
  if(!policy||!v)return;
  setBase(policy.revision);setChosen(null);setReason('');setError('');
  setRows(v.targets.map(t=>{
   const rule=policy.rules.find(r=>r.target===t.key);
   return {...t,known:!!rule,enabled:!!rule?.enabled,threshold:String(rule?.threshold??''),cooldown:String(rule?.cooldown_seconds??'')};
  }));
 }
 function change(key:string,patch:Partial<Edit>){setRows(old=>old.map(r=>r.key===key?{...r,...patch}:r));}
 const configured=rows.filter(r=>r.known||r.enabled);
 const invalid=!configured.length||configured.some(r=>!r.threshold.trim()||!r.cooldown.trim()||Number(r.threshold)<0||Number(r.cooldown)<0||Number(r.cooldown)>86400||!Number.isInteger(Number(r.cooldown)));
 function cancel(){setRows([]);setChosen(null);setResult('');setReason('');setError('');}
 async function save(){
  if(working.current)return;
  const payload=chosen?{event_id:chosen.id,expected_revision:chosen.review?.revision||0,result,reason,confirmed:true,...(handling&&['confirmed','missed'].includes(result)?{handling}:{})}:
   {expected_revision:base,rules:configured.map(r=>({target:r.key,enabled:r.enabled,threshold:Number(r.threshold),cooldown_seconds:Number(r.cooldown)})),reason};
  const url=root+(chosen?'/feedback':'')+query,signature=JSON.stringify([url,payload]);
  if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};
  working.current=true;setBusy(true);setError('');
  try{
   await request(url,{key:attempt.current.key,payload});
   if(live.current){setVersion(n=>n+1);cancel();setPage(0);attempt.current=null;}
  }catch(e){if(live.current)setError((e as Error).message);}
  finally{working.current=false;if(live.current)setBusy(false);}
 }
 return <section className="plan-business-editor">
  <header className="plan-business-options"><h3>偏差监测 · 已启用 {enabled.length} 项</h3>
  {v?.can_write&&!rows.length&&!chosen&&<button type="button" onClick={edit}>配置监测条件</button>}</header>
  {!!rows.length?<div className="rolling-monitor">
   {rows.map(r=><div key={r.key} className="rolling-condition">
    <label className="rolling-toggle"><input type="checkbox" checked={r.enabled} onChange={e=>change(r.key,{enabled:e.target.checked})} disabled={busy}/>{r.name}</label>
    <label>阈值 · {r.unit}<input type="number" min="0" step="any" aria-label={r.name+'阈值'} value={r.threshold} disabled={!r.enabled||busy} onChange={e=>change(r.key,{threshold:e.target.value})}/></label>
    <label>冷却秒数<input type="number" min="0" step="1" max="86400" aria-label={r.name+'冷却秒数'} value={r.cooldown} disabled={!r.enabled||busy} onChange={e=>change(r.key,{cooldown:e.target.value})}/></label>
   </div>)}
  </div>:<dl className="plan-business-contract">{enabled.map(r=>{
   const t=v?.targets.find(x=>x.key===r.target);
   return <div key={r.target}><dt>{t?.name}</dt><dd>{businessNumber(r.threshold)} {t?.unit} · 冷却 {r.cooldown_seconds} 秒</dd></div>;
  })}</dl>}
  {chosen&&<label>{chosen.name} · {chosen.cutoff.slice(0,16).replace('T',' ')} UTC
   <select aria-label="监测核对结果" value={result} onChange={e=>{setResult(e.target.value);handle(chosen.review?.result===e.target.value?chosen.review?.handling?.state||'':'');}}>
    <option value="">请选择</option>{chosen.triggered?<><option value="confirmed">确认需处理</option><option value="false_alarm">业务误报</option></>:<><option value="missed">业务漏报</option><option value="correct_negative">未发生异常，正确未报</option></>}
   </select>
  </label>}
  {chosen&&['confirmed','missed'].includes(result)&&<label>处置进度<select aria-label="处置进度" value={handling} onChange={e=>handle(e.target.value)}>
   {!['claimed','escalated','resolved'].includes(chosen.review?.handling?.state||'')&&<option value="">待接单</option>}
   <option value="claimed">由我接单</option>
   {chosen.review?.handling?.state!=='resolved'&&<option value="escalated">升级处理</option>}
   {['claimed','resolved'].includes(chosen.review?.handling?.state||'')&&<option value="resolved">核查后解除</option>}
  </select></label>}
  {(!!rows.length||chosen)&&<div className="rolling-actions">
    <label>{chosen?'核对依据':'条件依据'}<input value={reason} maxLength={1200} disabled={busy} onChange={e=>setReason(e.target.value)}/></label>
    <button className="primary-button" type="button" disabled={busy||reason.trim().length<3||(chosen?!result:invalid)} onClick={()=>void save()}>{chosen?'确认反馈记录':'保存监测版本'}</button>
    <button type="button" disabled={busy} onClick={cancel}>取消</button>
  </div>}
  {(error||data.error)&&<p role="alert" className="energy-error">{error||data.error}</p>}
  {v&&!!enabled.length&&<p>本版已核 {v.reviewed} 次，待核 {v.unreviewed} 次。命中 {v.feedback_counts.confirmed}，误报 {v.feedback_counts.false_alarm}，漏报 {v.feedback_counts.missed}，正确未报 {v.feedback_counts.correct_negative}。</p>}
  <table className="plan-business-table"><thead><tr><th>业务截止</th><th>监测目标</th><th>最新偏差或变幅</th><th>事件状态</th><th>反馈</th></tr></thead><tbody>
   {v?.events.slice(page*5,page*5+5).map(e=><tr key={e.id}>
    <th>{e.cutoff.slice(0,16).replace('T',' ')} UTC</th>
    <td data-label="目标">{e.name}<small>第{e.policy_revision}版</small></td>
    <td data-label="误差">{businessNumber(e.peak?.error)} {e.unit}{e.peak&&<small>{e.peak.start.slice(11,16)} UTC</small>}{e.adaptive&&<small>自适应阈值 {businessNumber(e.adaptive.threshold)} · {e.adaptive.count} 段</small>}</td>
    <td data-label="状态">{({triggered:'达到阈值',below_threshold:'未达到阈值',cooldown:'冷却中',missing_pairs:'缺共同样本'} as Record<string,string>)[e.state]}</td>
    <td data-label="反馈">{e.review&&<span>{{confirmed:'确认命中',false_alarm:'误报',missed:'漏报',correct_negative:'正确未报'}[e.review.result]}</span>}
     {e.review?.handling&&<span>　{{pending:'待接单',claimed:'处理中',escalated:'已升级',resolved:'已解除',dismissed:''}[e.review.handling.state]}</span>}
     {v.can_review&&e.peak&&<button disabled={busy||!!rows.length||!!chosen} type="button" onClick={()=>{setChosen(e);setResult(e.review?.result||'');handle(e.review?.handling?.state==='pending'?'':e.review?.handling?.state||'');setReason('');}}>核对事件</button>}
    </td></tr>)}
  </tbody></table>
  <Pages page={page} pages={Math.max(1,Math.ceil((v?.events.length||0)/5))} total={v?.events.length||0} set={setPage}/>
 </section>;
}
