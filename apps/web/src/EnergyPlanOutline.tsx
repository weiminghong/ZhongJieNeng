import {businessText} from './presentation';
import type {WorkbenchPlan} from './energyPlanWorkbenchState';
import './styles/energy-business-framework.css';
export default function EnergyPlanOutline({plan}:{plan:WorkbenchPlan}){
 const ready=!plan.analysis.manual_revision&&plan.analysis.status==='succeeded';
 const primary=ready?plan.analysis.recommendations?.[0]:undefined,alternative=ready?plan.analysis.recommendations?.[1]:undefined,counterview=ready?plan.analysis.counterview?.[0]:undefined;const second=alternative||counterview;
 return <section className="energy-plan-outline" aria-label="方案概览"><header><h3>方案概览</h3><span className="energy-status">{ready?'本版研判已保存':'本版研判待完成'}</span></header><p>{businessText(plan.analysis.summary||'等待本版研判')}</p><div><article><h4>主要建议</h4><p>{businessText(primary?.title||'等待本版研判')}</p>{primary&&<small>{businessText(primary.text)}</small>}</article><article><h4>{alternative?'备选建议':counterview?'反方核对':'备选建议'}</h4><p>{businessText(second?.title||'暂未形成备选建议')}</p>{second&&<small>{businessText(second.text)}</small>}</article></div></section>;
}
