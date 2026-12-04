import {useState} from 'react';
import {fmt} from './api';
import {EnergyLine} from './EnergyCharts';
import {Pages} from './EnergyDetail';
import {forecastReading,forecastUnit} from './energyForecastPresentation';
import type {EContext,Module} from './energyTypes';

export default function EnergyHistoricalReview({ctx,module,selected,choose}:{ctx:EContext;module:Module;selected:string;choose:(s:string)=>void}){
 const [page,setPage]=useState(0),unit=forecastUnit(module);
 const rows=ctx.points.map(point=>{const value=forecastReading(point,module);return {point,...value,error:value.current!==null&&value.actual!==null?value.current-value.actual:null};});
 const paired=rows.filter(row=>row.error!==null),mae=paired.length?paired.reduce((sum,row)=>sum+Math.abs(row.error!),0)/paired.length:null;
 const bias=paired.length?paired.reduce((sum,row)=>sum+row.error!,0)/paired.length:null;
 const pages=Math.max(1,Math.ceil(rows.length/5)),current=Math.min(page,pages-1);
 return <section className="energy-section energy-historical-review" aria-label="历史偏差对照"><header className="energy-section-header"><h3>历史预测与实绩对照</h3><span className="energy-muted">{ctx.day} · 已保存记录</span></header><div className="energy-review-metrics"><div><span>共同样本</span><strong>{paired.length}<small>小时</small></strong></div><div><span>平均绝对误差</span><strong>{fmt(mae)}<small>{unit}</small></strong></div><div><span>平均偏差 · 预测减实际</span><strong>{fmt(bias)}<small>{unit}</small></strong></div></div><EnergyLine label="历史同点预测偏差" labels={ctx.points.map(point=>point.hour)} selected={selected.slice(11,16)} unit={unit} height={230} lines={[{name:'历史偏差',style:'model',values:rows.map(row=>row.error)}]} onPoint={index=>rows[index]&&choose(rows[index].point.start)}/><table><thead><tr><th>UTC小时</th><th>历史预测</th><th>实际观测</th><th>偏差 · {unit}</th></tr></thead><tbody>{rows.slice(current*5,current*5+5).map(row=><tr key={row.point.start}><td><button onClick={()=>choose(row.point.start)}>{row.point.hour}</button></td><td>{fmt(row.current)}</td><td>{fmt(row.actual)}</td><td>{fmt(row.error)}</td></tr>)}</tbody></table><Pages page={current} pages={pages} total={rows.length} set={setPage}/></section>;
}
