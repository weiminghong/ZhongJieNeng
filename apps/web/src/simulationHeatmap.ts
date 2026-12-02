import type {SimTask} from './simulationTypes';
export function heatmapCell(task:Pick<SimTask,'hourly'|'points'>|undefined,hour:number,quarter:number){
 const slot=hour*4+(task?.hourly?3:quarter);
 const clock=(h:number,m:number)=>String(h).padStart(2,'0')+':'+String(m).padStart(2,'0');
 const label=task?.hourly?clock(hour,0)+'—'+clock(hour+1,0):clock(hour,quarter*15);
 return {slot,label,point:task?.points.find(p=>p.slot===slot)};
}
