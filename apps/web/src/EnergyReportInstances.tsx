import ChartZoom from './ChartZoom';
import {useEffect,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import {request,operationKey} from './api';
import EnergyDialog from './EnergyDialog';
import type {PeriodReportData} from './EnergyPeriodReport';
import './styles/energy-report-instances.css';

type Fields={conclusion:string;cause:string;action:string;condition?:string;verification?:string};
export type ReportInstance={id:string;section:string;title:string;facts:{label:string;text:string}[];fields:Fields;original_fields:Fields;evidence:string[];revision:number;token:string;state:string;review:{at:string;operator_name:string;reason:string}|null;history:{revision:number;fields:Fields;reason:string;at:string;operator_name:string}[]};
export type InstanceReview={items:ReportInstance[];hash:string;sequence:number;approved:number;total:number;can_archive:boolean};
type Draft={itemId:string;token:string;operation:'edit'|'needs_info';fields:Fields;reason:string};
const sections:Record<string,string>={prediction:'预测与修正',adoption:'方案与人工调整',risk:'风险与处置',settlement:'执行与结算',improvement:'问题与改进',experience:'可留存经验'};
const fields:Record<keyof Fields,string>={conclusion:'复盘结论',cause:'原因分析',action:'改进建议',condition:'适用条件',verification:'后续验证'};
const time=(value:string)=>value.replace('T',' ').slice(0,16)+' UTC';

export default function EnergyReportInstances({report:p,children,changed,editingChanged,evidence,keepExperience}:{report:PeriodReportData;children?:ReactNode;changed:()=>void;editingChanged:(value:boolean)=>void;evidence:(item:ReportInstance)=>void;keepExperience?:(item:ReportInstance)=>void}){
 const storageKey='period-instance-draft:'+p.id;
 const [draft,setDraft]=useState<Draft|null>(()=>{try{return JSON.parse(sessionStorage.getItem(storageKey)||'null');}catch{return null;}});
 const [override,setOverride]=useState<InstanceReview|null>(null),[busy,setBusy]=useState(false),[problem,setProblem]=useState(''),[history,setHistory]=useState<ReportInstance|null>(null),[pages,setPages]=useState<Record<string,number>>({});
 const live=useRef(true),commands=useRef<Record<string,{fingerprint:string;key:string}>>({});
 const original=p.instance_review;
 const state=override&&override.sequence>(original?.sequence||0)?override:original;
 useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 useEffect(()=>{editingChanged(!!draft);if(draft)sessionStorage.setItem(storageKey,JSON.stringify(draft));else sessionStorage.removeItem(storageKey);},[draft,storageKey,editingChanged]);
 useEffect(()=>{if(!draft)return;const warn=(event:BeforeUnloadEvent)=>{event.preventDefault();};window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn);},[draft]);
 useEffect(()=>()=>editingChanged(false),[editingChanged]);
 function start(item:ReportInstance,operation:'edit'|'needs_info'){
  if(draft||busy)return;setProblem('');setDraft({itemId:item.id,token:item.token,operation,fields:{...item.fields},reason:''});
 }
 async function save(item:ReportInstance,operation:'edit'|'approve'|'needs_info'){
  if(busy)return;
  const payload={item_id:item.id,expected_token:draft?.itemId===item.id?draft.token:item.token,operation,...(operation==='edit'?{fields:draft!.fields}:{}),reason:operation==='approve'?'':draft!.reason.trim()};
  const fingerprint=JSON.stringify(payload),prior=commands.current[item.id];if(!prior||prior.fingerprint!==fingerprint)commands.current[item.id]={fingerprint,key:operationKey()};
  setBusy(true);setProblem('');
  try{const result=await request<{instance_review:InstanceReview}>('/api/v1/energy/period-reports/'+encodeURIComponent(p.id)+'/instances',{key:commands.current[item.id].key,payload});if(!live.current)return;setOverride(old=>!old||result.instance_review.sequence>=old.sequence?result.instance_review:old);setDraft(null);delete commands.current[item.id];changed();}
  catch(error){if(live.current)setProblem((error as Error).message);}finally{if(live.current)setBusy(false);}
 }
 const readonly=!!p.archive||!p.can_confirm||p.evidence?.status!=='verified';
 return <div className="epr-reader report-instance-reader" data-report-id={p.id}>
  {!!p.body.instance_protocol&&state&&state.items.length>0&&<header className="mq-report-lead">
   <div><span>{p.period==='day'?'日报':p.period==='week'?'周报':'月报'} · 覆盖 {p.body.covered_hours} / {p.body.expected_hours} 小时</span><small>{p.archive?'已归档':'已审核 '+state.approved+' / '+state.total+' 项'}</small></div>
   <h2>{p.body.analysis.brief?p.body.summary:state.items[0].fields.conclusion||state.items[0].title}</h2>
   <p>{p.body.analysis.brief?'按已保存的原始观测与同点预测计算':state.items[0].facts[0]?state.items[0].facts[0].label+' '+state.items[0].facts[0].text:''}</p>
  </header>}
  {!p.body.instance_protocol&&p.body.analysis.mode==='llm_assisted'&&p.body.analysis.status==='succeeded'&&p.body.summary&&<p className="report-instance-summary">{p.body.summary}</p>}
  {p.body.analysis.mode==='deterministic_tools_only'&&<p className="report-instance-mode" role="status">{p.body.analysis.brief?'依据固定指标生成 · 未调用大模型':'本版未生成专业文字'}</p>}
  {problem&&<p className="energy-error" role="alert">{problem}</p>}
  {Object.entries(sections).map(([key,name])=>{
   const items=state?.items.filter(x=>x.section===key)||[],page=Math.min(pages[key]||0,Math.max(0,Math.ceil(items.length/5)-1));
   return <section className="report-instance-group" key={key} aria-label={name}><h2>{name}</h2>
    {!items.length&&<p className="energy-empty">暂无实例</p>}
    {items.slice(page*5,page*5+5).map(item=>{
     const active=draft?.itemId===item.id?draft:null,edit=active?.operation==='edit',stateName=active?'修订中':({pending:'待审核',approved:'已通过',needs_info:'需补充',legacy_archived:'原版已归档'}[item.state]||'待审核');
     const unchanged=active&&JSON.stringify(active.fields)===JSON.stringify(item.fields);
     return <article className="report-instance" key={item.id} aria-label={item.title} data-instance-id={item.id}>
      <header className="report-instance-heading"><h3>{item.title}</h3><span className="report-instance-state" data-state={active?'editing':item.state}>{stateName}</span>{item.revision>0&&<span className="report-instance-revision">人工修订第{item.revision}版</span>}</header>
      {!!item.facts.length&&<InstanceFacts facts={item.facts}/>}
      <div className="report-instance-analysis">{(Object.keys(fields) as (keyof Fields)[]).filter(key=>key in item.fields).map(key=><div className="report-instance-field" key={key}>{edit?<label>{fields[key]}<textarea aria-label={fields[key]} value={active.fields[key]} maxLength={4000} disabled={busy} rows={3} onChange={e=>setDraft({...active,fields:{...active.fields,[key]:e.target.value}})}/></label>:<><span>{fields[key]}</span><p>{item.fields[key]||'未生成'}</p></>}</div>)}</div>
      <div className="report-instance-evidence"><button type="button" className="energy-text-button" onClick={()=>evidence(item)}>查看关联依据</button>{(item.revision>0||edit)&&<button type="button" className="energy-text-button" onClick={()=>setHistory(item)}>查看生成原稿与修订记录</button>}</div>
      {item.review&&<p className="report-instance-review-record">{item.state==='approved'?'审核':'补充要求'} {item.review.operator_name} · {time(item.review.at)}{item.review.reason&&' · '+item.review.reason}</p>}
      {active&&<label className="report-instance-reason">{edit?'修订理由':'补充要求'}<textarea aria-label={edit?'修订理由':'补充要求'} value={active.reason} maxLength={1200} rows={2} disabled={busy} onChange={e=>setDraft({...active,reason:e.target.value})}/></label>}
      {!readonly&&<div className="report-instance-actions">{active?<><button type="button" className="primary-button" disabled={busy||active.reason.trim().length<3||!!edit&&!!unchanged} onClick={()=>void save(item,active.operation)}>{edit?'保存修订':'提交补充要求'}</button><button type="button" disabled={busy} onClick={()=>{setDraft(null);setProblem('');}}>取消</button></>:<>{item.state!=='approved'&&<button type="button" disabled={busy||!!draft||p.body.analysis.status==='provider_failed'} onClick={()=>void save(item,'approve')}>通过本条</button>}<button type="button" disabled={busy||!!draft} onClick={()=>start(item,'edit')}>人工修订</button>{item.state!=='needs_info'&&<button type="button" className="energy-text-button" disabled={busy||!!draft} onClick={()=>start(item,'needs_info')}>需补充</button>}</>}</div>}
      {p.archive&&p.can_confirm&&item.state==='approved'&&item.fields.conclusion.trim()&&!p.lessons.some(l=>l.instance_id===item.id)&&keepExperience&&<div className="report-instance-actions"><button type="button" onClick={()=>keepExperience(item)}>留存本条经验</button></div>}
     </article>;
    })}
    {items.length>5&&<nav className="epr-pages" aria-label={name+'实例分页'}><button type="button" disabled={!page||!!draft} onClick={()=>setPages({...pages,[key]:page-1})}>上一页</button><span>{page+1} / {Math.ceil(items.length/5)}</span><button type="button" disabled={(page+1)*5>=items.length||!!draft} onClick={()=>setPages({...pages,[key]:page+1})}>下一页</button></nav>}
   </section>;
  })}
  <div className="report-instance-archive"><strong>{p.archive&&state?.items.some(x=>x.state==='legacy_archived')?'原报告已整版归档':<>本版审核 {state?.approved||0} / {state?.total||0} 项通过</>}</strong>{children}</div>
  {history&&<EnergyDialog title="生成原稿与人工修订" close={()=>setHistory(null)}><div className="report-instance-history"><h3>生成原稿</h3>{(Object.keys(fields) as (keyof Fields)[]).filter(key=>key in history.original_fields).map(key=><div key={key}><b>{fields[key]}</b><p>{history.original_fields[key]||'未生成'}</p></div>)}{history.history.map(item=><section key={item.revision}><h3>人工修订第{item.revision}版</h3><p>{item.operator_name} · {time(item.at)} · {item.reason}</p>{(Object.keys(fields) as (keyof Fields)[]).filter(key=>key in item.fields).map(key=><div key={key}><b>{fields[key]}</b><p>{item.fields[key]||'未填写'}</p></div>)}</section>)}</div></EnergyDialog>}
 </div>;
}

function InstanceFacts({facts}:{facts:ReportInstance['facts']}){
 // Preserve the reported text. Draw only when both displayed MAE values have the same explicit unit.
 const metrics=facts.filter(f=>f.label.includes('平均绝对误差'));
 const pairs=metrics.map(f=>f.text.match(/^(\d+(?:\.\d+)?)\s+(MW|美元\/MWh)$/));
 const maximum=pairs.length===2&&pairs[0]&&pairs[1]&&pairs[0][2]===pairs[1][2]?Math.max(Number(pairs[0][1]),Number(pairs[1][1])):0;
 return <dl className="report-instance-facts">{facts.map((fact,index)=>{
  const position=metrics.indexOf(fact);
  const value=pairs[position];
  return <div key={index} data-metric={position>=0}>
   <dt>{fact.label}{position===1&&maximum>0&&<ChartZoom compact label="误差对比" render={()=><InstanceFacts facts={facts}/>}/>}</dt><dd>{fact.text}</dd>
   {maximum>0&&value&&<div className="mq-metric-track" aria-hidden="true"><span data-series={position} style={{width:(Number(value[1])/maximum*100)+'%'}}/></div>}
  </div>;
 })}</dl>;
}
