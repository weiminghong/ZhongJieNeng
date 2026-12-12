import {useState} from 'react';
import {operationKey,request,useResource} from './api';
import {businessNumber,type PlanBusinessState} from './EnergyPlanBusinessFields';
type Mapping={values:Record<string,string>;valid_from:string;valid_until:string;timezone:string;interval_minutes:number;revision:number};
type Data={scope:{day:string;market:string;entity:string;unit:string;timezone:string;interval_minutes:number}|null;mapping:Mapping|null;fields:{key:string;name:string}[];common:Record<string,string>;native_intervals:number;calendar_intervals:number|null;can_write:boolean;editable:boolean;requires_business_draft:boolean};
export default function EnergyOperatingDay({planId,state,changed}:{planId:string;state:PlanBusinessState|null;changed:()=>void}){
 const [revision,setRevision]=useState(0),[editing,setEditing]=useState(false),[values,setValues]=useState<Record<string,string>>({}),[lo,setLo]=useState(''),[hi,setHi]=useState(''),[zone,setZone]=useState(''),[minutes,setMinutes]=useState(''),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const route='/api/v1/energy/plans/'+planId+'/business/day',resource=useResource<Data>(route,revision),data=resource.data;
 function edit(){setValues({...data?.common,...data?.mapping?.values});setLo(data?.mapping?.valid_from.slice(0,19)||'');setHi(data?.mapping?.valid_until.slice(0,19)||'');setZone(data?.mapping?.timezone||'');setMinutes(String(data?.mapping?.interval_minutes||''));setEditing(true);}
 async function save(){if(busy)return;setBusy(true);setError('');try{await request(route,{key:operationKey(),payload:{business_draft_id:state?.draft?.id,values,valid_from:lo+'Z',valid_until:hi+'Z',timezone:zone,interval_minutes:Number(minutes),reason}});setRevision(n=>n+1);changed();setEditing(false);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className="plan-business-editor" aria-label="运行日档案">
 {data?.scope&&<dl className="plan-business-contract">{[['市场',data.scope.market],['主体',data.scope.entity],['交易单元',data.scope.unit],['业务日',data.scope.day],['交付时区',data.scope.timezone],['交付粒度',data.scope.interval_minutes+' 分钟'],['市场日历区间',businessNumber(data.calendar_intervals)],['本版方案区间',businessNumber(data.native_intervals)]].map(([k,v])=><div key={String(k)}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>}
 {!data?.scope&&!resource.loading&&<p>本版尚未登记交易单元映射。</p>}
 {data?.can_write&&data.editable&&!data.requires_business_draft&&!editing&&<button type="button" onClick={edit}>{data.mapping?'另存映射版本':'登记对象与市场日历'}</button>}
 {editing&&<><div className="plan-business-grid">{data?.fields.map(f=><label key={f.key}>{f.name}<input aria-label={'映射'+f.name} value={values[f.key]||''} onChange={e=>setValues(v=>({...v,[f.key]:e.target.value}))}/></label>)}
 <label>有效起始 · UTC<input type="datetime-local" step="1" aria-label="映射有效起始" value={lo} onChange={e=>setLo(e.target.value)}/></label>
 <label>有效结束 · UTC<input type="datetime-local" step="1" aria-label="映射有效结束" value={hi} onChange={e=>setHi(e.target.value)}/></label>
 <label>市场日时区<select aria-label="市场日时区" value={zone} onChange={e=>setZone(e.target.value)}><option value="">请选择</option><option value="UTC">UTC</option><option value="Asia/Shanghai">北京时间</option><option value="America/Los_Angeles">洛杉矶时间</option></select></label>
 <label>交付粒度<select aria-label="交付粒度" value={minutes} onChange={e=>setMinutes(e.target.value)}><option value="">请选择</option>{[5,15,30,60].map(x=><option key={x} value={x}>{x} 分钟</option>)}</select></label></div>
 <label>登记依据<input aria-label="运行日登记依据" value={reason} onChange={e=>setReason(e.target.value)}/></label><button type="button" disabled={busy} onClick={()=>setEditing(false)}>取消</button><button type="button" disabled={busy||!lo||!hi||!zone||!minutes||reason.trim().length<3} onClick={()=>void save()}>保存运行日映射</button></>}
 {(error||resource.error)&&<p role="alert" className="energy-error">{error||resource.error}</p>}
 </section>;
}

