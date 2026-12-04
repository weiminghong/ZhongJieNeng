import {useEffect,useState} from 'react';
import {fmt,useResource} from './api';
import type {Analysis,Evidence} from './energyTypes';

/** The diagnosis is attached to the immutable numerical review. */
export default function EnergyReviewDiagnosis({reviewId,choose}:{reviewId:string;choose:(start:string)=>void}){
 const r=useResource<{state:string;message?:string;analysis?:Analysis|null;evidence?:Evidence[]}>('/api/v1/energy/reviews/'+encodeURIComponent(reviewId)+'/analysis',0,2500);
 const [chosen,setChosen]=useState('');useEffect(()=>setChosen(''),[reviewId]);
 if(r.error)return <p className="energy-error" role="alert">复盘诊断暂未取得：{r.error}</p>;
 if(!r.data)return <p role="status">正在读取本次复盘诊断…</p>;
 if(r.data.state==='not_requested')return <p className="energy-muted">{r.data.message}</p>;
 const analysis=r.data.analysis,facts=r.data.evidence||[],fact=facts.find(f=>f.id===chosen);
 return <section className="energy-review-diagnosis"><h3>本次复盘诊断</h3>{analysis?<><p>{analysis.summary}</p>{analysis.recommendations.slice(0,1).map((item,i)=><article key={i}><h4>{item.title}</h4><p>{item.text}</p><div className="energy-fact-chips">{item.evidence.map(id=>facts.find(f=>f.id===id)).filter((f):f is Evidence=>!!f).map(f=><button key={f.id} onClick={()=>{setChosen(f.id);if(f.start)choose(f.start);}}>{f.name}{f.value!==null?' '+fmt(f.value)+' '+f.unit:''}</button>)}</div></article>)}</>:<p role="status">{r.data.message||'正在核对本次固定样本、人工差量与参考案例。'}</p>}{fact&&<div><h4>{fact.name}</h4><p>{fact.text}</p>{fact.source_location&&<p className="energy-muted">{fact.source_location}</p>}</div>}<p className="energy-muted">诊断不自动确认为经验；模型、规则更新须经过验证和人工审核。</p></section>;
}
