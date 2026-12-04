import {TriangleAlert,Info} from 'lucide-react';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {warningGroups} from './energyWarnings';

export default function EnergyWarningSummary({points,warnings,selected,choose,open,loading=false,error='',expanded=false}:{points:{start:string;end?:string;pv?:number|null;price?:number|null}[];warnings:AdoptedWarning[];selected:string;choose:(s:string)=>void;open?:()=>void;loading?:boolean;error?:string;expanded?:boolean}){
 const groups=warningGroups(points,warnings),risks=groups.filter(g=>g.state==='attention'),missing=groups.filter(g=>g.state==='missing');
 if(!groups.length&&!loading&&!error)return null;
 return <section className={'energy-warning-summary'+(expanded?' is-expanded':'')} aria-label="本轮风险与缺项">{loading&&<span role="status">正在核验…</span>}{error&&<p role="alert">{error}</p>}<div className="energy-warning-items">{risks.map(g=><div className="energy-warning-group" key={g.key}><TriangleAlert size={15}/><b>{g.name}</b><span title={g.coverage}>{expanded?g.coverage:g.indices.length+'个时段'}</span><button className="energy-text-button" aria-label={'定位'+g.name+'：'+g.coverage} onClick={()=>{const current=points.findIndex(p=>p.start===selected);choose(points[g.indices.includes(current)?current:g.indices[0]].start);}}>定位</button></div>)}{open&&<button className="energy-text-button energy-warning-more" onClick={open}>风险与偏差依据</button>}</div>{missing.length>0&&<p className="energy-common-gaps"><Info size={15}/><b>资料待核验</b><span>{missing.map(g=>g.name+'（'+(expanded?g.coverage:g.indices.length+'个时段')+'）').join('；')}</span></p>}</section>;
}
