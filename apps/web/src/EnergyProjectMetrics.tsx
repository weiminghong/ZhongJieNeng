import {fmt} from './api';
import type {ProjectMetrics} from './energyTypes';

export default function EnergyProjectMetrics({metrics:m}:{metrics:ProjectMetrics}){
 const power=m.power_revision;
 const rows:[string,string,string][]=[
  ['日前电价平均绝对误差',`${m.price_day.count}点`,`${fmt(m.price_day.mae)} 美元/MWh`],
  ['日前电价均方根误差',`${m.price_day.count}点`,`${fmt(m.price_day.rmse)} 美元/MWh`],
  ['价差方向准确率',`${m.spread_direction.correct}/${m.spread_direction.count}点`,`${fmt(m.spread_direction.accuracy_percent)}%`],
  ['日前电量准确率',`${m.power_day.count}点`,`${fmt(m.power_day.accuracy_percent)}%`],
  ['日内电量准确率',`${power.updated.count}点`,`${fmt(power.updated.accuracy_percent)}%`],
  ['功率修订准确率增量',`${power.baseline.count}点`,`${fmt(power.accuracy_change_percentage_points)} 个百分点`],
  ['实时价格误差降幅',`${m.price_revision.count}点`,`${fmt(m.price_revision.mae_reduction_percent)}%`],
 ];
 return <section aria-label="复盘配对统计"><header className="energy-section-head"><h3>配对统计</h3></header>
  <table><thead><tr><th>指标</th><th>样本</th><th>结果</th></tr></thead><tbody>{rows.map(([name,count,value],i)=><tr key={i}><th scope="row">{name}</th><td>{count}</td><td>{value.startsWith('—')?'—':value}</td></tr>)}</tbody></table>
  {m.spread_direction.neutral_threshold!==null&&m.spread_direction.neutral_threshold!==undefined&&<dl className="energy-values"><div><dt>中性阈值</dt><dd>{fmt(m.spread_direction.neutral_threshold)} 美元/MWh</dd></div><div><dt>排除样本</dt><dd>{m.spread_direction.neutral_count??0}</dd></div><div><dt>零价差样本</dt><dd>{m.spread_direction.zero_count}</dd></div></dl>}
 </section>;
}