import type {ReactNode} from 'react';
import type {WallClock} from './energyTypes';
import {utcLabel,utcRange} from './energyTimePresentation';
import './styles/energy-time-context.css';

type TimeFact={name:string;value:string;hint?:string};
export function EnergyTimeFacts({items,className=''}:{items:TimeFact[];className?:string}){
  return <dl className={'energy-time-facts '+className}>{items.map(item=><div key={item.name}><dt>{item.name}</dt><dd title={item.hint}>{item.value}</dd></div>)}</dl>;
}
export default function EnergyTimeContext({day,minDay,maxDay,changeDay,disabled=false,cutoff,cutoffName='观察截至',scope,children,wallClock}:{day:string;minDay?:string;maxDay?:string;changeDay:(day:string)=>void;disabled?:boolean;cutoff?:string;cutoffName?:string;scope?:string;children?:ReactNode;wallClock?:WallClock|null}){
  return <section className="energy-context energy-time-context" aria-label="统一业务上下文"><div className="energy-time-market"><strong>CAISO NP15</strong><span>UTC · 原生小时 · 美元</span></div><label className="energy-time-day">{wallClock?'资料日（UTC）':'业务日'}<input type="date" aria-label="业务日期" value={day} min={minDay} max={maxDay} disabled={disabled} onChange={event=>changeDay(event.target.value)}/></label>{wallClock?<div className="energy-time-cutoff" title="北京时间钟点驱动资料日的原生小时批次；原始UTC标签和模型特征保持不变"><span>运行时间 · 北京时间</span><output>{new Date(wallClock.beijing_now).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}</output></div>:cutoff&&<div className="energy-time-cutoff"><span>{cutoffName} · UTC</span><output>{utcLabel(cutoff)}</output></div>}{scope&&<span className="energy-time-scope">{scope}</span>}{children}</section>;
}
export function EnergyRecordTimeScope({cutoff,start,end,children}:{cutoff:string;start:string;end:string;children?:ReactNode}){
  return <section className="energy-record-time-scope" aria-label="当前记录时间范围"><EnergyTimeFacts items={[{name:'决策信息截止 · UTC',value:utcLabel(cutoff)},{name:'目标覆盖范围 · UTC',value:utcRange(start,end)}]}/>{children&&<div className="energy-record-time-actions">{children}</div>}</section>;
}
export function EnergyReviewTimeRange({observedUntil,max,disabled=false,change,record,children}:{observedUntil:string;max:string;disabled?:boolean;change:(value:string)=>void;record:ReactNode;children:ReactNode}){
  return <section className="energy-review-time-range" aria-label="复盘观察范围"><div className="energy-review-snapshot-name"><span>当前观察快照</span>{record}</div><label>追加实绩截至 · UTC<input type="datetime-local" aria-label="复盘实绩截止" step={1} value={observedUntil} max={max} disabled={disabled} onChange={event=>change(event.target.value)}/></label><div className="energy-review-time-action">{children}</div></section>;
}
