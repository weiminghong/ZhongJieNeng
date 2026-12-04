import {businessText} from './presentation';
import type {EContext,Module} from './energyTypes';
import EnergySimulationClock from './EnergySimulationClock';

const tasks:[Module,string][]=[['pv_day','日前出力'],['pv_update','日内出力修正'],['price_day','日前电价'],['price_update','日前—实时价差']];
const stateName:Record<string,string>={succeeded:'预测已生成',queued:'等待计算',pending:'等待计算',running:'计算中',blocked:'资料缺项',failed:'计算失败',not_requested:'本时点未更新'};
export default function EnergySimulationModels({ctx,module,canControl,changed}:{ctx:EContext;module:Module;canControl:boolean;changed:()=>void}){
 const sim=ctx.simulation;
 if(!sim)return null;
 return <section className="energy-section energy-simulation-models" aria-label="预测运行"><header className="energy-section-header"><div><h2>预测运行</h2><p className="energy-muted">模拟{ctx.day}：先计算日前基线，再随时间推进修正未来时段。这里只管理预测计算，量价方案另行审核。</p></div></header><EnergySimulationClock ctx={ctx} canControl={canControl} changed={changed}/><table><thead><tr><th>预测功能</th><th>计算状态</th><th>已有时段</th><th>缺项或执行说明</th></tr></thead><tbody>{tasks.map(([key,name])=>{const outcome=sim.model_results?.[key],coverage=ctx.coverage.find(item=>item.key===key);return <tr key={key} aria-selected={module===key}><td>{name}</td><td>{stateName[outcome?.state||'']||'尚未开始'}</td><td>{coverage?.count??0}/{coverage?.expected??24}</td><td>{outcome?.reasons?.length?outcome.reasons.map(businessText).join('；'):coverage?.reason?businessText(coverage.reason):'等待对应预测记录'}</td></tr>;})}</tbody></table></section>;
}
