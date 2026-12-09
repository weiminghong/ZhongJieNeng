import {useEffect,useId,useRef,useState} from 'react';
import {Info,X} from 'lucide-react';
import type {ChartWarning} from './energyWarnings';
import {claimChartHint,releaseChartHint} from './chartTooltipPolicy';

export type NoticePosition={key:string;x:number;y:number};
export const noticeKey=(warning:ChartWarning)=>JSON.stringify([warning.index,warning.rule,warning.state,warning.text.split('\n')[0],warning.count,warning.value]);
export function chartNotice(warning:ChartWarning){
 const title=warning.text.split(/\r?\n/)[0].trim()||'条件待核对';
 const summaries:Record<string,string>={
  lower_power_higher_price:'较日前基准：出力↓、价格↑',
  higher_power_lower_price:'较日前基准：出力↑、价格↓',
  price_reference_gap:'日前基准不同，加回参考不同',
  negative_spread_with_generation:'出力为正，实时减日前价为负',
 };
 return {title,summary:warning.rule?summaries[warning.rule]||'':''};
}

export default function EnergyChartNotices({warnings,positions,width,height,labels,choose}:{warnings:ChartWarning[];positions:NoticePosition[];width:number;height:number;labels:string[];choose:(index:number)=>void}){
 const [opened,setOpened]=useState<string|null>(null),root=useRef<HTMLDivElement>(null),trigger=useRef<HTMLButtonElement|null>(null),id=useId();
 const owner=useRef<object>({});
 const timer=useRef<ReturnType<typeof setTimeout>|null>(null),hovered=useRef(false),dismissed=useRef<string|null>(null),pointer=useRef('');
 function cancelClose(){if(timer.current!==null){clearTimeout(timer.current);timer.current=null;}}
 function leave(){hovered.current=false;cancelClose();timer.current=setTimeout(()=>{if(!hovered.current&&!root.current?.querySelector(':focus-visible'))setOpened(null);},140);}
 function enter(key:string,button:HTMLButtonElement){cancelClose();trigger.current=button;if(dismissed.current!==key)setOpened(key);}
 useEffect(()=>()=>cancelClose(),[]);
 const selected=warnings.find(w=>noticeKey(w)===opened),position=positions.find(p=>p.key===opened),active=selected&&position?chartNotice(selected):null;
 useEffect(()=>{if(width<=0||height<=0)setOpened(null);},[width,height]);
 useEffect(()=>{if(opened&&!active)setOpened(null);},[opened,!!active]);
 function close(restore=false){cancelClose();dismissed.current=opened;setOpened(null);if(restore&&root.current?.contains(document.activeElement))trigger.current?.focus({preventScroll:true});}
 useEffect(()=>{
  if(!active)return;
  if(root.current)claimChartHint({owner:owner.current,root:root.current,close:reason=>close(reason==='escape')});
  const outside=(event:Event)=>{if(event.target instanceof Node&&!root.current?.contains(event.target)){cancelClose();setOpened(null);}};
  const key=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close(true);}};
  document.addEventListener('pointerdown',outside);document.addEventListener('focusin',outside);document.addEventListener('keydown',key,true);
  return()=>{releaseChartHint(owner.current);document.removeEventListener('pointerdown',outside);document.removeEventListener('focusin',outside);document.removeEventListener('keydown',key,true);};
 },[opened,!!active]);
 const cardWidth=Math.min(232,Math.max(0,width-16)),left=position?Math.max(8,Math.min(position.x-cardWidth/2,width-cardWidth-8)):8,top=position?Math.max(8,Math.min(position.y>104?position.y-96:position.y+16,height-96)):8;
 return <div ref={root} className="energy-chart-notices" onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget)){dismissed.current=null;leave();}}}>
  {warnings.map(w=>{const key=noticeKey(w),p=positions.find(position=>position.key===key);if(!p)return null;const detail=chartNotice(w);return <button type="button" key={key} className="energy-chart-condition-icon" data-state={w.state} style={{left:p.x,top:p.y}} aria-label={labels[w.index]+' UTC · '+detail.title} aria-haspopup="dialog" aria-expanded={opened===key} aria-controls={opened===key?id:undefined} onPointerDown={event=>{pointer.current=event.pointerType;}} onPointerEnter={event=>{if(event.pointerType!=='touch'){hovered.current=true;dismissed.current=null;enter(key,event.currentTarget);}}} onPointerLeave={event=>{if(event.pointerType!=='touch'){dismissed.current=null;leave();}}} onKeyDown={event=>{if(event.key==='Enter'||event.key===' ')pointer.current='keyboard';}} onFocus={event=>{if(event.currentTarget.matches(':focus-visible'))enter(key,event.currentTarget);}} onClick={event=>{if(pointer.current==='touch'){cancelClose();trigger.current=event.currentTarget;setOpened(current=>current===key?null:key);}choose(w.index);}}><Info size={14} aria-hidden="true"/></button>;})}
  {active&&selected&&<div role="dialog" aria-modal="false" aria-labelledby={id+'-title'} id={id} className="energy-chart-condition-card" style={{left,top,width:cardWidth}} onPointerEnter={()=>{hovered.current=true;cancelClose();}} onPointerLeave={event=>{if(event.pointerType!=='touch')leave();}}><header><strong id={id+'-title'}>{active.title}</strong><button type="button" aria-label="关闭条件说明" onClick={()=>close(true)}><X size={14}/></button></header><div className="energy-chart-condition-meta"><time>{labels[selected.index]} UTC</time>{selected.count>1&&<span>{selected.count}个时段</span>}</div>{active.summary&&<div className="energy-chart-condition-summary">{active.summary}</div>}</div>}
 </div>;
}
