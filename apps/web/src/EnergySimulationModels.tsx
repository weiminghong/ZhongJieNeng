import {businessText} from './presentation';
import type {EContext,Module} from './energyTypes';

const tasks:[Module,string][]=[['pv_day','日前出力'],['pv_update','日内出力修正'],['price_day','日前电价'],['price_update','日前—实时价差']];
const stateName:Record<string,string>={succeeded:'本轮数值已返回',queued:'已排队',pending:'待处理',running:'正在执行',blocked:'条件缺项',failed:'执行失败',not_requested:'本时点未触发'};
export default function EnergySimulationModels({ctx,module}:{ctx:EContext;module:Module}){
 const sim=ctx.simulation;
 if(!sim)return null;
 return <section className="energy-section energy-simulation-models" aria-label="本轮模型回执"><header className="energy-section-header"><h3>本轮四项任务状态</h3><span className="energy-muted">第{sim.round}轮 · 数值调用成功 {sim.successful_model_calls}次</span></header><p className="energy-muted">预测由本轮时钟和已揭示数据驱动；重试与推进使用顶部统一操作，不从旧模型复算入口另起一套结果。</p><table><thead><tr><th>业务任务</th><th>本轮状态</th><th>已保存点</th><th>对应条件</th></tr></thead><tbody>{tasks.map(([key,name])=>{const outcome=sim.model_results?.[key],coverage=ctx.coverage.find(item=>item.key===key);return <tr key={key} aria-selected={module===key}><td>{name}</td><td>{stateName[outcome?.state||'']||'待核对'}</td><td>{coverage?.count??0}/{coverage?.expected??24}</td><td>{outcome?.reasons?.length?outcome.reasons.map(businessText).join('；'):coverage?.reason?businessText(coverage.reason):'等待本轮对应回执'}</td></tr>;})}</tbody></table></section>;
}
