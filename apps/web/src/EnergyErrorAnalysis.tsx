import {fmt} from './api';
import {EnergyLine} from './EnergyCharts';
import {errorMetrics,type ErrorInput} from './energyErrorMetrics';
import './styles/energy-meeting-requirements.css';

type Props={rows:ErrorInput[];labels:string[];selected:string;choose:(index:number)=>void;unit:string;name:string;baseline?:boolean};
export default function EnergyErrorAnalysis({rows,labels,selected,choose,unit,name,baseline=false}:Props){
 const m=errorMetrics(rows);
 return <section className="energy-error-analysis" aria-label={name+'误差分析'}>
  <header><h3>{name}误差</h3><span>{unit} · 配对 {m.count}/{m.total}</span></header>
  <dl className="energy-error-statistics"><div><dt>平均绝对误差</dt><dd>{fmt(m.mae)}</dd></div><div><dt>均方根误差</dt><dd>{fmt(m.rmse)}</dd></div><div><dt>平均偏差</dt><dd>{fmt(m.bias)}</dd></div></dl>
  {m.count?<EnergyLine signedBars label={name+'误差趋势'} labels={labels} selected={selected} unit={unit} height={190} lines={[{name:'误差',style:'residual',values:m.errors}]} onPoint={choose}/>:<p className="energy-empty" role="status">暂无配对实绩</p>}
  {baseline&&m.commonCount>0&&<dl className="energy-error-baseline"><div><dt>共同样本</dt><dd>{m.commonCount}</dd></div><div><dt>相对基线改善</dt><dd>{m.improvementPercent===null?'—':fmt(m.improvementPercent)+'%'}</dd></div></dl>}
 </section>;
}
