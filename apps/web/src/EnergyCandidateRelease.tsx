import {useState} from 'react';
import {request,operationKey} from './api';
export default function EnergyCandidateRelease({id,acceptance,release,changed}:{id:string;acceptance?:{decision:string}|null;release?:{revision:number;state:string;reason:string}|null;changed:()=>void}){
 const [action,setAction]=useState(''),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 if(acceptance?.decision!=='accept'&&release?.state!=='trial_approved')return null;
 async function save(){if(busy)return;setBusy(true);setError('');try{await request('/api/v1/energy/improvements/'+id+'/release',{key:operationKey(),payload:{expected_revision:release?.revision||0,action,reason,confirmed:true}});changed();setReason('');}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className="review-business-form"><h4>发布岗试运行审批</h4>{release&&<p>{({trial_approved:'已批准限定范围试运行',observing:'继续观察',withdrawn:'已撤回'} as Record<string,string>)[release.state]} · {release.reason}</p>}<label>处理决定<select aria-label="试运行处理决定" value={action} onChange={e=>setAction(e.target.value)}><option value="">请选择</option><option value="approve_trial">批准已验证范围</option><option value="observe">继续观察</option><option value="withdraw">撤回试运行批准</option></select></label><label>审批依据<input aria-label="试运行审批依据" value={reason} onChange={e=>setReason(e.target.value)}/></label><button type="button" disabled={busy||!action||reason.trim().length<3} onClick={()=>void save()}>保存发布岗审批</button>{error&&<p role="alert" className="energy-error">{error}</p>}</section>;
}

