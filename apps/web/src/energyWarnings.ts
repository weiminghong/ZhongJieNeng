import type {AdoptedWarning} from './EnergyAdoptedRisk';

export type ChartWarning={index:number;value:number|null;state:'attention'|'missing'|'resolved';text:string;count:number;rule?:string};
type Point={start:string;end?:string;pv?:number|null;price?:number|null;manual?:Record<string,unknown>};
export type WarningGroup={key:string;name:string;state:ChartWarning['state'];indices:number[];text:string;coverage:string;rule?:string};
export function warningGroups(points:Point[],warnings:AdoptedWarning[],quantity?:'pv'|'price'):WarningGroup[]{
 const groups=new Map<string,{warning:AdoptedWarning;indices:number[]}>();
 for(const w of warnings){
  const i=points.findIndex(p=>p.start===w.start);if(i<0)continue;
  if(quantity){
   if((w.rule==='clearing_anchor_missing'||w.rule==='negative_price')&&quantity!=='price')continue;
   if(w.rule==='adopted_value_changed'&&!points[i].manual?.[quantity])continue;
   if(w.rule==='missing_reference'&&points[i][quantity]!==null&&points[i][quantity]!==undefined)continue;
   if(w.quantity&&w.quantity!==quantity)continue;
  }
  const state=w.transition==='resolved'?'resolved':w.state,key=[w.rule||w.name,state,w.quantity||''].join(':');
  const g=groups.get(key)||{warning:w,indices:[]};if(!g.indices.includes(i))g.indices.push(i);groups.set(key,g);
 }
 return [...groups].map(([key,{warning:w,indices}])=>{
  indices.sort((a,b)=>a-b);const chunks:number[][]=[];
  for(const i of indices){const last=chunks[chunks.length-1];if(last&&last[last.length-1]===i-1)last.push(i);else chunks.push([i]);}
  const ranges=chunks.map(c=>{const first=points[c[0]],last=points[c[c.length-1]],end=last.end||warnings.find(w=>w.start===last.start)?.end;return first.start.slice(11,16)+'—'+(end?(end.slice(0,10)>last.start.slice(0,10)?'24:00':end.slice(11,16)):last.start.slice(11,16));});
  return {key,rule:w.rule,name:w.name,state:w.transition==='resolved'?'resolved':w.state,indices,text:w.resolution||w.text,coverage:indices.length===points.length?'全部'+indices.length+'个时段':ranges.join('、')+' · '+indices.length+'个时段'};
 });
}
export function warningMarkers(points:Point[],warnings:AdoptedWarning[],quantity:'pv'|'price',value:(index:number)=>number|null):ChartWarning[]{
 return warningGroups(points,warnings,quantity).filter(g=>g.state==='attention').map(g=>{
  const index=g.indices.reduce((a,b)=>Math.abs(value(a)??0)>=Math.abs(value(b)??0)?a:b);
  return {index,value:value(index),count:g.indices.length,state:g.state,rule:g.rule,text:g.name+'\n'+g.coverage+'\n'+g.text};
 });
}
