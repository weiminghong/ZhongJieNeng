import {useState} from 'react';
import {Activity} from 'lucide-react';
import EnergyDialog from './EnergyDialog';
import {businessText} from './presentation';
import {forecastTitle} from './energyForecastPresentation';
import type {EContext,Module} from './energyTypes';

const phases:Record<string,string>={succeeded:'预测已生成',queued:'等待计算',pending:'等待计算',running:'计算中',blocked:'资料缺项',failed:'计算失败',not_requested:'本时点未更新'};

export default function EnergyTaskStatus({ctx,module}:{ctx:EContext;module:Module}){
 const [visible,setVisible]=useState(false);
 const task=ctx.simulation?.model_results?.[module];
 const target=ctx.coverage.find(item=>item.key===module);
 const problem=task?.state==='blocked'||task?.state==='failed';
 return <>
  <button type="button" className="mq-model-trigger" aria-haspopup="dialog" onClick={()=>setVisible(true)}><Activity size={16}/>模型任务</button>
  {visible&&<EnergyDialog title="专业模型任务" description={ctx.day+' · '+forecastTitle(module)} close={()=>setVisible(false)} wide>
   <section className="mq-task" aria-label="预测任务状态">
    <header><h3>{task?phases[task.state]||'状态待核实':ctx.history_view?'历史保存结果':ctx.day_ahead_baseline?'日前预测记录':'预测记录'}</h3>
     {target&&<span>已有 {target.count} / {target.expected} 个时段</span>}</header>
    {problem&&<div className="energy-error" role="status">{task.reasons?.length?task.reasons.map(businessText).join('、'):target?.reason?businessText(target.reason):'当前任务未完成'}</div>}
    <table className="plan-business-table"><thead><tr><th>预测功能</th><th>计算状态</th><th>已有时段</th><th>记录说明</th></tr></thead>
    <tbody>{ctx.coverage.map(row=>{
     const outcome=ctx.simulation?.model_results?.[row.key];
     return <tr key={row.key} aria-selected={module===row.key}>
      <th scope="row">{forecastTitle(row.key)}</th>
      <td data-label="计算状态">{outcome?phases[outcome.state]||'状态待核实':row.count?'已保存记录':'暂无结果'}</td>
      <td data-label="已有时段">{row.count} / {row.expected}</td>
      <td data-label="记录说明">{outcome?.reasons?.length?outcome.reasons.map(businessText).join('、'):row.reason?businessText(row.reason):'—'}</td>
     </tr>;
    })}</tbody></table>
   </section>
  </EnergyDialog>}
 </>;
}
