import EnergyDisclosure from './EnergyDisclosure';
import {useEffect,useRef,useState} from 'react';
import {ChevronLeft,ChevronRight} from 'lucide-react';
import {fmt,request,useResource} from './api';
import Chart,{baseOption,color} from './Chart';
import type {EChartsOption} from 'echarts';
import type {Line} from './EnergyCharts';
import {Pages,marketTime} from './EnergyDetail';
import EnergyDialog from './EnergyDialog';
import type {EContext,Evidence} from './energyTypes';
import './styles/energy-comparisons.css';

type Measure='pv'|'price';
type ValuePoint={start:string;end:string;pv:number|null;price:number|null};
type Metric={count:number;mae:number|null};
type Definition={forecast_source?:string;strategy_name?:string;strategy_version?:number|string;program_name?:string;basis?:string|string[]|{description?:string};parameters?:Record<string,unknown>};
type Candidate={key:string;name:string;kind?:string;status:string;status_name:string;points:ValuePoint[];metrics:{pv:Metric|null;price:Metric|null};missing:string[];definition:Definition;distinct?:boolean;same_as?:string|null};
type PairMetric={count:number;left_mae:number|null;right_mae:number|null;mae_delta:number|null;left_name?:string;right_name?:string};
type Comparison={key:string;name:string;status:string;status_name:string;common:{pv:string[];price:string[]};points:{start:string;pv_delta:number|null;price_delta:number|null}[];metrics:{pv:PairMetric|null;price:PairMetric|null};missing:string[]};
export type EnergyComparisonReport={
 id?:string;created_at?:string;snapshot_hash:string;
 scope:{source_id:string;day:string;cutoff:string;observed_until:string;mode:string;purpose:string;plan_id:string;bundle_id?:string;review_id?:string;actual_targets?:Record<Measure,string>};
 structured_plan:{purpose:string;decision_variables:{key:string;name:string;unit:string}[];triggers:string[];constraints:string[];missing:string[];next_actions:string[]};
 actuals?:{start:string;pv:number|null;price:number|null}[];source_of_actual?:string;candidates:Candidate[];groups:Candidate[];comparisons:Comparison[];money:{available:false;missing:string[]};evidence:Evidence[];
};
type SavedIndex={items:{id:string;created_at:string;scope?:{observed_until?:string};name?:string;status_name?:string}[];page:number;pages:number;total:number};
type StrategyChoice={id:string;name:string;origin:string;purpose:string;version:number;program_name:string;basis:{plan_id?:string;description?:string};parameters:Record<string,unknown>};
type StrategyIndex={items:StrategyChoice[];page:number;pages:number;total:number};
type ScopePayload={candidate_strategy_ids?:string[];source_id:string;day:string;cutoff:string;mode:string;context_key:string;bundle_id?:string;plan_id:string;review_id?:string;observed_until?:string};
type Props={ctx:EContext;planId:string;selected:string;choose:(start:string)=>void;revision?:number;reviewId?:string;observedUntil?:string};

const signed=(value:number|null|undefined)=>value===null||value===undefined?'—':(value>0?'+':'')+fmt(value);
const clock=(value:string)=>value.slice(11,16);
const dateTime=(value:string)=>value.slice(0,16).replace('T',' ');
function operationKey(){
 if(globalThis.crypto?.randomUUID)return globalThis.crypto.randomUUID();
 const bytes=globalThis.crypto.getRandomValues(new Uint8Array(12));
 return 'comparison-'+Array.from(bytes,x=>x.toString(16).padStart(2,'0')).join('');
}
function visibleText(value:unknown):string[]{
 if(typeof value==='string')return [value];
 if(Array.isArray(value))return value.filter((v):v is string=>typeof v==='string');
 if(value&&typeof value==='object'&&'description' in value&&typeof value.description==='string')return [value.description];
 return [];
}

