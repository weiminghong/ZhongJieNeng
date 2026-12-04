import type {AdoptedWarning} from './EnergyAdoptedRisk';

export type ChartWarning={index:number;value:number|null;state:'attention'|'missing'|'resolved';text:string;count:number};
type Point={start:string;pv?:number|null;price?:number|null;manual?:Record<string,unknown>};
export function warningMarkers(points:Point[],warnings:AdoptedWarning[],quantity:'pv'|'price',value:(index:number)=>number|null):ChartWarning[]{
 const groups=new Map<number,AdoptedWarning[]>();
 for(const warning of warnings){
  const index=points.findIndex(p=>p.start===warning.start);if(index<0)continue;
  const rule=warning.rule||'';
  if((rule==='clearing_anchor_missing'||rule==='negative_price')&&quantity!=='price')continue;
  if(rule==='adopted_value_changed'&&!points[index].manual?.[quantity])continue;
  if(rule==='missing_reference'&&points[index][quantity]!==null&&points[index][quantity]!==undefined)continue;
  if(warning.quantity&&warning.quantity!==quantity)continue;
  groups.set(index,[...(groups.get(index)||[]),warning]);
 }
 return [...groups].sort((a,b)=>a[0]-b[0]).map(([index,items])=>({index,value:value(index),count:items.length,
  state:items.some(w=>w.transition!=='resolved'&&w.state==='attention')?'attention':items.some(w=>w.transition!=='resolved')?'missing':'resolved',
  text:items.map(w=>(w.transition==='resolved'?'已解除：':w.state==='missing'?'资料缺项：':'警告：')+w.name+'。'+(w.resolution||w.text)).join('\n')}));
}
