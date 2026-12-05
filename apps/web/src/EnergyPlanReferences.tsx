import {useEffect,useState} from 'react';
import {fmt} from './api';
import EnergyDialog from './EnergyDialog';
import {EnergyPlanCurves} from './EnergyPlanBoard';
import {Pages} from './EnergyDetail';
import {fullTime,slot,type WorkbenchPlan,type WorkbenchPoint} from './energyPlanWorkbenchState';

export default function EnergyPlanReferences({plan,point,choose,close}:{plan:WorkbenchPlan;point:WorkbenchPoint;choose:(start:string)=>void;close:()=>void}){
 const [page,setPage]=useState(Math.max(0,Math.floor(plan.points.findIndex(p=>p.start===point.start)/5)));
 useEffect(()=>{const index=plan.points.findIndex(p=>p.start===point.start);if(index>=0)setPage(Math.floor(index/5));},[point.start,plan.id]);
 return <EnergyDialog title="本版量价依据" wide close={close}><section className="plan-office-reference"><p>第{plan.version}版 · {plan.day} · 信息截止 {fullTime(plan.cutoff_at)}</p><EnergyPlanCurves plan={plan} point={point} choose={choose}/><h3>分时参考</h3><table className="plan-office-reference-table"><thead><tr><th scope="col">时段 · UTC</th><th scope="col">模型功率 · MW</th><th scope="col">方案功率 · MW</th><th scope="col">模型价格 · 美元/MWh</th><th scope="col">方案价格 · 美元/MWh</th></tr></thead><tbody>{plan.points.slice(page*5,page*5+5).map(p=><tr key={p.start} aria-selected={p.start===point.start}><th scope="row"><button type="button" aria-pressed={p.start===point.start} onClick={()=>choose(p.start)}>{slot(p)}</button></th><td data-label="模型功率 · MW">{fmt(p.model_pv)}</td><td data-label="方案功率 · MW">{fmt(p.pv)}</td><td data-label="模型价格 · 美元/MWh">{fmt(p.model_price)}</td><td data-label="方案价格 · 美元/MWh">{fmt(p.price)}</td></tr>)}</tbody></table><Pages page={page} pages={Math.max(1,Math.ceil(plan.points.length/5))} total={plan.points.length} set={setPage}/><p className="plan-office-muted">模型原值与本版采用值只读；保存版本保留原有差量。</p></section></EnergyDialog>;
}