export default function EnergyComparisons({ctx,planId,selected,choose,revision=0,reviewId,observedUntil}:Props){
 const baseScopeKey=[ctx.context_key,ctx.bundle_id||'',planId,reviewId||'',observedUntil||''].join('|');
 const [ruleSelection,setRuleSelection]=useState<{scope:string;items:StrategyChoice[]}>({scope:'',items:[]}),[chooser,setChooser]=useState(false),[builder,setBuilder]=useState(false),[saveIntent,setSaveIntent]=useState<{scope:string;hash:string}|null>(null);
 const ruleChoices=ruleSelection.scope===baseScopeKey?ruleSelection.items:[],scopeKey=baseScopeKey+'|'+ruleChoices.map(r=>r.id).join(',');
 const current=useRef(scopeKey),epoch=useRef(0);if(current.current!==scopeKey){current.current=scopeKey;epoch.current+=1;}
 const [selection,setSelection]=useState({scope:'',id:''});
 const savedId=selection.scope===scopeKey?selection.id:'';
 const [loaded,setLoaded]=useState<{scope:string;id:string;data:EnergyComparisonReport}|null>(null);
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[reason,setReason]=useState(''),[message,setMessage]=useState(''),[listRevision,setListRevision]=useState(0);
 const payload:ScopePayload={source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode,context_key:ctx.context_key,plan_id:planId,candidate_strategy_ids:ruleChoices.map(r=>r.id),...(ctx.bundle_id?{bundle_id:ctx.bundle_id}:{}),...(reviewId?{review_id:reviewId}:{}),...(observedUntil?{observed_until:observedUntil}:{})};
 useEffect(()=>{setReason('');setBusy(false);setSaveIntent(null);},[scopeKey]);
 useEffect(()=>{setChooser(false);setBuilder(false);setMessage('');},[baseScopeKey]);
 useEffect(()=>{
  if(!planId)return;
  const controller=new AbortController();setError('');
  const value=JSON.parse(JSON.stringify(payload)) as ScopePayload;
  const pending=savedId?request<EnergyComparisonReport>('/api/v1/energy/comparisons/'+encodeURIComponent(savedId),undefined,controller.signal):request<EnergyComparisonReport>('/api/v1/energy/comparisons/preview',{key:operationKey(),payload:value},controller.signal);
  void pending.then(data=>{
   if(controller.signal.aborted||current.current!==scopeKey)return;
   if(data.scope.source_id!==ctx.source_id||data.scope.day!==ctx.day||data.scope.mode!==ctx.mode||data.scope.plan_id!==planId||Date.parse(data.scope.cutoff)!==Date.parse(ctx.cutoff))throw new Error('对照与当前方案范围不同，请返回原方案查看。');
   setLoaded({scope:scopeKey,id:savedId,data});
  }).catch(e=>{if(!controller.signal.aborted&&current.current===scopeKey)setError((e as Error).message);});
  return()=>controller.abort();
 },[scopeKey,savedId,revision]);
 const report=loaded?.scope===scopeKey&&loaded.id===savedId?loaded.data:null,latestPreview=useRef('');latestPreview.current=report?.snapshot_hash||'';
 async function save(){
  if(busy||!report||savedId||reason.trim().length<3||saveIntent?.scope!==scopeKey||saveIntent.hash!==report.snapshot_hash)return;
  const fixedScope=scopeKey,fixedEpoch=epoch.current,fixedHash=report.snapshot_hash;setBusy(true);setError('');setMessage('');
  try{
   const result=await request<EnergyComparisonReport>('/api/v1/energy/comparisons',{key:operationKey(),payload:{...payload,reason:reason.trim(),preview_hash:report.snapshot_hash}});
   if(current.current!==fixedScope||epoch.current!==fixedEpoch||latestPreview.current!==fixedHash)return;
   if(!result.id)throw new Error('对照未返回保存结果，请在原方案核对记录，勿重复提交。');
   setLoaded({scope:fixedScope,id:result.id,data:result});setSelection({scope:fixedScope,id:result.id});setListRevision(x=>x+1);setMessage('本次对照快照已保存。');setReason('');setSaveIntent(null);
  }catch(e){if(current.current===fixedScope&&epoch.current===fixedEpoch&&latestPreview.current===fixedHash)setError((e as Error).message);}finally{if(current.current===fixedScope&&epoch.current===fixedEpoch)setBusy(false);}
 }
 if(!planId)return <section className="energy-section energy-comparison-empty"><h2>方案对照</h2><p>先打开一份保存方案，再核对其候选、采用规则与共同样本。</p></section>;
 return <section className="energy-section energy-comparisons" aria-label="结构化方案与分组对照">
  <header className="energy-comparison-heading"><div><h2>方案对照</h2><span>{ctx.day} · {savedId?'固定对照快照':'当前方案预览'}</span></div><div className="energy-comparison-header-actions"><SnapshotPicker planId={planId} value={savedId} label={savedId?(report?.created_at?dateTime(report.created_at)+' UTC':'保存对照快照'):'当前范围 · 未保存'} revision={String(revision)+':'+listRevision} disabled={busy} change={id=>{setSelection({scope:scopeKey,id});setMessage('');}}/>{report&&!savedId&&<button className="primary-button" disabled={busy} onClick={()=>{setSaveIntent({scope:scopeKey,hash:report.snapshot_hash});setReason('');}}>保存本次对照</button>}</div></header>
  {error&&<p className="energy-error" role="alert">{error}</p>}
  {message&&<p className="energy-success" role="status">{message}</p>}
  {report&&!savedId&&<div className="energy-comparison-setup"><button disabled={busy} onClick={()=>setChooser(true)}>选择额外研究规则{ruleChoices.length?' · '+ruleChoices.length+'项':''}</button><button disabled={busy} onClick={()=>setBuilder(true)}>填写边界研究候选</button><span>只加入明确登记的采用规则</span></div>}
  {report&&chooser&&<StrategyPicker sourceId={ctx.source_id} purpose={report.scope.purpose} planId={planId} values={ruleChoices} close={()=>setChooser(false)} change={items=>{if(current.current!==scopeKey)return;setRuleSelection({scope:baseScopeKey,items});setSelection({scope:'',id:''});setChooser(false);setMessage('');}}/>}
  {report&&builder&&<StrategyBuilder sourceId={ctx.source_id} purpose={report.scope.purpose} close={()=>setBuilder(false)} created={rule=>{if(current.current!==scopeKey)return;setBuilder(false);setRuleSelection({scope:baseScopeKey,items:[...ruleChoices.filter(r=>r.id!==rule.id).slice(0,1),rule]});setSelection({scope:'',id:''});setMessage('研究规则已保存，并加入当前技术候选。');}}/>}

  {report&&!error?<EnergyComparisonReportView report={report} selected={selected} choose={choose}/>:!error&&<p className="energy-comparison-empty" role="status" aria-live="polite">正在核对固定方案、采用规则与实绩范围…</p>}
  {saveIntent&&report&&<EnergyDialog title="保存研究对照" close={()=>setSaveIntent(null)}><form className="energy-comparison-save" onSubmit={e=>{e.preventDefault();void save();}}><p>{report.scope.day} UTC · 实绩截至 {dateTime(report.scope.observed_until)} UTC</p><label>保存理由<input aria-label="对照保存理由" value={reason} onChange={e=>setReason(e.target.value)} minLength={3} maxLength={1200} required placeholder="说明本次对照用途" disabled={busy}/></label>{error&&<p className="energy-error" role="alert">{error}</p>}{saveIntent.scope!==scopeKey||saveIntent.hash!==report.snapshot_hash?<p className="energy-error">范围或预览已变化，请关闭后核对当前结果再保存。</p>:null}<button className="primary-button" type="submit" disabled={busy||reason.trim().length<3||saveIntent.scope!==scopeKey||saveIntent.hash!==report.snapshot_hash}>{busy?'正在保存…':'确认保存对照'}</button></form></EnergyDialog>}

 </section>;
}

