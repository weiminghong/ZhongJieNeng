import {useState} from 'react';
import EnergyBusinessClock from './EnergyBusinessClock';
import {EnergyTimeFacts} from './EnergyTimeContext';
import {utcLabel,utcRange} from './energyTimePresentation';
import {Pages} from './EnergyDetail';
import type {EPlan} from './energyTypes';

export default function EnergyPlanTimeRecords({plan,selected,changed}:{plan:EPlan;selected:string;changed:()=>void}){
 const [page,setPage]=useState(0),simulation=plan.simulation;
 if(!simulation)return <EnergyBusinessClock plan={plan} selected={selected} changed={changed} readOnly/>;
 const now=simulation.current_business_time||simulation.business_time,pages=Math.max(1,Math.ceil(plan.points.length/5)),current=Math.min(page,pages-1);
 return <section className="energy-plan-time-records" aria-label="本轮时段记录"><h3>本轮仿真时间与目标时段</h3><EnergyTimeFacts items={[{name:'方案保存时的模拟时间 · UTC',value:utcLabel(simulation.business_time)},{name:'本轮当前业务时间 · UTC',value:utcLabel(now)}]}/><p className="energy-muted">本轮时钟在页面顶部统一控制；这里核对保存记录与目标时段，不建立另一套推进时钟。</p><table><thead><tr><th>目标区间 · UTC</th><th>当前范围</th></tr></thead><tbody>{plan.points.slice(current*5,current*5+5).map(point=><tr key={point.start} aria-selected={point.start===selected}><td>{utcRange(point.start,point.end)}</td><td>{Date.parse(point.start)<Date.parse(now)?'已开始，仅供复盘':'未来范围，仍须核验模型窗口与操作权限'}</td></tr>)}</tbody></table><Pages page={current} pages={pages} total={plan.points.length} set={setPage}/></section>;
}
