import {useState,type ComponentProps} from 'react';
import EnergyPeriodReport from './EnergyPeriodReport';
import EnergyExecutionRecords from './EnergyExecutionRecords';
import EnergyReportExperiences from './EnergyReportExperiences';
import './styles/energy-review-workbench.css';

export default function EnergyReviewWorkbench(props:ComponentProps<typeof EnergyPeriodReport>){
 const [tab,setTab]=useState('report');
 return <section className="review-workbench" aria-label="业务复盘工作区"><nav className="review-workbench-tabs" aria-label="复盘业务分区">{[['report','复盘报告'],['records','执行记录'],['experience','经验管理']].map(([key,name])=><button type="button" key={key} aria-pressed={tab===key} onClick={()=>setTab(key)}>{name}</button>)}</nav>
  <div hidden={tab!=='report'}><EnergyPeriodReport {...props} dateControl={tab==='report'?props.dateControl:undefined}/></div>
  <div hidden={tab!=='records'}>{tab==='records'&&props.dateControl}<EnergyExecutionRecords key={props.ctx.source_id+props.ctx.day} ctx={props.ctx}/></div>
  <div hidden={tab!=='experience'}>{tab==='experience'&&props.dateControl}<EnergyReportExperiences key={props.ctx.source_id} sourceId={props.ctx.source_id} active={tab==='experience'}/></div>
 </section>;
}