function ComparisonChart({label,labels,lines,unit,selected,choose}:{label:string;labels:string[];lines:Line[];unit:string;selected:string;choose:(index:number)=>void}){
 const colors=['data','primary','warning','success','data'];
 return <div className="energy-chart energy-comparison-chart"><Chart label={label} theme="standard-light" onPoint={choose} option={()=>({...baseOption(),legend:{type:'scroll',top:3,left:3,right:3,textStyle:{fontSize:10,color:color('on-surface-variant')},pageTextStyle:{color:color('on-surface-variant')}},grid:{left:57,right:18,top:49,bottom:31},tooltip:{trigger:'axis',renderMode:'richText',confine:true,valueFormatter:(v:unknown)=>typeof v==='number'?fmt(v)+' '+unit:'—'},xAxis:{type:'category',data:labels,boundaryGap:false,axisLabel:{interval:Math.max(0,Math.floor(labels.length/8)-1),hideOverlap:true,showMinLabel:true,showMaxLabel:true}},yAxis:{type:'value',name:unit,nameTextStyle:{align:'left'},axisLabel:{formatter:(v:number)=>fmt(v,0)},splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series:lines.map((line,i)=>({name:line.name,type:'line',data:line.values,connectNulls:false,showSymbol:true,symbol:line.style==='actual'?'rect':['triangle','circle','diamond','roundRect','pin'][i%5],symbolSize:4,itemStyle:{color:color(line.style==='actual'?'on-surface-variant':colors[i%colors.length])},lineStyle:{width:line.style==='actual'?1.5:2,type:line.style==='actual'?'dashed':line.style==='reference'?'dotted':'solid'},markLine:i===0?{silent:true,symbol:'none',label:{show:false},lineStyle:{color:color('data'),type:'dashed'},data:[{yAxis:0},...(labels.includes(selected)?[{xAxis:selected}]:[])]}:undefined}))} as EChartsOption)}/></div>;
}

function StrategyPicker({sourceId,purpose,planId,values,close,change}:{sourceId:string;purpose:string;planId:string;values:StrategyChoice[];close:()=>void;change:(values:StrategyChoice[])=>void}){
 const [query,setQuery]=useState(''),[page,setPage]=useState(0),[choices,setChoices]=useState(values);
 const resource=useResource<StrategyIndex>('/api/v1/energy/strategies?'+new URLSearchParams({source_id:sourceId,purpose,page:String(page),query}));
 function toggle(item:StrategyChoice){setChoices(old=>old.some(s=>s.id===item.id)?old.filter(s=>s.id!==item.id):old.length<2?[...old,item]:old);}
 return <EnergyDialog title="选择研究采用规则" close={close}><div className="energy-comparison-picker"><p>每次最多加入两个额外规则，与原基线和固定方案比较。</p><input type="search" aria-label="搜索研究采用规则" placeholder="搜索规则名称" maxLength={120} value={query} onChange={e=>{setQuery(e.target.value);setPage(0);}}/>{resource.error&&<p className="energy-error" role="alert">{resource.error}</p>}{resource.loading&&<p role="status">正在读取已登记规则…</p>}<ul>{resource.data?.items.map(item=>{const active=choices.some(c=>c.id===item.id),wrongSource=!['research_reference','project_agent'].includes(item.origin),wrongPlan=!!item.basis.plan_id&&item.basis.plan_id!==planId;return <li key={item.id}><button aria-pressed={active} disabled={wrongSource||wrongPlan||!active&&choices.length>=2} onClick={()=>toggle(item)}><span>{item.name} · 第{item.version}版</span><small>{wrongSource?'此企业或外部规则不作技术候选':wrongPlan?'绑定另一份方案，不能挪用':item.program_name}</small></button></li>;})}</ul>{resource.data&&!resource.data.items.length&&<p className="energy-empty">尚无符合条件的已存规则，可返回填写明确边界。</p>}{resource.data&&<Pages page={resource.data.page} pages={resource.data.pages} set={setPage} total={resource.data.total}/>}<div className="energy-comparison-picker-actions"><span>已选 {choices.length} / 2 项</span><button className="primary-button" onClick={()=>change(choices)}>用于本次对照</button></div></div></EnergyDialog>;
}

function StrategyBuilder({sourceId,purpose,close,created}:{sourceId:string;purpose:string;close:()=>void;created:(rule:StrategyChoice)=>void}){
 const [name,setName]=useState(''),[objective,setObjective]=useState(''),[basis,setBasis]=useState(''),[values,setValues]=useState<Record<string,string>>({pv_min:'',pv_max:'',price_min:'',price_max:''}),[busy,setBusy]=useState(false),[error,setError]=useState(''),[savedId,setSavedId]=useState('');
 const fields=[{key:'pv_min',name:'功率下限',unit:'MW'},{key:'pv_max',name:'功率上限',unit:'MW'},{key:'price_min',name:'价格下限',unit:'美元/MWh'},{key:'price_max',name:'价格上限',unit:'美元/MWh'}];
 async function submit(){
  if(busy||savedId)return;setError('');
  const entries=fields.filter(f=>values[f.key]!=='');
  if(!entries.length){setError('请至少填写一个有明确依据的边界，其余保持空白。');return;}
  if(entries.some(f=>!Number.isFinite(Number(values[f.key])))){setError('边界须为有限数字。');return;}
  setBusy(true);
  try{
   const definition={objective:objective.trim(),decision_variables:Array.from(new Set(entries.map(f=>f.key.startsWith('pv_')?'pv':'price'))),triggers:['人工明确选用本规则后应用于所选固定参考'],constraints:['所填边界仅作为本次研究假设，不代表正式市场约束'],missing:['尚未核验为企业正式交易规则'],next_actions:['核对候选差量与共同样本，由人工决定是否采用']};
   const parameters=Object.fromEntries(entries.map(f=>[f.key,{value:Number(values[f.key]),unit:f.unit,basis:basis.trim(),kind:'assumption'}]));
   const result=await request<{strategy_id:string}>('/api/v1/energy/strategies',{key:operationKey(),payload:{source_id:sourceId,name:name.trim(),origin:'research_reference',purpose,program:'bounded_reference',definition,parameters,basis:{kind:'declared_assumption',description:basis.trim()}}});
   setSavedId(result.strategy_id);
   const rule=await request<StrategyChoice>('/api/v1/energy/strategies/'+encodeURIComponent(result.strategy_id));created(rule);
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 return <EnergyDialog title="填写边界研究候选" close={close}><form className="energy-comparison-builder" onSubmit={e=>{e.preventDefault();void submit();}}><p>各项为空起步。已填写的边界按下列依据作为研究假设使用。</p><label>候选名称<input aria-label="研究候选名称" value={name} onChange={e=>setName(e.target.value)} minLength={3} maxLength={120} required disabled={busy||!!savedId}/></label><label>本次目的<input aria-label="研究候选目的" value={objective} onChange={e=>setObjective(e.target.value)} minLength={3} maxLength={1200} required disabled={busy||!!savedId}/></label><div className="energy-comparison-bounds">{fields.map(f=><label key={f.key}>{f.name}<small>{f.unit}</small><input type="number" aria-label={f.name} step="any" min={f.key.startsWith('pv_')?0:undefined} value={values[f.key]} onChange={e=>setValues(v=>({...v,[f.key]:e.target.value}))} placeholder="不设边界" disabled={busy||!!savedId}/></label>)}</div><label>本次各边界的假设依据<textarea aria-label="研究边界假设依据" value={basis} onChange={e=>setBasis(e.target.value)} minLength={3} maxLength={1200} rows={3} required disabled={busy||!!savedId}/></label>{error&&<p className="energy-error" role="alert">{error}</p>}{savedId&&<p role="status">规则已保存；若读取未完成，请关闭后从“选择额外研究规则”查看，勿重复登记。</p>}<button className="primary-button" type="submit" disabled={busy||!!savedId||name.trim().length<3||objective.trim().length<3||basis.trim().length<3}>{busy?'正在保存…':'保存规则并比较'}</button></form></EnergyDialog>;
}

function SnapshotPicker({planId,value,label,revision,disabled,change}:{planId:string;value:string;label:string;revision:string;disabled:boolean;change:(id:string)=>void}){
 const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[page,setPage]=useState(0);
 const endpoint=open?'/api/v1/energy/plans/'+encodeURIComponent(planId)+'/comparisons?'+new URLSearchParams({query,page:String(page)}):null;
 const index=useResource<SavedIndex>(endpoint,revision);
 useEffect(()=>{setOpen(false);setPage(0);setQuery('');},[planId]);
 function select(id:string){change(id);setOpen(false);}
 return <><button className="energy-comparison-picker-button" aria-label="选择对照记录" aria-haspopup="dialog" disabled={disabled} onClick={()=>setOpen(true)}><span>对照记录</span><b>{label}</b></button>{open&&<EnergyDialog title="选择对照记录" close={()=>setOpen(false)}><div className="energy-comparison-picker"><input type="search" aria-label="搜索对照记录" placeholder="搜索业务日期" maxLength={80} value={query} onChange={e=>{setQuery(e.target.value);setPage(0);}}/><button className="energy-comparison-current-choice" aria-pressed={!value} onClick={()=>select('')}>当前范围 · 未保存</button>{index.error&&<p className="energy-error" role="alert">{index.error}</p>}{index.loading&&<p role="status">正在读取保存对照…</p>}<ul>{index.data?.items.map((item,i)=><li key={item.id}><button aria-pressed={item.id===value} onClick={()=>select(item.id)}><span>第{index.data!.total-index.data!.page*5-i}次 · {dateTime(item.created_at)} UTC</span><small>{item.scope?.observed_until?'实绩截至 '+dateTime(item.scope.observed_until)+' UTC':item.status_name||'固定研究对照'}</small></button></li>)}</ul>{index.data&&!index.data.items.length&&<p className="energy-empty">没有符合搜索条件的保存对照。</p>}{index.data&&<Pages page={index.data.page} pages={index.data.pages} set={setPage} total={index.data.total}/>}</div></EnergyDialog>}</>;
}

function StrategyParameters({value}:{value:Definition['parameters']}){
 const names:Record<string,string>={pv_min:'功率下限',pv_max:'功率上限',price_min:'价格下限',price_max:'价格上限'};
 if(!value||!Object.keys(value).length)return null;
 return <dl className="energy-comparison-parameters">{Object.entries(value).map(([key,raw],i)=>{const p=raw&&typeof raw==='object'?raw as {value?:number;unit?:string;basis?:string;kind?:string}:{};return <div key={key}><dt>{names[key]||'研究参数'+(i+1)}<small>{p.kind==='assumption'?'明确研究假设':'绑定资料参数'}</small></dt><dd>{fmt(p.value)} <small>{p.unit}</small></dd>{p.basis&&<p>{p.basis}</p>}</div>;})}</dl>;
}

export function EnergyComparisonReportView({report,selected,choose,saveArea}:{report:EnergyComparisonReport;selected:string;choose:(start:string)=>void;saveArea?:React.ReactNode}){
 const [view,setView]=useState<'technical'|'groups'>('technical'),[measure,setMeasure]=useState<Measure>('pv'),[pairKey,setPairKey]=useState('B-A'),[page,setPage]=useState(0),[detail,setDetail]=useState<'point'|'decision'|'evidence'>('point'),[evidenceId,setEvidenceId]=useState(''),[candidateKey,setCandidateKey]=useState('');
 const candidates=view==='technical'?report.candidates:report.groups;
 const starts=Array.from(new Set(candidates.flatMap(c=>c.points.map(p=>p.start)))).sort((a,b)=>Date.parse(a)-Date.parse(b));
 const endAt=new Map(candidates.flatMap(c=>c.points.map(p=>[p.start,p.end] as const)));
 const chosenIndex=starts.indexOf(selected),unit=measure==='pv'?'MW':'美元/MWh',pair=report.comparisons.find(x=>x.key===pairKey)||report.comparisons[0];
 const pairMetric=pair?.metrics[measure],delta=pair?.points.find(p=>p.start===selected)?.[measure==='pv'?'pv_delta':'price_delta'];
 const pages=Math.max(1,Math.ceil(starts.length/6)),current=Math.min(page,pages-1);
 const chosenEvidence=report.evidence.find(e=>e.id===evidenceId),atPoint=report.evidence.filter(e=>e.start===selected),evidence=atPoint.length?atPoint:report.evidence.filter(e=>!e.start);
 const [evidencePage,setEvidencePage]=useState(0),evidencePages=Math.max(1,Math.ceil(evidence.length/5)),currentEvidence=Math.min(evidencePage,evidencePages-1);
 const available=candidates.filter(c=>c.points.some(p=>p[measure]!==null)&&c.distinct!==false),actualTarget=report.scope.actual_targets?.[measure]||(measure==='pv'?'功率实际':report.scope.purpose==='intraday'?'实时实际价格':'日前实际价格');
 const lines:Line[]=available.map((c,i)=>({name:c.name,values:starts.map(start=>c.points.find(p=>p.start===start)?.[measure]??null),style:(['reference','model','human','residual'] as const)[i%4]}));
 if(available.length&&report.actuals?.some(p=>p[measure]!==null))lines.push({name:measure==='pv'?'功率实际（模型配对口径）':actualTarget,values:starts.map(start=>report.actuals?.find(p=>p.start===start)?.[measure]??null),style:'actual'});
 const purpose=report.structured_plan,definitionCandidate=candidates.find(c=>c.key===candidateKey)||candidates[0];
 useEffect(()=>setEvidenceId(''),[selected,report.snapshot_hash]);
 function point(i:number){if(starts[i])choose(starts[i]);}
 return <>
  <div className="energy-comparison-toolbar"><nav className="energy-tabs" aria-label="对照类型"><button aria-current={view==='technical'?'page':undefined} onClick={()=>{setView('technical');setPage(0);}}>真实技术参考</button><button aria-current={view==='groups'?'page':undefined} onClick={()=>{setView('groups');setPage(0);}}>项目 A / B / C</button></nav><span>实绩截至 {dateTime(report.scope.observed_until)} UTC</span></div>
  <div className="energy-comparison-layout"><div className="energy-comparison-main">
   <p className="energy-comparison-purpose"><b>本次目的</b>{purpose.purpose}</p>
   <div className="energy-comparison-definitions">{candidates.map(c=><button key={c.key} aria-pressed={detail==='decision'&&definitionCandidate?.key===c.key} onClick={()=>{setCandidateKey(c.key);setDetail('decision');}}><strong>{c.name}</strong><span className={c.points.some(p=>p.pv!==null||p.price!==null)?'energy-comparison-ready':'energy-comparison-missing'}>{c.status_name}</span><small>{c.distinct===false&&c.same_as?'数值同于 '+(candidates.find(x=>x.key===c.same_as)?.name||'已有参考'):c.definition.forecast_source||c.missing[0]||'查看采用规则'}</small></button>)}</div>
   <div className="energy-comparison-chart-heading"><nav className="energy-tabs" aria-label="对照指标"><button aria-current={measure==='pv'?'page':undefined} onClick={()=>setMeasure('pv')}>功率</button><button aria-current={measure==='price'?'page':undefined} onClick={()=>setMeasure('price')}>价格</button></nav><span>{view==='technical'?'技术参考不等同企业 A / B / C':'A 企业原系统 · B 项目功率 · C 项目量价与策略'}</span></div>
   {lines.length?<ComparisonChart label={view==='technical'?'真实技术参考同小时曲线':'项目三组同小时参考曲线'} labels={starts.map(clock)} lines={lines} unit={unit} selected={clock(selected)} choose={point}/>:<div className="energy-comparison-no-points"><h3>当前分组缺少可用参考曲线</h3><p>{candidates.flatMap(c=>c.missing).filter((s,i,a)=>a.indexOf(s)===i).slice(0,3).join('；')||'当前范围没有符合条件的保存结果。'}</p><button className="energy-text-button" onClick={()=>setView('technical')}>查看已有技术参考 →</button></div>}
   {view==='groups'&&pair&&<div className="energy-comparison-pairs"><nav aria-label="三组差量">{report.comparisons.map(c=><button key={c.key} aria-pressed={c.key===pair.key} onClick={()=>setPairKey(c.key)}>{c.key.replace('-',' − ')}</button>)}</nav><div><span>{pair.name}</span><strong>{signed(pairMetric?.mae_delta)} <small>{unit}</small></strong><p>{pairMetric?`${pairMetric.count}个共同小时 · 平均绝对误差变化`:(pair.missing[0]||pair.status_name)}</p></div></div>}

  </div><aside className="energy-comparison-detail" aria-label="同小时对照详情">
   <header><div><span>所选小时 · UTC</span><h3>{clock(selected)}{endAt.get(selected)?'—'+clock(endAt.get(selected)!):''}</h3><small>市场当地 {marketTime(selected)}</small></div><div><button aria-label="上一个对照时段" disabled={chosenIndex<=0} onClick={()=>point(chosenIndex-1)}><ChevronLeft size={16}/></button><button aria-label="下一个对照时段" disabled={chosenIndex<0||chosenIndex>=starts.length-1} onClick={()=>point(chosenIndex+1)}><ChevronRight size={16}/></button></div></header>
   <nav className="energy-tabs" aria-label="对照详情"><button aria-current={detail==='point'?'page':undefined} onClick={()=>setDetail('point')}>当前点</button><button aria-current={detail==='decision'?'page':undefined} onClick={()=>setDetail('decision')}>规则与缺项</button><button aria-current={detail==='evidence'?'page':undefined} onClick={()=>setDetail('evidence')}>依据</button></nav>
   {detail==='point'?<><dl className="energy-comparison-values">{candidates.map(c=><div key={c.key}><dt>{c.name}<small>{c.metrics[measure]?.count??0} 个实绩配对小时</small></dt><dd>{fmt(c.points.find(p=>p.start===selected)?.[measure])}<small>{unit}</small></dd></div>)}{report.actuals&&<div><dt>{actualTarget}</dt><dd>{fmt(report.actuals.find(p=>p.start===selected)?.[measure])}<small>{unit}</small></dd></div>}</dl>{view==='groups'&&pair&&<div className="energy-comparison-detail-section"><h4>{pair.key.replace('-',' − ')} · 同小时差量</h4><strong className="energy-comparison-delta">{signed(delta)} <small>{unit}</small></strong><p>{pair.common[measure].includes(selected)?'该小时进入两组共同样本。':pair.missing[0]||'该小时尚无两组成对结果。'}</p></div>}<p className="energy-comparison-money">正式金额未计算。<button className="energy-text-button" onClick={()=>setDetail('decision')}>查看缺项</button></p></>:detail==='decision'?<>
    <h4>采用规则与来源</h4><nav className="energy-comparison-rule-choices" aria-label="选择采用规则">{candidates.map(c=><button key={c.key} aria-pressed={definitionCandidate?.key===c.key} onClick={()=>setCandidateKey(c.key)}>{c.name}</button>)}</nav>{(definitionCandidate?[definitionCandidate]:[]).map(c=><article className="energy-comparison-rule" key={c.key}><h4>{c.name}</h4><dl><div><dt>来源</dt><dd>{c.definition.forecast_source||'尚未绑定'}</dd></div><div><dt>策略</dt><dd>{c.definition.strategy_name||'尚未登记'}{c.definition.strategy_version!==undefined?' · 第'+c.definition.strategy_version+'版':''}</dd></div>{c.definition.program_name&&<div><dt>采用方式</dt><dd>{c.definition.program_name}</dd></div>}</dl>{visibleText(c.definition.basis).map((t,i)=><p key={i}>{t}</p>)}<StrategyParameters value={c.definition.parameters}/>{c.missing.length>0&&<ul className="energy-comparison-missing-list">{c.missing.map((t,i)=><li key={i}>{t}</li>)}</ul>}</article>)}
    {purpose.decision_variables.length>0&&<p className="energy-comparison-variables">可调整：{purpose.decision_variables.map(v=>v.name+(v.unit?'（'+v.unit+'）':'')).join('、')}</p>}
    {(purpose.triggers.length>0||purpose.constraints.length>0)&&<EnergyDisclosure title={"触发与约束"}>{purpose.triggers.map((t,i)=><p key={'t'+i}>{t}</p>)}{purpose.constraints.map((t,i)=><p key={'c'+i}>{t}</p>)}</EnergyDisclosure>}
    {(purpose.missing.length>0||report.money.missing.length>0)&&<EnergyDisclosure title={"其他缺项与金额依据"}>{Array.from(new Set([...purpose.missing,...report.money.missing])).map((t,i)=><p key={i}>{t}</p>)}</EnergyDisclosure>}
    {purpose.next_actions.length>0&&<div className="energy-comparison-detail-section"><h4>下一步</h4><ol>{purpose.next_actions.map((t,i)=><li key={i}>{t}</li>)}</ol></div>}
   </>:<div className="energy-comparison-evidence">{chosenEvidence?<><button className="energy-text-button" onClick={()=>setEvidenceId('')}>← 返回依据列表</button><h4>{chosenEvidence.name}</h4>{chosenEvidence.value!==null&&<strong>{fmt(chosenEvidence.value)} <small>{chosenEvidence.unit}</small></strong>}<p>{chosenEvidence.text}</p>{chosenEvidence.source_location&&<p>{chosenEvidence.source_location}</p>}{chosenEvidence.document_id&&<a className="button" href={'/api/v1/energy/documents/'+encodeURIComponent(chosenEvidence.document_id)+'/original'} target="_blank" rel="noreferrer">查看原件</a>}</>:<>{evidence.slice(currentEvidence*5,currentEvidence*5+5).map(e=><button key={e.id} onClick={()=>{setEvidenceId(e.id);if(e.start)choose(e.start);}}><span>{e.name}</span><b>{e.value===null?'查看':fmt(e.value)+' '+e.unit}</b></button>)}{!evidence.length&&<p>当前小时没有额外绑定依据，请查看采用规则和缺项。</p>}<Pages page={currentEvidence} pages={evidencePages} set={setEvidencePage} total={evidence.length}/></>}</div>}
   {saveArea&&<div className="energy-comparison-save-area">{saveArea}</div>}
  </aside>
   <div className="energy-comparison-table"><h3>逐小时采用参考 <small>{unit}</small></h3>{starts.length?<><table><thead><tr><th>UTC 小时</th>{candidates.map(c=><th key={c.key}>{c.name}</th>)}</tr></thead><tbody>{starts.slice(current*6,current*6+6).map(start=><tr key={start} aria-selected={start===selected}><td><button aria-label={'定位'+clock(start)+'对照时段'} aria-pressed={start===selected} onClick={()=>choose(start)}>{clock(start)}</button></td>{candidates.map(c=><td key={c.key}>{fmt(c.points.find(p=>p.start===start)?.[measure])}</td>)}</tr>)}</tbody></table><Pages page={current} pages={pages} set={setPage} total={starts.length}/></>:<p className="energy-muted">此分组没有可列出的参考小时，缺项不记为零。</p>}</div>
  </div>
 </>;
}
