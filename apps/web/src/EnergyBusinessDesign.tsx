import {useRef,useState} from 'react';
import {request,useResource,operationKey} from './api';
import EnergyDialog from './EnergyDialog';
import BusinessSelect from './BusinessSelect';
import {Pages} from './EnergyDetail';
import EnergyInputContracts from './EnergyInputContracts';
import EnergyQuotationCurve from './EnergyQuotationCurve';
import EnergyBusinessStress from './EnergyBusinessStress';
import EnergyOperatingDay from './EnergyOperatingDay';
import EnergyBusinessTasks from './EnergyBusinessTasks';
import EnergyStrategyComparison from './EnergyStrategyComparison';
import {businessNumber,type PlanBusinessState} from './EnergyPlanBusinessFields';
type Comparison={currency:string;id:string;count:number;before:number;after:number;difference:number;attribution:Record<string,number>;reason:string;created_at:string;excluded:{start:string;reason:string}[]};
function SavedComparison({planId}:{planId:string}){
 const [revision,setRevision]=useState(0),[baseline,setBaseline]=useState(''),[candidate,setCandidate]=useState(''),[chosen,setChosen]=useState(''),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[page,setPage]=useState(0);
 const route='/api/v1/energy/plans/'+planId+'/business/comparisons',data=useResource<{calculations:{id:string;name:string;phase:string}[];saved:Comparison[];can_write:boolean}>(route,revision);
 const comparison=data.data?.saved.find(x=>x.id===chosen)||data.data?.saved[0],attempt=useRef<{signature:string;key:string}|null>(null);
 async function save(){if(busy)return;const payload={baseline_id:baseline,candidate_id:candidate,reason},signature=JSON.stringify(payload);if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};setBusy(true);setError('');try{const result=await request<{id:string}>(route,{key:attempt.current.key,payload});setChosen(result.id);setRevision(n=>n+1);setReason('');attempt.current=null;}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className="plan-business-editor">{data.data?.can_write&&<><div className="plan-business-grid"><label>原版核算<BusinessSelect aria-label="原版核算" value={baseline} onChange={e=>setBaseline(e.target.value)}><option value="">请选择保存版本</option>{data.data.calculations.filter(x=>x.phase!=='expected').map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</BusinessSelect></label><label>候选核算<BusinessSelect aria-label="候选核算" value={candidate} onChange={e=>setCandidate(e.target.value)}><option value="">请选择保存版本</option>{data.data.calculations.filter(x=>x.phase!=='expected').map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</BusinessSelect></label></div><label>比较依据<input aria-label="价值比较依据" value={reason} maxLength={1200} disabled={busy} onChange={e=>setReason(e.target.value)}/></label><button type="button" disabled={busy||!baseline||!candidate||baseline===candidate||reason.trim().length<3} onClick={()=>void save()}>按共同样本计算并保存</button></>}
 {comparison&&<><h3>共同样本 {comparison.count} 个区间</h3><dl className="plan-business-contract">{[['原版扣费后参考',comparison.before],['候选扣费后参考',comparison.after],['绝对差额',comparison.difference],...Object.entries(comparison.attribution).map(([k,v])=>[({day_ahead:'日前分项差额',real_time_difference:'实时偏差分项差额',contract_difference:'合同分项差额',fees:'费用分项差额',green_attribute:'环境属性分项差额'} as Record<string,string>)[k],v])].map(([name,value])=><div key={String(name)}><dt>{name}</dt><dd>{businessNumber(value as number)} {comparison.currency==='CNY'?'人民币':'美元'}</dd></div>)}</dl><p>{comparison.reason}</p>{comparison.excluded.length>0&&<p>排除 {comparison.excluded.length} 个不满足共同口径的区间</p>}</>}
 {data.data?.saved.slice(page*5,page*5+5).map(x=><button type="button" key={x.id} onClick={()=>setChosen(x.id)}>{x.created_at.slice(0,19).replace('T',' ')} UTC · {businessNumber(x.difference)}</button>)}{(data.data?.saved.length||0)>5&&<Pages page={page} pages={Math.ceil(data.data!.saved.length/5)} total={data.data!.saved.length} set={setPage}/>}
 {(error||data.error)&&<p role="alert" className="energy-error">{error||data.error}</p>}</section>;
}
export default function EnergyBusinessDesign({planId,sourceId,state,changed,openRules}:{planId:string;sourceId:string;state:PlanBusinessState|null;changed:()=>void;openRules:()=>void}){
 const [open,setOpen]=useState(false),[tab,setTab]=useState('task');
 const tabs=[['task','业务分项'],['day','运行日档案'],['strategy','策略生成与回放'],['compare','账本差额比较'],['quotation','分段报价'],['stress','压力情景'],['intake','资料接入']];
 return <><button type="button" onClick={()=>setOpen(true)}>业务任务与价值比较</button>{open&&<EnergyDialog wide title="业务任务与价值比较" close={()=>setOpen(false)}><section className="plan-business-editor"><nav className="plan-business-options" aria-label="业务内容">{tabs.map(([key,name])=><button type="button" key={key} aria-pressed={tab===key} onClick={()=>setTab(key)}>{name}</button>)}<button type="button" onClick={()=>{setOpen(false);openRules();}}>规则核验与绑定</button></nav>
 {tab==='day'?<EnergyOperatingDay planId={planId} state={state} changed={changed}/>:tab==='task'?<EnergyBusinessTasks planId={planId} state={state} changed={changed}/>:tab==='strategy'?<EnergyStrategyComparison planId={planId} state={state} changed={changed}/>:tab==='quotation'?<EnergyQuotationCurve planId={planId} state={state} changed={changed}/>:tab==='stress'?<EnergyBusinessStress planId={planId}/>:tab==='intake'?<EnergyInputContracts sourceId={sourceId}/>:<SavedComparison planId={planId}/>}
 </section></EnergyDialog>}</>;
}

