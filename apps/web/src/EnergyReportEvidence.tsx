import {useId,useRef} from 'react';
import type {ReactNode} from 'react';
import {FileSearch} from 'lucide-react';
import EnergyDialog from './EnergyDialog';
import './styles/energy-report-evidence.css';

type Panel={key:string;name:string;content:ReactNode;empty?:{title:string;detail:string}};
export function EvidencePanelEmpty({title,detail}:{title:string;detail:string}){
 return <div className="report-evidence-empty" role="status"><FileSearch size={32} aria-hidden="true"/><h3>{title}</h3><p>{detail}</p></div>;
}
export default function EnergyReportEvidence({scope,reportId,view,choose,panels,close}:{scope:string;reportId:string;view:string;choose:(key:string)=>void;panels:Panel[];close:()=>void}){
 const id=useId(),tabs=useRef<(HTMLButtonElement|null)[]>([]);
 function turn(index:number){choose(panels[index].key);tabs.current[index]?.focus();}
 return <EnergyDialog title="复盘依据" description={scope} close={close} wide className="report-evidence-dialog">
  <nav className="report-evidence-tabs" role="tablist" aria-label="复盘依据内容">{panels.map((panel,index)=><button type="button" role="tab" key={panel.key} id={id+'-tab-'+panel.key} aria-controls={id+'-panel-'+panel.key} aria-selected={view===panel.key} tabIndex={view===panel.key?0:-1} ref={node=>{tabs.current[index]=node;}} onClick={()=>choose(panel.key)} onKeyDown={event=>{const next=event.key==='ArrowRight'?(index+1)%panels.length:event.key==='ArrowLeft'?(index+panels.length-1)%panels.length:event.key==='Home'?0:event.key==='End'?panels.length-1:null;if(next!==null){event.preventDefault();turn(next);}}}>{panel.name}</button>)}</nav>
  <div className="energy-period-report epr-evidence-dialog report-evidence-body" data-report-id={reportId}>{panels.map(panel=><section className="report-evidence-panel" role="tabpanel" key={panel.key} id={id+'-panel-'+panel.key} aria-labelledby={id+'-tab-'+panel.key} hidden={view!==panel.key} data-empty={!!panel.empty}>{panel.empty?<EvidencePanelEmpty {...panel.empty}/>:panel.content}</section>)}</div>
 </EnergyDialog>;
}
