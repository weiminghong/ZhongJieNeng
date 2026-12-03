import {fmt} from './api';
import type {RevisionEvaluation as Evaluation} from './simulationTypes';
import './styles/forecast-diagnostics.css';
export default function RevisionEvaluation({value,unit}:{value:Evaluation|undefined;unit:string}){
 if(!value)return null;const n=value.fresh;
 if(value.unclassified)return <section className="revision-evaluation" aria-label="新预测与基线分别评价"><p>旧记录有 {value.unclassified} 点未保存修订类型，暂不能拆分新预测和基线评价；整体采用曲线按原配对核对。</p></section>;
 return <section className="revision-evaluation" aria-label="新预测与基线分别评价"><dl><div><dt>本次新预测</dt><dd>{n.points} <small>点 · 已配对 {n.paired} 点</small></dd></div><div><dt>新预测平均绝对误差</dt><dd>{!n.points?'未产生新预测':n.paired?`${fmt(n.mae)} ${unit}`:'待实绩'}</dd></div><div><dt>同点日前基线误差</dt><dd>{!n.points?'暂无新预测样本':n.comparison_points?`${fmt(n.baseline_mae)} ${unit}`:'待实绩'}</dd></div></dl>{!!value.earlier?.points&&<p>此前已发预测 {value.earlier.points} 点 · 已配对 {value.earlier.paired} 点 · 平均绝对误差 {fmt(value.earlier.mae)} {unit}</p>}<p>基线延续 {value.baseline.points} 点 · 已配对 {value.baseline.paired} 点 · 平均绝对误差 {fmt(value.baseline.mae)} {unit}</p></section>;
}
