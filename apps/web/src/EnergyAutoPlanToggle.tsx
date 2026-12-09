import {useEffect,useRef,useState} from 'react';
import {operationKey,request,useResource} from './api';
import './styles/energy-auto-plan.css';

type Setting={enabled:boolean;revision:number;can_control:boolean};
export default function EnergyAutoPlanToggle({sourceId}:{sourceId:string}){
 const [version,setVersion]=useState(0),[acknowledged,setAcknowledged]=useState<Setting|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const resource=useResource<Setting>('/api/v1/energy/sources/'+encodeURIComponent(sourceId)+'/auto-plan',version,10000);
 const controller=useRef<AbortController|null>(null),intent=useRef<{body:string;key:string}|null>(null);
 useEffect(()=>()=>controller.current?.abort(),[]);
 const setting=acknowledged&&(!resource.data||acknowledged.revision>=resource.data.revision)?acknowledged:resource.data;
 const canControl=resource.data?.can_control===true;
 async function change(){
  if(!setting||!canControl||busy||resource.error)return;
  const payload={enabled:!setting.enabled,expected_revision:setting.revision},body=JSON.stringify(payload);
  if(intent.current?.body!==body)intent.current={body,key:operationKey()};
  const active=new AbortController();controller.current=active;setBusy(true);setError('');
  try{
   const saved=await request<Omit<Setting,'can_control'>>('/api/v1/energy/sources/'+encodeURIComponent(sourceId)+'/auto-plan',{key:intent.current.key,payload},active.signal);
   if(!active.signal.aborted){setAcknowledged({...saved,can_control:setting.can_control});intent.current=null;}
  }catch(e){if(!active.signal.aborted)setError((e as Error).message);}
  finally{if(!active.signal.aborted){setBusy(false);setVersion(v=>v+1);}}
 }
 return <div className="energy-auto-plan" aria-busy={busy||!setting}>
  <label><span>方案自动调整</span>{setting?<input type="checkbox" role="switch" aria-label="方案自动调整" checked={setting.enabled} disabled={!canControl||busy||!!resource.error} onChange={()=>void change()}/>:<span role="status">{resource.error?'—':'…'}</span>}</label>
  {(error||resource.error)&&<span role="alert" className="energy-error">{error||resource.error}</span>}
 </div>;
}
