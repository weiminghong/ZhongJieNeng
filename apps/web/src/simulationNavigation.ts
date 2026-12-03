import type {Selection} from './workspaceState';
const hourly=(task:string)=>['da_price_reference','prebid_spread_reference','intraday_spread_reference'].includes(task);
export function simulationTaskPage(page:string,task:string){
 return ['forecast','intraday'].includes(page)?task.includes('intraday')?'intraday':'forecast':page;
}
export function selectSimulationTask(selection:Selection,task:string):Selection{
 const slot=selection.slot===null?null:hourly(task)?Math.floor(selection.slot/4)*4+3:hourly(selection.task)?Math.floor(selection.slot/4)*4:selection.slot;
 return {...selection,task,slot,model:'',record:''};
}
const taskFamily=(task:string)=>task.includes('intraday')?'intraday':'forecast';
const tasks=['pv_day_ahead_reference','pv_intraday_reference','rt_price_day_ahead_reference','da_price_reference','prebid_spread_reference','intraday_spread_reference'];
export function simulationStageSelection(selection:Selection,page:string,remembered?:{task?:string;slot?:number|null}):Selection{
 if(!['forecast','intraday'].includes(page))return {...selection,tab:page};
 const counterpart:Record<string,string>={pv_day_ahead_reference:'pv_intraday_reference',pv_intraday_reference:'pv_day_ahead_reference',prebid_spread_reference:'intraday_spread_reference',intraday_spread_reference:'prebid_spread_reference'};
 const rememberedTask=remembered?.task&&tasks.includes(remembered.task)&&taskFamily(remembered.task)===page?remembered.task:'';
 const current=tasks.includes(selection.task)&&taskFamily(selection.task)===page?selection.task:'';
 const task=current||rememberedTask||counterpart[selection.task]||(page==='intraday'?'pv_intraday_reference':'pv_day_ahead_reference');
 const slot=selection.slot??(Number.isInteger(remembered?.slot)&&remembered!.slot!>=0&&remembered!.slot!<96?remembered!.slot!:null);
 return {...selectSimulationTask({...selection,slot},task),tab:page};
}
