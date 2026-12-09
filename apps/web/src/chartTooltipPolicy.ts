import type {EChartsOption} from 'echarts';

type ChartApi=ReturnType<typeof import('echarts/core').init>;
type HintReason='outside'|'escape'|'switch'|'scope'|'dispose';
type Hint={owner:object;root:HTMLElement;close:(reason:HintReason)=>void};
let currentHint:Hint|null=null;

function detach(){document.removeEventListener('pointerdown',outside,true);document.removeEventListener('focusin',outside,true);document.removeEventListener('keydown',key,true);}
function dismiss(reason:HintReason){const previous=currentHint;currentHint=null;detach();previous?.close(reason);}
function outside(event:Event){if(currentHint&&event.target instanceof Node&&!currentHint.root.contains(event.target))dismiss('outside');}
function key(event:KeyboardEvent){
 if(!currentHint)return;
 if(event.key==='Escape'){event.preventDefault();event.stopPropagation();dismiss('escape');}
 else if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End','PageUp','PageDown'].includes(event.key))dismiss('outside');
}
export function claimChartHint(hint:Hint){
 if(currentHint?.owner!==hint.owner){dismiss('switch');document.addEventListener('pointerdown',outside,true);document.addEventListener('focusin',outside,true);document.addEventListener('keydown',key,true);}
 currentHint=hint;
}
export function releaseChartHint(owner:object){if(currentHint?.owner===owner){currentHint=null;detach();}}
const owns=(owner:object)=>currentHint?.owner===owner;

/** Every renderer uses the same interaction policy; caller formatters and values stay intact. */
export function independentTooltipOption(option:EChartsOption):EChartsOption{
 const normalize=(raw:unknown)=>{const tip=(raw&&typeof raw==='object'?raw:{}) as Record<string,unknown>;return {...tip,triggerOn:'none',className:[tip.className,'energy-point-tooltip'].filter(Boolean).join(' '),confine:true,showDelay:0,hideDelay:0,transitionDuration:0};};
 return {...option,tooltip:(Array.isArray(option.tooltip)?option.tooltip.map(normalize):normalize(option.tooltip)) as EChartsOption['tooltip'],axisPointer:{...(option.axisPointer as object||{}),triggerOn:'none'}};
}

type Series=Record<string,unknown>&{type?:string;name?:string;data?:unknown[];silent?:boolean;tooltip?:{show?:boolean};markLine?:{data?:{xAxis?:string|number}[]}};
type TipAction={seriesIndex:number;dataIndex:number;dataType?:string};
const list=(value:unknown)=>value==null?[]:Array.isArray(value)?value:[value];
const datum=(value:unknown):unknown=>value&&typeof value==='object'&&!Array.isArray(value)&&'value' in value?(value as {value:unknown}).value:value;
const valid=(raw:unknown)=>{const value=datum(raw);return value!==null&&value!==undefined&&(typeof value!=='number'||Number.isFinite(value))&&(!Array.isArray(value)||value.length>0&&value.every(v=>v!==null&&v!==undefined&&(typeof v!=='number'||Number.isFinite(v))));};
function fingerprint(option:EChartsOption){
 const axes=list(option.xAxis).map((axis:{type?:string;data?:unknown[]})=>({type:axis.type,data:axis.data}));
 return JSON.stringify([axes,list(option.yAxis).map((axis:{name?:string})=>axis.name),list(option.series).map((series:Series)=>({name:series.name,type:series.type,data:series.data?.map(value=>{const v=datum(value);return v&&typeof v==='object'&&!Array.isArray(v)?{id:(v as {id?:unknown}).id,name:(v as {name?:unknown}).name}:v;})}))]);
}
function navigationScope(host:HTMLElement){
 const url=new URL(host.ownerDocument.defaultView?.location.href||'http://localhost/');
 return JSON.stringify([url.pathname,...['page','source','day','plan','bundle','review','task','analysis'].map(name=>url.searchParams.get(name))]);
}

