import ChartZoom from './ChartZoom';
import {useEffect,useRef,useState} from 'react';
import {request,operationKey} from './api';
import EnergyDialog from './EnergyDialog';
import {Pages} from './EnergyDetail';
import {businessNumber,type PlanBusinessState} from './EnergyPlanBusinessFields';
import EnergyContractTermsEditor from './EnergyContractTermsEditor';
export type Portfolio={allocation_state:{state:string}|null;contracts:{record_id:string;root_id:string;name:string;version:number;total_quantity:number|null;reserved:number;adopted:number;fulfilled:number;remaining:number|null;lifecycle:{revision:number;state:string};allocations:{plan_id:string;plan_version:number;start:string;end:string;quantity:number;state:string}[]}[]};
export default function EnergyContractPortfolio({planId,sourceId,state,changed,inline=false}:{inline?:boolean;planId:string;sourceId:string;state:PlanBusinessState;changed:()=>void}){
 const [open,setOpen]=useState(false),[page,setPage]=useState(0),[detail,setDetail]=useState(''),[allocationPage,setAllocationPage]=useState(0),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const live=useRef(true),working=useRef(false),attempt=useRef<{signature:string;key:string}|null>(null);useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 const [highlight,setHighlight]=useState('');
 const portfolio=state.contract_portfolio,selected=portfolio?.contracts.find(x=>x.root_id===detail);
 async function send(action:string){if(working.current)return;let path='/api/v1/energy/plans/'+planId+'/business/allocations',payload:Record<string,unknown>={action,business_draft_id:state.draft?.id,reason,confirmed:true};if(action==='terminate'||action==='activate'){if(!selected)return;path='/api/v1/energy/business-records/'+selected.record_id+'/lifecycle?source_id='+sourceId;payload={expected_revision:selected.lifecycle.revision,state:action==='terminate'?'terminated':'active',reason,confirmed:true};}const signature=JSON.stringify([path,payload]);if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};working.current=true;setBusy(true);setError('');try{await request(path,{key:attempt.current.key,payload});if(live.current){changed();setReason('');attempt.current=null;}}catch(e){if(live.current)setError((e as Error).message);}finally{working.current=false;if(live.current)setBusy(false);}}

 const entries=portfolio?.contracts.slice(page*5,page*5+5)??[];
 const current=entries.find(r=>r.root_id===highlight)??entries[0];
 const content=<section className="plan-business-editor mq-portfolio">{selected?<><button type="button" onClick={()=>setDetail('')}>返回合同台账</button><h3>{selected.name} · 第{selected.version}版</h3><table className="plan-business-table"><thead><tr><th>方案版本</th><th>时段 · UTC</th><th>占用量 · MWh</th><th>状态</th></tr></thead><tbody>{selected.allocations.slice(allocationPage*5,allocationPage*5+5).map((r,i)=><tr key={i}><th>第{r.plan_version}版</th><td data-label="时段">{r.start.slice(0,16).replace('T',' ')}—{r.end.slice(11,16)}</td><td data-label="占用量">{businessNumber(r.quantity)}</td><td data-label="状态">{{reserved:'草案预占',adopted:'采用待履约',fulfilled:'研究核对已销项'}[r.state]}</td></tr>)}</tbody></table><Pages page={allocationPage} pages={Math.max(1,Math.ceil(selected.allocations.length/5))} total={selected.allocations.length} set={setAllocationPage}/><EnergyContractTermsEditor key={selected.record_id} id={selected.record_id} sourceId={sourceId} canWrite={state.can_write} changed={changed}/>{state.can_write&&<button type="button" disabled={busy||reason.trim().length<3} onClick={()=>void send(selected.lifecycle.state==='terminated'?'activate':'terminate')}>{selected.lifecycle.state==='terminated'?'恢复合同可分配状态':'确认终止合同后续分配'}</button>}</>:<><h3>合同台账</h3><table className="plan-business-table contract-portfolio-table"><thead><tr><th>合同</th><th>总量 · MWh</th><th>草案预占</th><th>采用待履约</th><th>已履约核对</th><th>可用余额</th><th>操作</th></tr></thead><tbody>{entries.map(r=><tr key={r.root_id} aria-selected={current?.root_id===r.root_id}><th><button type="button" className="energy-text-button" onClick={()=>setHighlight(r.root_id)} aria-pressed={current?.root_id===r.root_id}>{r.name}</button><small>第{r.version}版 · {r.lifecycle.state==='terminated'?'已终止':'有效'}</small></th>{(['total_quantity','reserved','adopted','fulfilled','remaining'] as const).map(k=><td data-label={{total_quantity:'总量',reserved:'草案预占',adopted:'采用待履约',fulfilled:'已履约核对',remaining:'可用余额'}[k]} key={k}>{businessNumber(r[k])}</td>)}<td><button type="button" onClick={()=>{setDetail(r.root_id);setAllocationPage(0);}}>查看占用与条款</button></td></tr>)}</tbody></table>{!portfolio?.contracts.length&&<p>尚无已关联合同</p>}{(portfolio?.contracts.length??0)>5&&<Pages page={page} pages={Math.ceil((portfolio?.contracts.length||0)/5)} total={portfolio?.contracts.length||0} set={setPage}/> }{current&&<ContractBalance row={current}/>}{state.can_write&&state.editable&&<button type="button" disabled={busy||reason.trim().length<3} onClick={()=>void send(portfolio?.allocation_state?.state==='released'?'reserve':'release')}>{portfolio?.allocation_state?.state==='released'?'重新预占本草案合同量':'释放本草案合同预占'}</button>}</>}{state.can_write&&(selected||state.editable)&&<label>操作依据或理由<textarea aria-label="合同台账操作理由" rows={2} maxLength={1200} value={reason} disabled={busy} onChange={e=>setReason(e.target.value)}/></label>}{error&&<p role="alert" className="energy-error">{error}</p>}</section>;
 if(inline)return <section className="mq-paper">{content}</section>;
 return <><button type="button" disabled={!state.draft} onClick={()=>setOpen(true)}>合同余额与计价</button>{open&&<EnergyDialog wide title="合同余额、占用与计价" close={()=>{if(!busy)setOpen(false);}}>{content}</EnergyDialog>}</>;
}

function ContractBalance({row}:{row:Portfolio['contracts'][number]}){
 const values=[['已履约核对',row.fulfilled],['采用待履约',row.adopted],['草案预占',row.reserved],['可用余额',row.remaining]] as const;
 const total=row.total_quantity;
 const complete=total!==null&&total>0&&values.every(([,n])=>n!==null&&n>=0)
  && Math.abs(values.reduce((sum,[,n])=>sum+(n??0),0)-total)<1e-6;
 return <section className="mq-contract-balance" aria-label="所选合同余额">
  <div className="balance-caption"><h3>{row.name} <small>第{row.version}版</small></h3>
   {complete&&<ChartZoom compact label="合同余额构成" render={()=><ContractBalance row={row}/>}/>}
  </div>
  {complete&&<div className="mq-balance-bar" aria-hidden="true">{values.map(([name,value])=><span key={name} style={{flexGrow:value!}}/>)}</div>}
  <dl>{values.map(([key,n])=><div key={key}><dt>{key}</dt><dd>{businessNumber(n)}{n!==null?' MWh':''}</dd></div>)}</dl>
 </section>;
}
