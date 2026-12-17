import {useState} from 'react';
import BusinessSelect from './BusinessSelect';
import {useResource} from './api';
import type {EContext} from './energyTypes';
import type {Ledger} from './EnergyRail';
import {sameScope,type WorkbenchPlan} from './energyPlanWorkbenchState';
import type {PlanBusinessState} from './EnergyPlanBusinessFields';
import {TradePanel,type Sheet} from './EnergyTradeLedger';
import EnergyContractPortfolio from './EnergyContractPortfolio';
import EnergyExecutionRecords from './EnergyExecutionRecords';
import EnergyExecutionReconciliation from './EnergyExecutionReconciliation';

type Props={
 panel:Ledger; ctx:EContext; id:string; pick:(id:string)=>void;
 back:()=>void; revision:number; changed:()=>void;
};

// Both ledgers follow the selected plan. The original documents remain scoped to the data source and day.
export default function EnergyLedger({panel,ctx,id,pick,back,revision,changed}:Props) {
 const contracts=panel==='contracts';
 const [records,setRecords]=useState(!id);
 const path=id?'/api/v1/energy/plans/'+encodeURIComponent(id):null;
 const planRead=useResource<WorkbenchPlan>(path,revision,ctx.simulation?2000:0);
 const dataRead=useResource<PlanBusinessState>(path?path+'/business':null,revision,ctx.simulation?2000:0);
 const scopeRead=useResource<{plan:string;ledger:Sheet|null}>(id?'/api/v1/energy/trade/plans/'+encodeURIComponent(id)+'/ledger':null,revision,ctx.simulation?5000:0);
 const sheet=scopeRead.data?.plan===id?scopeRead.data.ledger:null;
 const plan=planRead.data,state=dataRead.data;
 const choices=plan&&!ctx.plans.some(p=>p.id===id)?[plan,...ctx.plans]:ctx.plans;
 const fault=planRead.error||dataRead.error;
 const label=contracts?'合同台账':'分时对账';
 return <div className="mq-ledger">
  <header className="mq-ledger-head">
   <nav className="energy-tabs" aria-label={contracts?'合同视图':'执行视图'}>
    <button type="button" aria-current={!records?'page':undefined} onClick={()=>setRecords(false)}>{label}</button>
    <button type="button" aria-current={records?'page':undefined} onClick={()=>setRecords(true)}>{contracts?'合同原件':'执行记录'}</button>
   </nav>
   {!records&&choices.length>0&&<label>关联方案
    <BusinessSelect aria-label="关联方案" value={id} onChange={e=>pick(e.target.value)}>
     {!id&&<option value="" disabled>选择方案</option>}
     {choices.map(p=><option key={p.id} value={p.id}>{p.purpose==='day_ahead'?'日前':'日内'} · 第{p.version}版 · {p.cutoff_at.slice(11,16)} UTC{p.created_at?' · 保存 '+p.created_at.slice(5,16).replace('T',' '):''} · {p.id===id&&sheet?.schedule.length?'分组采用 '+sheet.schedule.length+' 时段':('archived_at' in p?p.archived_at:p.archive)?'已归档':'草案'}</option>)}
    </BusinessSelect>
   </label>}
   <button type="button" onClick={back}>查看量价方案</button>
  </header>
  {id&&scopeRead.error?<p role="alert" className="energy-error">{scopeRead.error}</p>:
   id&&scopeRead.data?.plan!==id?<p role="status">正在核对交易单元…</p>:
   sheet?planRead.error?<p role="alert">{planRead.error}</p>:!plan?<p role="status">正在读取方案…</p>:plan.id===sheet.plan&&sameScope(plan,ctx)?
    <TradePanel key={[sheet.scope,id,sheet.revision,panel,records].join('|')} s={sheet} contracts={contracts} records={records} changed={changed}/>:<p role="alert">请选择本轮同一时段的方案。</p>:
   records?<EnergyExecutionRecords ctx={ctx} contractsOnly={contracts}/>:!id?<p role="status" className="mq-paper">本日尚无可关联的量价方案，可先查看{contracts?'合同原件':'执行记录'}。</p>:
   fault?<p role="alert" className="energy-error">{fault}</p>:
   !plan||!state?<p className="mq-paper" role="status">正在读取{label}…</p>:
   plan.id!==id||!sameScope(plan,ctx)?<p className="energy-error" role="alert">方案与当前资料范围不一致，请重新选择版本。</p>:
   contracts?state.draft?<EnergyContractPortfolio inline planId={id} sourceId={ctx.source_id} state={state} changed={changed}/>:<p role="status" className="mq-paper">本版尚无合同与申报草案。可在合同原件中查看登记记录。</p>:
   state.adopted?<EnergyExecutionReconciliation inline plan={plan} state={state} changed={changed}/>:<p role="status" className="mq-paper">本版尚未采用。请选择已采用的方案进行对账，或查看执行记录。</p>}
 </div>;
}
