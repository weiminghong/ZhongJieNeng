import BusinessSelect from "./BusinessSelect";
import BoundedSelect from "./BoundedSelect";
import type { OperatingField, OperatingModel, OperatingSummary } from './operatingTypes';
import { businessText } from './presentation';
export type ClauseChoice={id:string;name:string};
export function valuesForFields(fields:OperatingField[],values:Record<string,any>){const out:Record<string,any>={};for(const field of fields){let v=values[field.key];if(v===''||v===undefined||v===null)continue;if(field.type==='datetime'&&typeof v==='string'&&!/Z$|[+-]\d\d:\d\d$/.test(v))v=v+(v.length===16?':00':'')+'+08:00';if(field.type==='boolean'&&typeof v==='string')v=v==='true';out[field.key]=v;}return out;}
export default function OperatingFields({fields,values,change,records,models,clauses,disabled=false}:{fields:OperatingField[];values:Record<string,any>;change:(value:Record<string,any>)=>void;records:OperatingSummary[];models:OperatingModel[];clauses:ClauseChoice[];disabled?:boolean}){
 return <div className="business-form-grid">{fields.map(f=>{const v=values[f.key];const set=(value:any)=>change({...values,[f.key]:value});
 if(f.type==='reference'){const opts=f.reference==='model'?models.map(m=>({id:m.id,name:m.name+' · '+m.task_name})):f.reference==='clause'?clauses:records.filter(r=>(f.reference==='any'||r.kind===f.reference)&&!['rejected','withdrawn','released'].includes(r.state)).map(r=>({id:r.id,name:r.name+' · 第'+r.version+'版 · '+r.state_name}));const selected=Array.isArray(v)?v:[];
 return <div key={f.key} className="operating-reference"><label>{f.label}{f.required?' *':''}<BoundedSelect disabled={disabled} value={f.multiple?'':v||''} onChange={e=>set(f.multiple?Array.from(new Set([...selected,e.target.value].filter(Boolean))):e.target.value)}><option value="">请选择{f.label}</option>{opts.map(o=><option key={o.id} value={o.id}>{businessText(o.name)}</option>)}</BoundedSelect></label>{f.multiple&&<ul>{selected.map((id:string)=><li key={id}>{businessText(opts.find(o=>o.id===id)?.name||'已选记录，需核对可用权限')}<button type="button" disabled={disabled} onClick={()=>set(selected.filter((x:string)=>x!==id))}>移除</button></li>)}</ul>}</div>;
 }
 if(f.type==='select'||f.type==='boolean')return <label key={f.key}>{f.label}{f.required?' *':''}<BusinessSelect disabled={disabled} value={v===undefined?'':String(v)} onChange={e=>set(e.target.value)}><option value="">请选择</option>{f.type==='boolean'?<><option value="true">是 / 通过</option><option value="false">否 / 不通过</option></>:f.options.map(o=><option key={o.value} value={o.value}>{o.label}</option>)}</BusinessSelect></label>;
 const type=f.type==='datetime'?'datetime-local':f.type==='date'?'date':f.type==='number'?'number':'text';
 if(['source_ref','reason','assumption','qualification_basis','feature_basis','evidence','applicability_basis','exceptions','contract_basis','rights_basis','message','purpose'].includes(f.key))return <label className="business-form-wide" key={f.key}>{f.label}{f.required?' *':''}<textarea rows={2} disabled={disabled} value={v??''} onChange={e=>set(e.target.value)} /></label>;
 return <label key={f.key}>{f.label}{f.required?' *':''}<input disabled={disabled} type={type} step={type==='number'?'any':undefined} value={v??''} onChange={e=>set(e.target.value)} /></label>;
 })}</div>;
}