export function bindChartClickTooltip(chart:ChartApi,host:HTMLElement|null){
 let option:EChartsOption={},signature='',scope='',last:TipAction|null=null,frame:number|null=null,disposed=false;
 const owner={},handled=new WeakSet<object>();
 const series=()=>list(option.series) as Series[];
 const tip=()=>list(option.tooltip)[0] as {show?:boolean;trigger?:string}|undefined;
 function close(){
  if(frame!==null){cancelAnimationFrame(frame);frame=null;}last=null;
  if(host)host.dataset.chartTooltipOpen='false';releaseChartHint(owner);
  if(!disposed){chart.dispatchAction({type:'hideTip'});chart.dispatchAction({type:'updateAxisPointer',currTrigger:'leave'});}
 }
 function restore(){
  if(!host||!owns(owner)||!last||disposed)return;
  if(frame!==null)cancelAnimationFrame(frame);
  frame=requestAnimationFrame(()=>{frame=null;if(!disposed&&owns(owner)&&last)chart.dispatchAction({type:'showTip',...last});});
 }
 function activate(action:TipAction){
  const s=series()[action.seriesIndex];
  if(!host||tip()?.show===false||!s||s.silent||s.tooltip?.show===false||!valid(s.data?.[action.dataIndex]))return;
  last=action;claimChartHint({owner,root:host,close});host.dataset.chartTooltipOpen='true';restore();
 }
 function indexAction(index:number):TipAction|null{
  const seriesIndex=series().findIndex(s=>!s.silent&&s.tooltip?.show!==false&&valid(s.data?.[index]));
  return seriesIndex<0?null:{seriesIndex,dataIndex:index};
 }
 function defaultAction(){
  const axis=list(option.xAxis)[0] as {data?:unknown[]}|undefined;
  const mark=series().flatMap(s=>s.markLine?.data||[]).find(item=>item.xAxis!==undefined);
  if(mark&&axis?.data){const index=typeof mark.xAxis==='number'?mark.xAxis:axis.data.indexOf(mark.xAxis);const action=indexAction(index);if(action)return action;}
  for(let i=0;i<Math.max(0,...series().map(s=>s.data?.length||0));i++){const action=indexAction(i);if(action)return action;}
  return null;
 }
 const onSeriesClick=(event:{seriesIndex?:number;dataIndex?:number;dataType?:string;event?:{event?:object}})=>{
  if(typeof event.seriesIndex!=='number'||typeof event.dataIndex!=='number')return;
  if(event.event?.event)handled.add(event.event.event);
  activate({seriesIndex:event.seriesIndex,dataIndex:event.dataIndex,...(event.dataType?{dataType:event.dataType}:{})});
 };
 const onGridClick=(event:{offsetX:number;offsetY:number;event:object})=>{
  queueMicrotask(()=>{
   if(disposed)return;
   if(handled.has(event.event)){handled.delete(event.event);return;}
   const point=[event.offsetX,event.offsetY];
   if(tip()?.trigger==='axis'&&chart.containPixel('grid',point)){
    const coordinates=chart.convertFromPixel({gridIndex:0},point),x=Array.isArray(coordinates)?coordinates[0]:coordinates;
    const axis=list(option.xAxis)[0] as {type?:string;data?:unknown[]}|undefined;
    let index=Math.round(Number(x));
    if(axis?.type==='time'||axis?.type==='value'){
     const data=series().find(s=>s.data?.length)?.data||[];let distance=Infinity;index=-1;
     data.forEach((raw,i)=>{const value=datum(raw),first=Array.isArray(value)?value[0]:i,n=axis.type==='time'&&typeof first==='string'?Date.parse(first):Number(first),delta=Math.abs(n-Number(x));if(delta<distance){distance=delta;index=i;}});
    }
    const action=Number.isFinite(index)&&index>=0?indexAction(index):null;
    if(action){activate(action);return;}
   }
   close();
  });
 };
 const onKey=(event:KeyboardEvent)=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();const action=last||defaultAction();if(action)activate(action);}};
 if(host){
  host.dataset.chartTooltipPolicy='click-exclusive';host.dataset.chartTooltipOpen='false';
  chart.on('click',onSeriesClick);chart.getZr().on('click',onGridClick);host.addEventListener('keydown',onKey);
  chart.on('datazoom',close);chart.on('graphroam',close);chart.on('restore',close);
 }
 return {
  setOption(next:EChartsOption,settings?:{notMerge?:boolean;replaceMerge?:string[]}){
   if(host){const nextSignature=fingerprint(next),nextScope=navigationScope(host);if(signature&&(signature!==nextSignature||scope!==nextScope))close();signature=nextSignature;scope=nextScope;}
   option=next;chart.setOption(independentTooltipOption(next),settings);restore();
  },
  afterLayout:restore,
  dispose(){
   if(host){close();chart.off('click',onSeriesClick);chart.getZr().off('click',onGridClick);host.removeEventListener('keydown',onKey);chart.off('datazoom',close);chart.off('graphroam',close);chart.off('restore',close);}
   disposed=true;
  },
 };
}
