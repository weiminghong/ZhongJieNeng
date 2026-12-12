import {useEffect,useRef,useState} from 'react';
import {Download} from 'lucide-react';

export default function EnergyDocumentDownload({path,name,disabled}:{path:string;name:string;disabled:boolean}){
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 const pending=useRef<AbortController|null>(null);
 useEffect(()=>{setError('');setBusy(false);return ()=>{pending.current?.abort();pending.current=null;};},[path]);
 async function run(){
  if(pending.current)return;
  const op=new AbortController();pending.current=op;setBusy(true);setError('');
  try{
   const res=await fetch(path,{signal:op.signal,cache:'no-store'});
   if(!res.ok||!res.headers.get('content-type')?.includes('wordprocessingml')){
    if(!op.signal.aborted)setError(res.status===409?'版本或依据有变化，请核对后重新导出。':res.status===403?'当前账号无权导出。':'导出失败，请核对登录状态。');
    return;
   }
   const file=await res.blob();if(op.signal.aborted)return;
   const link=document.createElement('a'),url=URL.createObjectURL(file);
   const filename=res.headers.get('content-disposition')?.split("filename*=UTF-8''")[1];
   link.href=url;link.download=filename?decodeURIComponent(filename):name+'.docx';
   document.body.appendChild(link);link.click();link.remove();window.setTimeout(()=>URL.revokeObjectURL(url),15000);
  }catch{if(!op.signal.aborted)setError('文档生成失败，请重试。');}
  finally{if(pending.current===op){pending.current=null;setBusy(false);}}
 }
 return <><button className="trade-word-download" type="button" disabled={disabled||busy} onClick={()=>void run()} aria-label={'导出'+name} title="Word 文档"><Download aria-hidden="true" size={15}/><span>{busy?'导出中':'导出'+name}</span></button>{error&&<span role="alert" className="energy-error">{error}</span>}</>;
}
