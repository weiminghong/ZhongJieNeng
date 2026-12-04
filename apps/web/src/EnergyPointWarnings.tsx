import type {AdoptedWarning} from './EnergyAdoptedRisk';
export default function EnergyPointWarnings({warnings,loading=false,error='',open}:{warnings:AdoptedWarning[];loading?:boolean;error?:string;open?:()=>void}){
 if(!warnings.length&&!loading&&!error)return null;
 const active=warnings.filter(w=>w.transition!=='resolved'),resolved=warnings.filter(w=>w.transition==='resolved');
 return <section className="energy-point-warnings" aria-label="同点风险提示" data-state={active.some(w=>w.state==='attention')?'attention':'missing'}><h3>此小时风险</h3>{loading&&<p role="status">正在核对本轮风险…</p>}{error&&<p role="alert">风险核验未完成：{error}</p>}{active.slice(0,2).map(w=><p key={w.key}><b>{w.state==='missing'?'资料缺项 · ':'警告 · '}{w.name}</b>{w.text}</p>)}{resolved.slice(0,1).map(w=><p key={w.key}><b>本版已解除 · {w.name}</b>{w.resolution||w.text}</p>)}{active.length>2&&<p>另有 {active.length-2} 项，详见风险核对。</p>}{open&&<button className="energy-text-button" onClick={open}>核对和记录处理意见 →</button>}</section>;
}
