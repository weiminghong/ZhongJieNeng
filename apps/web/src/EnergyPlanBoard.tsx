import {useEffect,useState} from 'react';
import {fmt} from './api';
import Chart,{baseOption,color} from './Chart';
import type {EChartsOption} from 'echarts';
import {Pages} from './EnergyDetail';
import {currentWindow,hour,isNumber,slot,timeBlocked,type WorkbenchPlan,type WorkbenchPoint} from './energyPlanWorkbenchState';

const stateName=(plan:WorkbenchPlan,p:WorkbenchPoint)=>timeBlocked(plan,p)?'已开始':Object.keys(p.manual).length?'人工调整':p.pv===null||p.price===null?'缺项':plan.archive?'已归档':'待审核';

function PlanCurve({plan,variable,selected,choose}:{plan:WorkbenchPlan;variable:'pv'|'price';selected:string;choose:(s:string)=>void}){
 const power=variable==='pv',points=plan.points;
 const lines=[{name:power?'日前基线':'日前价格',role:'chart-baseline',style:'dotted',values:points.map(p=>power?p.baseline_pv:p.baseline_price)},
  {name:power?'本次模型':'模型价格',role:power?'chart-power':'chart-price',style:'solid',values:points.map(p=>power?p.model_pv:p.model_price)},
  {name:'当前参考',role:'chart-human',style:'solid',values:points.map(p=>p[variable])}];
 const unit=power?'MW':'美元/MWh',labels=points.map(p=>hour(p.start));
 return <section className="plan-workbench-curve" aria-label={power?'方案功率采用':'方案价格参考'}><header><h3>{power?'功率采用':'价格参考'}<small>{unit}</small></h3><div className="plan-workbench-legend">{lines.map((line,i)=><span key={line.name} data-role={i}><i/>{line.name}</span>)}</div></header><div className="plan-workbench-chart"><Chart label={power?'方案功率共同时间轴':'方案价格共同时间轴'} theme="standard-light" onPoint={i=>points[i]&&choose(points[i].start)} option={()=>({...baseOption(),legend:{show:false},grid:{left:46,right:14,top:12,bottom:24},tooltip:{trigger:'axis',renderMode:'richText',confine:true,valueFormatter:(v:unknown)=>typeof v==='number'?fmt(v)+' '+unit:'—'},xAxis:{type:'category',data:labels,boundaryGap:false,axisLabel:{interval:Math.max(0,Math.ceil(labels.length/9)-1),fontSize:12,showMinLabel:true,showMaxLabel:true,hideOverlap:true,color:color('on-surface-variant')},axisLine:{lineStyle:{color:color('outline')}},axisTick:{show:false}},yAxis:{type:'value',splitNumber:3,axisLabel:{fontSize:12,color:color('on-surface-variant')},splitLine:{lineStyle:{color:color('chart-grid')}}},series:lines.map((line,i)=>({type:'line',name:line.name,data:line.values,connectNulls:false,showSymbol:false,lineStyle:{width:i===2?2:1.5,type:line.style,color:color(line.role)},itemStyle:{color:color(line.role)},markLine:i===0?{symbol:'none',silent:true,label:{show:false},data:[{yAxis:0,lineStyle:{color:color('outline'),type:'solid'}},{xAxis:hour(selected),lineStyle:{color:color('chart-baseline'),type:'dashed'}}]}:undefined}))} as EChartsOption)}/></div></section>;
}

export function EnergyPlanCurves({plan,point,choose}:{plan:WorkbenchPlan;point:WorkbenchPoint;choose:(s:string)=>void}){
 return <section className="plan-workbench-curves" aria-label="方案量价曲线"><PlanCurve plan={plan} variable="pv" selected={point.start} choose={choose}/><PlanCurve plan={plan} variable="price" selected={point.start} choose={choose}/></section>;
}

export default function EnergyPlanBoard({plan,point,choose,adjust,canAdjust,locked}:{plan:WorkbenchPlan;point:WorkbenchPoint;choose:(s:string)=>void;adjust:()=>void;canAdjust:boolean;locked:boolean}){
 const [page,setPage]=useState(0),points=plan.points;
 useEffect(()=>{const index=points.findIndex(p=>p.start===point.start);if(index>=0)setPage(Math.floor(index/5));},[plan.id,point.start]);
 const current=Math.min(page,Math.max(0,Math.ceil(points.length/5)-1));
 const warnings=(plan.analysis.adopted_risk?.warnings||[]).filter(w=>w.start===point.start||('starts' in w&&Array.isArray(w.starts)&&w.starts.includes(point.start)));
 const delta=isNumber(point.pv)&&isNumber(point.model_pv)?point.pv-point.model_pv:null;
 return <section className="plan-workbench-board" aria-label="分时采用">
  <header className="plan-workbench-table-heading"><h3>分时采用 <small>价格 · 美元/MWh</small></h3><div className="plan-workbench-selection"><span>{slot(point)}</span><span>较模型 {delta!==null&&delta>0?'+':''}{fmt(delta)} MW</span><span>{currentWindow(plan)?'风险':'已存风险'} {plan.analysis.adopted_risk?`${warnings.length}项`:'未核对'}</span><button type="button" disabled={locked} onClick={adjust}>{canAdjust?'调整参考':'查看参考'}</button></div></header>
  <table className="plan-workbench-table"><thead><tr><th scope="col">时段 · UTC</th><th scope="col">模型 MW</th><th scope="col">参考 MW</th><th scope="col">参考价格</th><th scope="col" className="plan-workbench-row-state">状态</th></tr></thead><tbody>{points.slice(current*5,current*5+5).map(p=><tr key={p.start} aria-selected={p.start===point.start}><th scope="row"><button type="button" aria-pressed={p.start===point.start} onClick={()=>choose(p.start)}>{slot(p)}</button><small className="plan-workbench-mobile-state">{stateName(plan,p)}</small></th><td>{fmt(p.model_pv)}</td><td>{fmt(p.pv)}</td><td>{fmt(p.price)}</td><td className="plan-workbench-row-state">{stateName(plan,p)}</td></tr>)}</tbody></table>
  <Pages page={current} pages={Math.max(1,Math.ceil(points.length/5))} total={points.length} set={setPage}/>
 </section>;
}
