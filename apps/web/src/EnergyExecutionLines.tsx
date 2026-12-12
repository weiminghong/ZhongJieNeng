import {useState} from 'react';
import {operationKey,request} from './api';
import BusinessSelect from './BusinessSelect';
import {Pages} from './EnergyDetail';
import type {EPlan} from './energyTypes';
import type {PlanBusinessState} from './EnergyPlanBusinessFields';
export default function EnergyExecutionLines({plan,state,changed}:{plan:EPlan;state:PlanBusinessState;changed:()=>void}){
 const [record,setRecord]=useState(''),[rows,setRows]=useState<Record<string,{quantity:string;amount:string}>>({}),[page,setPage]=useState(0),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const selected=state.executions.find(r=>r.record.id===record)?.record,points=plan.points.filter(p=>selected&&selected.start<=p.start&&selected.end>=p.end);
 async function save(){if(!selected||busy)return;const chosen=points.filter(p=>rows[p.start]&&Object.values(rows[p.start]).some(v=>v.trim()));if(!chosen.length){setError('请明确至少一个分配区间');return;}setBusy(true);setError('');try{await request('/api/v1/energy/plans/'+plan.id+'/business/execution-lines',{key:operationKey(),payload:{record_id:record,rows:chosen.map(p=>({start:p.start,end:p.end,quantity:rows[p.start].quantity.trim()?Number(rows[p.start].quantity):null,amount:rows[p.start].amount.trim()?Number(rows[p.start].amount):null})),reason}});changed();setReason('');}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className="plan-business-editor"><h3>原件分时分配</h3><label>已关联原件<BusinessSelect aria-label="分配原件" value={record} onChange={e=>{setRecord(e.target.value);setRows({});setPage(0);}}><option value="">请选择</option>{state.executions.map(r=><option key={r.record.id} value={r.record.id}>{r.record.kind_name||({submission:'申报',clearing:'出清',metering:'计量',settlement:'账单'} as Record<string,string>)[r.record.kind]||'业务原件'} · {r.record.basis}</option>)}</BusinessSelect></label>
 {selected&&<><div className="plan-business-grid">{points.slice(page*5,page*5+5).map(p=><div key={p.start}>{(['quantity','amount'] as const).filter(k=>selected.values[k]!==undefined).map(k=><label key={k}>{p.start.slice(11,16)} UTC · {k==='quantity'?'电量 MWh':'金额'}<input type="number" step="any" aria-label={p.start.slice(11,16)+'分配'+k} value={rows[p.start]?.[k]||''} disabled={busy} onChange={e=>setRows(v=>({...v,[p.start]:{...(v[p.start]||{quantity:'',amount:''}),[k]:e.target.value}}))}/></label>)}</div>)}</div><Pages page={page} pages={Math.max(1,Math.ceil(points.length/5))} total={points.length} set={setPage}/></>}
 <label>分配依据<input aria-label="原件分配依据" value={reason} onChange={e=>setReason(e.target.value)}/></label><button type="button" disabled={busy||!record||reason.trim().length<3} onClick={()=>void save()}>保存明确分配并重新待对账</button>
 {error&&<p role="alert" className="energy-error">{error}</p>}</section>;
}

