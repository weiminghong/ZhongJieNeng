import {businessText} from './presentation';
import type {WorkbenchPlan} from './energyPlanWorkbenchState';
import './styles/energy-business-framework.css';
export default function EnergyPlanOutline({plan}:{plan:WorkbenchPlan}){
 const ready=!plan.analysis.manual_revision&&plan.analysis.status==='succeeded';
 const primary=ready?plan.analysis.recommendations?.[0]:undefined,alternative=ready?plan.analysis.counterview?.[0]||plan.analysis.recommendations?.[1]:undefined;
 return <section className="energy-plan-outline" aria-label="方案概览"><header><h3>方案概览</h3></header><p>{businessText(plan.analysis.summary||'等待本版研判')}</p><div><article><h4>主要建议</h4><p>{businessText(primary?.title||'等待本版研判')}</p>{primary&&<small>{businessText(primary.text)}</small>}</article><article><h4>备选考虑</h4><p>{businessText(alternative?.title||'暂未形成备选建议')}</p>{alternative&&<small>{businessText(alternative.text)}</small>}</article><article><h4>人工审核</h4><p>{plan.archive?'本版已确认归档':'核对建议与采用值后确认'}</p><small>修改理由、采用结果和处理过程保存在各版本中</small></article></div></section>;
}
