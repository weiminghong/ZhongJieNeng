import EnergyEvaluationPolicy from './EnergyEvaluationPolicy';
import EnergyMonitorPolicy from './EnergyMonitorPolicy';
import {useState} from 'react';
import {useResource} from './api';
import {Pages} from './EnergyDetail';
export default function EnergyInputContracts({sourceId}:{sourceId:string}){
 const data=useResource<{contracts:{key:string;name:string;variables:string[];state:string;required_fields:string[]}[];receipts:{id:string;kind:string;state:string;row_count:number;issue_count:number;basis:string;created_at:string}[]}>('/api/v1/energy/input-contracts?source_id='+sourceId);
 const [page,setPage]=useState(0),[selected,setSelected]=useState('');const item=data.data?.contracts.find(x=>x.key===selected);
 const names:Record<string,string>={awaiting_sample:'待提供样例',needs_correction:'样例待补正',schema_validated_pending_binding:'字段校验通过，待模型输入绑定'};
 return <section className="plan-business-editor" aria-label="资料接入合同"><EnergyMonitorPolicy sourceId={sourceId}/><EnergyEvaluationPolicy sourceId={sourceId}/><table className="plan-business-table"><thead><tr><th>资料类别</th><th>变量</th><th>接入状态</th><th>操作</th></tr></thead><tbody>{data.data?.contracts.slice(page*5,page*5+5).map(x=><tr key={x.key}><th>{x.name}</th><td data-label="变量">{x.variables.join('、')}</td><td data-label="状态">{names[x.state]}</td><td><button type="button" onClick={()=>setSelected(x.key)}>查看字段要求</button></td></tr>)}</tbody></table><Pages page={page} pages={Math.max(1,Math.ceil((data.data?.contracts.length||0)/5))} total={data.data?.contracts.length||0} set={setPage}/>{item&&<section><h3>{item.name}</h3><ul>{item.required_fields.map(x=><li key={x}>{x}</li>)}</ul>{data.data?.receipts.filter(r=>r.kind===item.key).slice(0,5).map(r=><p key={r.id}>{r.created_at.slice(0,16).replace('T',' ')} UTC · {r.row_count} 行 · {r.issue_count} 项待处理 · {r.basis}</p>)}</section>}{data.error&&<p role="alert" className="energy-error">{data.error}</p>}</section>;
}
