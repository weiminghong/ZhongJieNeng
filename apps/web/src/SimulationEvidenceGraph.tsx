import {useState} from 'react';
import SimulationEvidence from './SimulationEvidence';
import type {BusinessEvidence} from './simulationTypes';
export default function SimulationEvidenceGraph({items,planId}:{items:BusinessEvidence[];planId:string}){
 const kinds=[['prediction','保存预测'],['statistic','计算事实'],['clause','原文条款'],['rule_check','规则检查'],['experience','历史经验']];
 const available=kinds.filter(([id])=>items.some(e=>e.kind===id));
 const [kind,setKind]=useState('');const selected=available.some(([id])=>id===kind)?kind:'';
 const list=items.filter(e=>e.kind===selected);
 return <div className="simulation-evidence-map" aria-label="本条建议证据关系"><div className="simulation-evidence-origin">当前建议</div><div className="simulation-evidence-branches">{available.map(([id,name])=><button key={id} aria-pressed={selected===id} onClick={()=>setKind(v=>v===id?'':id)}><strong>{name}</strong><span>{items.filter(e=>e.kind===id).length}项已关联</span><small>{id==='prediction'?'保存执行与区间':id==='statistic'?'固定窗口与原值':id==='clause'?'定位原件':id==='rule_check'?'适用情况与缺项':'记录时点与条件'}</small></button>)}</div>{!available.length&&<p>本条建议未保存可核验的关联。</p>}{list.length>0&&<SimulationEvidence key={selected} initialKind={selected==='prediction'||selected==='statistic'?'numbers':selected==='rule_check'?'rule':selected==='experience'?'experience':'clause'} compact planId={planId} items={list}/>}</div>;
}
