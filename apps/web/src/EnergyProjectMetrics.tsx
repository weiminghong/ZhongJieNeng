import {useState} from 'react';
import {fmt} from './api';
import type {ProjectMetrics} from './energyTypes';

export default function EnergyProjectMetrics({metrics:m}:{metrics:ProjectMetrics}){
 const [showMethod,setShowMethod]=useState(false);
 const power=m.power_revision;
 const rows:[string,string,string,string][]=[
  ['日前电价',`${m.price_day.count}点`,`${fmt(m.price_day.mae)} 美元/MWh`,'平均绝对误差'],
  ['日前电价',`${m.price_day.count}点`,`${fmt(m.price_day.rmse)} 美元/MWh`,'均方根误差'],
  ['价差方向',`${m.spread_direction.correct}/${m.spread_direction.count}点`,`${fmt(m.spread_direction.accuracy_percent)}%`,'预测与实际同方向'],
  ['日前功率',`${m.power_day.count}点`,`${fmt(m.power_day.accuracy_percent)}%`,'按区间时长折算电量准确率'],
  ['日内功率',`${power.updated.count}点`,`${fmt(power.updated.accuracy_percent)}%`,'与日前使用相同有效区间'],
  ['功率修订',`${power.baseline.count}点`,`${fmt(power.accuracy_change_percentage_points)} 个百分点`,'日内准确率减日前准确率'],
  ['实时价格修订',`${m.price_revision.count}点`,`${fmt(m.price_revision.mae_reduction_percent)}%`,'对同一实时实际价的平均绝对误差下降'],
 ];
 return <section aria-label="复盘配对统计"><header className="energy-section-head"><h3>本次配对统计</h3><button aria-expanded={showMethod} onClick={()=>setShowMethod(v=>!v)}>{showMethod?'收起计算口径':'计算口径'}</button></header>
  <table><thead><tr><th>比较对象</th><th>有效配对</th><th>结果</th><th>含义</th></tr></thead><tbody>{rows.map(([name,count,value,meaning],i)=><tr key={i}><th scope="row">{name}</th><td>{count}</td><td>{value.startsWith('—')?'—':value}</td><td>{meaning}</td></tr>)}</tbody></table>
  <p className="energy-muted">{m.enterprise_acceptance.reason}。{m.revenue_acceptance.reason}。</p>
  {showMethod&&<div className="energy-analysis-text"><p>电量准确率＝（1－绝对电量误差合计÷实际电量合计）×100%。功率乘各区间小时数得到研究估算电量；负功率原记录不计入电量指标，合计为零时留空，结果不强制截到零。</p><p>价差方向按预测价差×实际价差大于零计为正确。两侧统一使用实时减日前价。{m.spread_direction.neutral_threshold!==null&&m.spread_direction.neutral_threshold!==undefined?<>本快照按 {fmt(m.spread_direction.neutral_threshold)} 美元/MWh 筛除中性样本 {m.spread_direction.neutral_count??0} 点，依据：{m.spread_direction.basis}。</>:<>未启用中性筛选；零价差保留在分母，共 {m.spread_direction.zero_count} 点。</>}这是研究配对统计，不是申报前验收结论。</p><p>误差下降率＝（基准误差－修订误差）÷基准误差×100%；基准误差为零时留空。这里比较日前基线与日内修订，不代表相对企业原系统的验收提升。</p></div>}
 </section>;
}
