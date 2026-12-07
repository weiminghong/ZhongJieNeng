import {fmt} from './api';
import {forecastReading,forecastTitle,forecastUnit} from './energyForecastPresentation';
import type {EContext,Module} from './energyTypes';
export default function EnergyForecastSummary({ctx,module,selected}:{ctx:EContext;module:Module;selected:string}){
 const point=ctx.points.find(p=>p.start===selected)||ctx.points[0],coverage=ctx.coverage.find(c=>c.key===module),reading=point?forecastReading(point,module):null;
 const paired=ctx.points.filter(p=>{const r=forecastReading(p,module),visible=!ctx.simulation||!(module.startsWith('pv')||module.endsWith('update'))||Date.parse(p.end)<=Date.parse(ctx.cutoff);return r.current!==null&&r.actual!==null&&visible;}).length;
 return <section className="business-task-summary" aria-label="当前预测任务摘要"><div className="business-task-identity"><span>{module.endsWith('update')?'日内跟踪':'日前准备'}</span><h2>{forecastTitle(module)}</h2><p>{module==='pv_update'?'在日前基线上核对日内残差修正':module==='price_update'?'直接价差与加回价格分别核对':module==='pv_day'?'日前功率与已揭示实绩同点对照':'日前价格与出清价同点对照'}</p></div><dl><div><dt>{point?.hour||'所选小时'} · {module==='pv_update'?'修正后功率':module==='price_update'?'预测价差':'模型预测'}</dt><dd>{fmt(reading?.current)}<small>{forecastUnit(module)}</small></dd></div><div><dt>保存结果覆盖</dt><dd>{coverage?coverage.count+' / '+coverage.expected:'—'}<small>小时</small></dd></div><div><dt>可配对实绩</dt><dd>{paired}<small>小时 · 当前观察范围</small></dd></div></dl></section>;
}
