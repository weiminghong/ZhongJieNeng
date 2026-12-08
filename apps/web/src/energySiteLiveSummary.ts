import type {EContext} from './energyTypes';
import {revealedActual} from './energyForecastErrors';

// The map consumes the same disclosed observations as the business workbench.
// These are replay values, never a capacity-scaled claim about the physical site.
export function siteLiveSummary(ctx:EContext|null){
 const wall=ctx?.simulation?.wall_clock;
 if(!ctx||!wall?.is_current_cycle)return {power:null,energy:null,asOf:null,powerStart:null,pending:'本轮准备中'};
 const cutoff=Date.parse(ctx.cutoff),ended=ctx.points.filter(p=>Date.parse(p.end)<=cutoff).sort((a,b)=>Date.parse(a.start)-Date.parse(b.start));
 const values=ended.map(point=>({point,value:revealedActual(ctx,point,'pv_update')}));
 const latest=values.at(-1),dayStart=Date.parse(ctx.day+'T00:00:00Z');
 const complete=Number.isFinite(dayStart)&&values.length===(cutoff-dayStart)/3600000&&values.every((item,index)=>item.value!==null&&Date.parse(item.point.start)===dayStart+index*3600000&&Date.parse(item.point.end)===dayStart+(index+1)*3600000);
 const energy=complete?values.reduce((sum,item)=>sum+item.value!*(Date.parse(item.point.end)-Date.parse(item.point.start))/3600000,0):null;
 return {power:latest?.value??null,energy,asOf:wall.source_batch,powerStart:latest?.point.start??null,pending:ended.length?'资料缺失':'待首个小时结束'};
}
