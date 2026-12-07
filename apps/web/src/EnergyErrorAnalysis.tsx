import {fmt} from './api';
import {EnergyLine} from './EnergyCharts';
import {errorMetrics,type ErrorInput} from './energyErrorMetrics';
import './styles/energy-meeting-requirements.css';

type Props={rows:ErrorInput[];labels:string[];selected:string;choose:(index:number)=>void;unit:string;name:string;baseline?:boolean};
export default function EnergyErrorAnalysis({rows,labels,selected,choose,unit,name,baseline=false}:Props){
 const m=errorMetrics(rows);
 return <section className="energy-error-analysis" aria-label={name+'误差分析'}>
  <header><h3>{name}误差</h3><span>{m.count} / {m.total} 个区间已配对</span></header>
  <dl className="energy-error-statistics"><div><dt>平均绝对误差 MAE</dt><dd>{fmt(m.mae)} <small>{unit}</small></dd></div><div><dt>均方根误差 RMSE</dt><dd>{fmt(m.rmse)} <small>{unit}</small></dd></div><div><dt>平均偏差</dt><dd>{fmt(m.bias)} <small>{unit}</small></dd></div></dl>
  {m.count?<EnergyLine label={name+'预测减实际的误差趋势'} labels={labels} selected={selected} unit={unit} height={190} lines={[{name:'预测减实际',style:'residual',values:m.errors}]} onPoint={choose}/>:<p className="energy-empty" role="status">当前没有同时具备预测与实绩的区间，实绩到达后自动配对。</p>}
  <p className="energy-error-explanation">正值为高估，负值为低估。实际零值参与；缺预测 {m.missingPrediction} 个区间，已有预测但实绩未到或缺失 {m.missingActual} 个区间。</p>
  {baseline&&<p className="energy-error-explanation">与日前基线共同配对 {m.commonCount} 个区间。{m.improvementPercent!==null?`MAE 相对${m.improvementPercent>=0?'下降':'上升'} ${fmt(Math.abs(m.improvementPercent))}%。`:m.baselineMae===0?'基线 MAE 为零，相对改善率无定义。':'资料不足，暂不计算相对改善率。'}</p>}
 </section>;
}
