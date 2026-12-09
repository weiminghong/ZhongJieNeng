import type {ComponentProps} from 'react';
import EnergyPeriodReport from './EnergyPeriodReport';
import EnergyExecutionRecords from './EnergyExecutionRecords';
import EnergyReportExperiences from './EnergyReportExperiences';
import EnergyProposalBoard from './EnergyProposalBoard';
import type {ReviewSection} from './energyNavigation';
import './styles/energy-review-workbench.css';
import './styles/energy-review-compact.css';

type ReportProps=ComponentProps<typeof EnergyPeriodReport>;
export default function EnergyReviewWorkbench({section:tab,chooseSection:setTab,ctx,sourceId='',...props}:Omit<ReportProps,'ctx'>&{ctx?:ReportProps['ctx'];sourceId?:string;section:ReviewSection;chooseSection:(section:ReviewSection)=>void}){
 const source=ctx?.source_id||sourceId;
 const navigation=<nav className="review-workbench-tabs" aria-label="复盘业务分区">{([['report','复盘报告'],['records','执行记录'],['improvement','改进处理'],['experience','经验管理']] as const).map(([key,name])=><button type="button" key={key} aria-pressed={tab===key} onClick={()=>setTab(key)}>{name}</button>)}</nav>;
 return <section className="review-workbench review-workbench-compact" aria-label="业务复盘工作区">{tab!=='report'&&navigation}
  <div hidden={tab!=='report'}>{ctx&&<EnergyPeriodReport {...props} ctx={ctx} navigation={tab==='report'?navigation:undefined} dateControl={tab==='report'?props.dateControl:undefined}/>}</div>
  <div hidden={tab!=='records'}>{tab==='records'&&props.dateControl}{ctx&&<EnergyExecutionRecords key={source+ctx.day} ctx={ctx}/>}</div>
  {tab==='improvement'&&<EnergyProposalBoard key={source} sourceId={source} mode="corrections" unified go={()=>setTab('report')}/>}
  <div hidden={tab!=='experience'}>{tab==='experience'&&props.dateControl}<EnergyReportExperiences key={source} sourceId={source} active={tab==='experience'}/></div>
 </section>;
}
