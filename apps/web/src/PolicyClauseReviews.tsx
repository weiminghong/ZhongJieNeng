import BusinessSelect from "./BusinessSelect";
import {useState,useEffect} from 'react';
import {useResource} from './api';
import {Panel,Status} from './components';
import {businessText} from './presentation';
type Reviews={versions:{id:string;name:string;issuer:string;document_number:string;source_url:string}[];selected:string|null;total:number;page:number;counts:Record<string,number>;items:{heading:string;text:string;page:number;decision:string;explanation:string;phases:string[];has_rule:boolean}[];notice:string};
export default function PolicyClauseReviews({revision}:{revision:number}){
 const [version,setVersion]=useState(''),[page,setPage]=useState(0);
 const q=new URLSearchParams({page:String(page),...(version?{version_id:version}:{})});
 const r=useResource<Reviews>('/api/v1/operations/policy-clauses?'+q,revision);
 useEffect(()=>setPage(0),[version]);
 const v=r.data?.versions.find(v=>v.id===(version||r.data?.selected));
 return <Panel title="官方政策来源与逐条核验结论" subtitle="每条说明已落实什么、影响哪一步、还缺什么。"><Status loading={r.loading} error={r.error}/>{r.data&&<><p>{r.data.notice}</p><div className="research-filters"><label>已核验原件<BusinessSelect aria-label="已核验政策原件" value={version||r.data.selected||''} onChange={e=>setVersion(e.target.value)}>{r.data.versions.map(v=><option key={v.id} value={v.id}>{businessText(v.name)}</option>)}</BusinessSelect></label></div>{v&&<p>{v.issuer} · {v.document_number} · <a href={v.source_url} target="_blank" rel="noreferrer">打开官方原文核对</a></p>}<p>{Object.entries(r.data.counts).map(([name,count])=>name+' '+count+'条').join('；')}</p><div className="research-filters"><button disabled={!page} onClick={()=>setPage(p=>p-1)}>上一页条款</button><span>第{page+1}页 / 共{Math.max(1,Math.ceil(r.data.total/12))}页</span><button disabled={(page+1)*12>=r.data.total} onClick={()=>setPage(p=>p+1)}>下一页条款</button></div>{r.data.items.map((c,i)=><article className="policy-evidence-item" key={i}><h3>原件第{c.page}页 · {businessText(c.heading)}</h3><p>{c.decision} · 影响{c.phases.join('、')}</p><p>{c.explanation}</p><p className="knowledge-original">{c.text}</p></article>)}{!r.data.total&&<p className="research-empty">尚未保存该权限范围内的逐条核验结果。</p>}</>}</Panel>;
}
