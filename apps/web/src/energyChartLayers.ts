import {color} from './Chart';
import {bandSegments,finite,type SeriesPair} from './energyChartDisplay';

type RenderAPI={coord:(point:number[])=>number[]};
type Item={dataIndex:number};
const layer={type:'custom',z:1,silent:true,animation:false,tooltip:{show:false,trigger:'none'},encode:{tooltip:[]}} as const;

// These layers are visual only. The original series remain the source for selection, warnings and tooltips.
export function differenceBand(pair:SeriesPair){
 const parts=bandSegments(pair);
 const fill=color('chart-update');
 return {...layer,data:parts.map(s=>[s[0],s[1]]),
  renderItem:({dataIndex}:Item,api:RenderAPI)=>{
   const [i,l,r,br,bl]=parts[dataIndex];
   const points=[api.coord([i,l]),api.coord([i+1,r]),api.coord([i+1,br]),api.coord([i,bl])];
   return {type:'polygon',shape:{points},style:{fill,opacity:.16}};
  }};
}
export function movementBars(pair:SeriesPair){
 const items=pair.before.flatMap((v,i)=>{
  const after=pair.after[i];
  return finite(v)&&finite(after)&&v!==after?[[i,v,after]]:[];
 });
 const rise=color('chart-rise'),fall=color('chart-fall');
 return {...layer,data:items,
  renderItem:({dataIndex}:Item,api:RenderAPI)=>{
   const [i,start,end]=items[dataIndex];
   const [x,y]=api.coord([i,start]),bottom=api.coord([i,end])[1];
   const step=Math.abs(api.coord([i?i-1:i+1,start])[0]-x);
   const width=Number.isFinite(step)&&step?Math.min(32,step*.5):12;
   return {type:'rect',shape:{x:x-width/2,y:Math.min(y,bottom),width,height:Math.abs(y-bottom),r:1.5},
    style:{fill:end>start?rise:fall,opacity:.72}};
  }};
}
export function lineWash(role:string,opacity=.12){
 const paint=color(role);
 return {color:{type:'linear' as const,x:0,y:0,x2:0,y2:1,colorStops:[
  {offset:0,color:paint},{offset:1,color:paint+'00'}
 ]},opacity};
}
