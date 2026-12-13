import {useEffect,useRef,useState} from 'react';
import {request,useResource,operationKey} from './api';
import BusinessSelect from './BusinessSelect';
import {Pages} from './EnergyDetail';
import EnergyCapacityPeriods,{type CapacityEdit} from './EnergyCapacityPeriods';
import {businessNumber,type PlanBusinessState} from './EnergyPlanBusinessFields';
type Field={key:string;name:string;kind:string};
type Point={start:string;end:string;[key:string]:string|number|null};
type Part={kind:string;name:string;values:Record<string,string|number|{start:string;quantity:number}[]|{start:string;available_capacity:number;dispatch_limit:number;basis:string}[]>;missing:string[];revision:number;state:string;derived?:Point[]};
type Data={business_revision:number;business_draft_id:string|null;schemas:{key:string;name:string;fields:Field[]}[];profile:Part|null;components:Part[];common_values:Record<string,string>;editable:boolean;can_write:boolean;requires_business_draft:boolean};
export default function EnergyBusinessTasks({planId,state,changed}:{planId:string;state:PlanBusinessState|null;changed:()=>void}){
 const [revision,setRevision]=useState(0),[selected,setSelected]=useState(''),[editing,setEditing]=useState(false),[values,setValues]=useState<Record<string,string>>({}),[curve,setCurve]=useState<Record<string,string>>({}),[page,setPage]=useState(0),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [periods,setPeriods]=useState<CapacityEdit[]>([]);
 const route='/api/v1/energy/plans/'+planId+'/business/profile',resource=useResource<Data>(route,revision);
 const pinned=useRef<{id:string;revision:number}|null>(null);
 const data=resource.data,parts=data?.components||(data?.profile?[data.profile]:[]),kind=selected||data?.profile?.kind||parts[0]?.kind||'',part=parts.find(r=>r.kind===kind),schema=data?.schemas.find(s=>s.key===kind),canEdit=data?.can_write&&data.editable&&!data.requires_business_draft;
 const live=useRef(true),working=useRef(false),attempt=useRef<{signature:string;key:string}|null>(null);useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 useEffect(()=>{if(data?.business_draft_id&&data.business_revision>=(pinned.current?.revision||0))pinned.current={id:data.business_draft_id,revision:data.business_revision};},[data?.business_draft_id,data?.business_revision]);
 function pick(value:string){setSelected(value);setPage(0);setReason('');setError('');const saved=parts.find(p=>p.kind===value);setValues({...data?.common_values,...Object.fromEntries(Object.entries(saved?.values||{}).filter(([,v])=>!Array.isArray(v)).map(([k,v])=>[k,String(v)]))});setCurve(Object.fromEntries(((saved?.values.green_rows||[]) as {start:string;quantity:number}[]).map(r=>[r.start,String(r.quantity)])));
 setPeriods(((saved?.values.capacity_periods||[]) as {start:string;available_capacity:number;dispatch_limit:number;basis:string}[]).map(r=>({...r,available_capacity:String(r.available_capacity),dispatch_limit:String(r.dispatch_limit)})));}
 function edit(){pick(kind);setEditing(true);}
 async function save(retire=false){
  if(!kind||working.current)return;
  const typed:Record<string,unknown>={};
  for(const field of schema?.fields||[]){
   const value=values[field.key];
   if(field.kind==='capacity'){
    if(periods.some(r=>!r.available_capacity.trim()||!r.dispatch_limit.trim()||r.basis.trim().length<3)){setError('请填齐分时容量、调度上限及依据');return;}
    if(periods.length||part?.values.capacity_periods)typed[field.key]=periods.map(r=>({...r,available_capacity:Number(r.available_capacity),dispatch_limit:Number(r.dispatch_limit)}));
    continue;
   }
   if(field.kind==='curve'){typed[field.key]=Object.entries(curve).filter(([,v])=>v.trim()).map(([start,v])=>({start,quantity:Number(v)}));continue;}
   if(!value?.trim())continue;typed[field.key]=field.kind==='number'?Number(value):field.kind==='time'?new Date(value.replace(/(?:Z|\+00:00)$/,'')+'Z').toISOString():value;
  }
  const payload={kind,values:typed,...(retire?{operation:"retire"}:{}),business_draft_id:pinned.current?.id||data?.business_draft_id||state?.draft?.id,reason},signature=JSON.stringify(payload);
  if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};working.current=true;setBusy(true);setError('');
  try{const result=await request<{business_draft_id:string;business_revision:number}>(route,{key:attempt.current.key,payload});pinned.current={id:result.business_draft_id,revision:result.business_revision};if(live.current){setRevision(n=>n+1);changed();setEditing(false);setReason('');attempt.current=null;}}
  catch(e){if(live.current)setError((e as Error).message);}finally{working.current=false;if(live.current)setBusy(false);}
 }
 return <section className="plan-business-editor" aria-label="组合业务分项">
  {state?.declaration&&<div className="plan-business-options"><strong>{state.declaration.name}</strong><span>本版评估时点 {state.declaration.evaluated_at.slice(0,16).replace('T',' ')} UTC</span></div>}
  <table className="plan-business-table"><thead><tr><th>业务分项</th><th>本版状态</th><th>操作</th></tr></thead><tbody>{data?.schemas.map(s=>{const saved=parts.find(p=>p.kind===s.key);return <tr key={s.key}><th>{s.name}</th><td>{saved?'第'+saved.revision+'版 · '+(saved.missing.length?'待补 '+saved.missing.length+'项':'已保存'):'未登记'}</td><td><button type="button" disabled={editing||busy} onClick={()=>pick(s.key)}>{saved?'查看分项':'登记条件'}</button></td></tr>;})}</tbody></table>
  {part&&!editing&&<><h3>{part.name} · 第{part.revision}版</h3><dl className="plan-business-contract">{schema?.fields.filter(f=>part.values[f.key]!==undefined).map(f=>{const v=part.values[f.key];return <div key={f.key}><dt>{f.name}</dt><dd>{Array.isArray(v)?v.length+' 个分时区间':typeof v==='number'?businessNumber(v):v}</dd></div>;})}</dl>
  {!!part.derived?.length&&<><table className="plan-business-table"><thead><tr><th>时段 · UTC</th>{(kind==='generation'?['物理参考 · MW','约束后计划 · MW','参考削减 · MW','估算电量 · MWh']:['日前成交 · MWh','预计电量 · MWh','敞口 · MWh','超出调整限额 · MWh']).map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{part.derived.slice(page*5,page*5+5).map(p=><tr key={p.start}><th>{p.start.slice(11,16)}</th>{(kind==='generation'?['physical_reference','planned_power','reduction','estimated_energy']:['committed_quantity','forecast_energy','quantity_exposure','uncovered_after_declared_limit']).map(k=><td key={k}>{businessNumber(p[k] as number|null)}</td>)}</tr>)}</tbody></table><Pages page={page} pages={Math.max(1,Math.ceil(part.derived.length/5))} total={part.derived.length} set={setPage}/></>}
  {!!part.missing.length&&<ul>{part.missing.map(x=><li key={x}>{x}</li>)}</ul>}</>}
  {!editing&&canEdit&&<button type="button" disabled={!kind} onClick={edit}>{part?'另存本分项':'填写本分项'}</button>}
  {editing&&<><label>业务分项<BusinessSelect aria-label="业务任务类型" value={kind} disabled={busy} onChange={e=>pick(e.target.value)}><option value="">请选择</option>{data?.schemas.map(s=><option key={s.key} value={s.key}>{s.name}</option>)}</BusinessSelect></label>
   <div className="plan-business-grid">{schema?.fields.filter(f=>!['curve','capacity'].includes(f.kind)).map(f=><label key={f.key}>{f.name}{f.kind==='time'?<input type="datetime-local" step="1" aria-label={f.name} value={(values[f.key]||'').slice(0,19)} disabled={busy} onChange={e=>setValues(v=>({...v,[f.key]:e.target.value}))}/>:<input type={f.kind==='number'?'number':'text'} step={f.kind==='number'?'any':undefined} aria-label={f.name} value={values[f.key]||''} disabled={busy} onChange={e=>setValues(v=>({...v,[f.key]:e.target.value}))}/ >}</label>)}</div>
   {kind==='generation'&&<EnergyCapacityPeriods starts={state?.draft?.body.rows.map(r=>r.start)||[]} items={periods} set={setPeriods} busy={busy}/>}
   {kind==='green'&&<><h3>分时属性电量 · MWh</h3><div className="plan-business-grid">{state?.draft?.body.rows.slice(page*5,page*5+5).map(r=><label key={r.start}>{r.start.slice(11,16)} UTC<input type="number" min="0" step="any" aria-label={r.start.slice(11,16)+' 属性电量'} value={curve[r.start]||''} disabled={busy} onChange={e=>setCurve(v=>({...v,[r.start]:e.target.value}))}/></label>)}</div><Pages page={page} pages={Math.max(1,Math.ceil((state?.draft?.body.rows.length||0)/5))} total={state?.draft?.body.rows.length||0} set={setPage}/></>}
   <label>保存依据<input aria-label="业务任务保存依据" maxLength={1200} value={reason} disabled={busy} onChange={e=>setReason(e.target.value)}/></label><div className="plan-business-actions"><button type="button" disabled={busy} onClick={()=>setEditing(false)}>取消</button><button type="button" className="primary-button" disabled={busy||!kind||reason.trim().length<3} onClick={()=>void save()}>保存分项并待重新研判</button>{part&&<button type="button" disabled={busy||reason.trim().length<3} onClick={()=>void save(true)}>撤下本版分项并待重新研判</button>}</div>
  </>}
  {data?.requires_business_draft&&<p>请先保存合同与申报草案。</p>}{(error||resource.error)&&<p role="alert" className="energy-error">{error||resource.error}</p>}
 </section>;
}

