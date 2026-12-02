import type {Selection} from './workspaceState';
const hourly=(task:string)=>['da_price_reference','prebid_spread_reference','intraday_spread_reference'].includes(task);
export function simulationTaskPage(page:string,task:string){
 return ['forecast','intraday'].includes(page)?task.includes('intraday')?'intraday':'forecast':page;
}
export function selectSimulationTask(selection:Selection,task:string):Selection{
 const slot=selection.slot===null?null:hourly(task)?Math.floor(selection.slot/4)*4+3:hourly(selection.task)?Math.floor(selection.slot/4)*4:selection.slot;
 return {...selection,task,slot,model:'',record:''};
}
