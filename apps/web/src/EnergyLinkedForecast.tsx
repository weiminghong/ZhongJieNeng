import {useEffect, useState} from 'react';
import {fmt} from './api';
import {EnergyLine, type Line} from './EnergyCharts';
import type {EContext, Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {warningMarkers} from './energyWarnings';
import {actualAvailability,forecastReading} from './energyForecastPresentation';
import {linkedValues, type LinkedMeasure} from './energyLinkedPresentation';
import {isHistoricalRecord,currentRecordWarnings} from './energyRecordScope';
import './styles/energy-linked-workspace.css';

type Props = {hourlyDetails?:boolean;ctx: EContext; module: Module; selected: string; choose: (start: string) => void; onWarning?:(start:string)=>void; warnings?: AdoptedWarning[]; priceMeasure?:'level'|'spread'; onPriceViewChange?:(view:'level'|'spread')=>void};

export default function EnergyLinkedForecast({ctx, module, selected, choose, onWarning, warnings:providedWarnings = [], priceMeasure, onPriceViewChange,hourlyDetails=false}: Props) {
  const historical=isHistoricalRecord(ctx),warnings=currentRecordWarnings(ctx,providedWarnings);
  const intraday = module.endsWith('update');
  const initialMeasure = (): LinkedMeasure => module === 'price_update' ? 'spread' : module.startsWith('pv') ? 'power' : 'price';
  const [measure, setMeasure] = useState<LinkedMeasure>(initialMeasure);
  const [priceView, setPriceView] = useState<'price' | 'spread'>(() => module === 'price_update' ? 'spread' : 'price');
  const [page, setPage] = useState(0);
  const selectedIndex = ctx.points.findIndex(point => point.start === selected);
  useEffect(() => {setMeasure(initialMeasure()); setPriceView(module === 'price_update' ? 'spread' : 'price');}, [module]);
  useEffect(()=>{if(priceMeasure!==undefined)setPriceView(priceMeasure==='spread'?'spread':'price');},[priceMeasure,module]);
  useEffect(() => setPage(0), [ctx.source_id, ctx.day]);
  useEffect(() => {if (selectedIndex >= 0) setPage(Math.floor(selectedIndex / 5));}, [selectedIndex]);
  const pages = Math.max(1, Math.ceil(ctx.points.length / 5)), current = Math.min(page, pages - 1);
  const reading = (point: EContext['points'][number], quantity: LinkedMeasure) => {
    if (intraday) return linkedValues(point, quantity);
    const value = forecastReading(point, quantity === 'power' ? 'pv_day' : 'price_day');
    return {baseline: value.current, updated: null, correction: null, actual: value.actual};
  };
  const series = (quantity: LinkedMeasure): Line[] => {
    const rows = ctx.points.map(point => reading(point, quantity));
    const power = quantity === 'power', spread = quantity === 'spread';
    return [
      ...(!spread ? [{name: intraday ? '日前基线' : '日前预测', style: intraday ? 'reference' as const : 'model' as const, tone: intraday ? undefined : power ? 'power' as const : 'price' as const, values: rows.map(row => row.baseline)}] : []),
      ...(intraday ? [{name: spread ? '预测价差' : power?'修正后预测（未更新处沿用日前）':'实时价格参考（未更新处沿用日前）', style: 'model' as const, tone: spread ? 'spread' as const : 'update' as const, values: rows.map(row => row.updated??(spread?null:row.baseline))},...(!spread?[{name:'本轮真实修订点',style:'human' as const,tone:'update' as const,values:rows.map(row=>row.updated)}]:[])] : []),
      ...(!rows.some(row=>row.baseline!==null)&&quantity!=='spread'&&ctx.display_reference?[{name:'上轮已计算基线（仅参考）',style:'reference' as const,values:ctx.points.map(point=>point.reference_predictions?.[quantity==='power'?'pv_day':'price_day']??null)}]:[]),
      {name: historical?'实际观测':'已揭示实绩', style: 'actual', values: rows.map(row => row.actual)},
    ];
  };
  const labels = ctx.points.map(point => point.hour);
  const markers = ctx.points.map(point => ({start: point.start, pv: point.predictions[intraday ? 'pv_update' : 'pv_day']?.value ?? null, price: point.predictions[intraday ? 'price_update' : 'price_day']?.value ?? null}));
  const cutoff = ctx.cutoff.slice(0, 10) === ctx.day ? ctx.cutoff.slice(11, 16) : undefined;
  const tableName = measure === 'power' ? '功率' : measure === 'price' ? '价格' : '价差';
  const unit = measure === 'power' ? 'MW' : '美元/MWh';
  const chooseMeasure = (next: LinkedMeasure) => {setMeasure(next); if (next !== 'power'){setPriceView(next);onPriceViewChange?.(next==='spread'?'spread':'level');}};
  const hasValues=(lines:Line[])=>lines.some(line=>line.values.some(value=>value!==null&&value!==undefined&&Number.isFinite(value)));
  const missing=(target:Module)=><div className="energy-linked-missing" role="status"><h3>本轮{target.startsWith('pv')?'出力':'价格'}预测尚未生成</h3><p>{ctx.coverage.find(c=>c.key===target)?.reason||'模型和输入条件尚未齐备。'}</p><span>原D日保存曲线未作为本轮预测；可在风险与偏差、模型执行中核对具体缺项。</span></div>;

  return <section className={'energy-linked-workspace energy-dual-forecast energy-direct-forecast'+(hourlyDetails?'':' energy-core-forecast')} aria-label="量价联动工作区">
    <div className="energy-linked-charts">{ctx.display_reference&&<p className="energy-reference-loading" role="status">{ctx.display_reference.name}。灰线不计入本轮预测完成数。</p>}
      <section className="energy-linked-chart" aria-label="功率联动图">
        <header><h2>光伏出力</h2><span>MW</span></header>
        {ctx.simulation&&!hasValues(series('power'))?missing(intraday?'pv_update':'pv_day'):<EnergyLine label="光伏出力预测与已到实际" height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="MW" lines={series('power')}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} onWarning={onWarning ? index => ctx.points[index] && onWarning(ctx.points[index].start) : undefined}
          warnings={warningMarkers(markers, warnings, 'pv', index => {const row = reading(ctx.points[index], 'power'); return intraday ? row.updated : row.baseline;})}/>}
      </section>
      <section className="energy-linked-chart" aria-label="价格联动图">
        <header><h2>{priceView === 'spread' ? '日前—实时价差' : '电价'}</h2>{intraday&&!hourlyDetails&&<nav className="energy-linked-price-view" aria-label="价格图内容">{(['price','spread'] as const).map(next=><button key={next} aria-pressed={priceView===next} onClick={()=>{setPriceView(next);onPriceViewChange?.(next==='spread'?'spread':'level');}}>{next==='price'?'价格':'价差'}</button>)}</nav>}<span>美元/MWh</span></header>
        {ctx.simulation&&!hasValues(series(priceView))?missing(intraday?'price_update':'price_day'):<EnergyLine label={priceView === 'spread' ? '预测价差与已到实际' : '电价预测与已到实际'} height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="美元/MWh" lines={series(priceView)}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} onWarning={onWarning ? index => ctx.points[index] && onWarning(ctx.points[index].start) : undefined}
          warnings={warningMarkers(markers, warnings, 'price', index => {const row = reading(ctx.points[index], priceView); return intraday ? row.updated : row.baseline;})}/>}
      </section>
    </div>
    {hourlyDetails&&(!ctx.simulation||hasValues(series(measure)))&&<section className="energy-linked-table" aria-label="逐时量价数值">
      <header><h2>{historical?'历史逐时记录':'本轮逐时数值'}</h2><nav aria-label="数值对象">{(['power', 'price', ...(intraday ? ['spread'] : [])] as LinkedMeasure[]).map(next => <button key={next} aria-pressed={measure === next} onClick={() => chooseMeasure(next)}>{next === 'power' ? '功率' : next === 'price' ? '价格' : '价差'}</button>)}</nav><span>{unit}</span></header>
      <table><thead><tr><th>UTC小时</th>{measure !== 'spread' && <th>{intraday ? '日前基线' : '日前预测'}</th>}{intraday && <th>{measure === 'spread' ? '预测价差' : measure === 'power' ? '日内参考' : '加回价格参考'}</th>}{intraday && measure !== 'spread' && <th>较日前变化</th>}<th>已到实际</th></tr></thead>
        <tbody>{ctx.points.slice(current * 5, current * 5 + 5).map(point => {const row = reading(point, measure); return <tr key={point.start} aria-selected={point.start === selected}><td><button onClick={() => choose(point.start)}>{point.hour}</button></td>{measure !== 'spread' && <td>{fmt(row.baseline)}</td>}{intraday && <td>{fmt(row.updated??(measure==='spread'?null:row.baseline))}{row.updated===null&&measure!=='spread'&&row.baseline!==null&&<small>沿用日前</small>}</td>}{intraday && measure !== 'spread' && <td>{row.correction !== null && row.correction > 0 ? '+' : ''}{fmt(row.correction)}</td>}<td>{row.actual === null ? actualAvailability(point,measure==='power'?'solar_actual_mw':measure==='spread'?'rt_minus_da_lmp':intraday?'rt_lmp':'dam_lmp')==='not_revealed'?'未到时点':'资料缺失' : fmt(row.actual)}</td></tr>;})}</tbody>
      </table>
      <nav className="energy-pages" aria-label={tableName + '明细翻页'}><button disabled={!current} onClick={() => setPage(current - 1)}>上一页</button><span>{current + 1} / {pages} · {ctx.points.length}小时</span><button disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>下一页</button></nav>
    </section>}
  </section>;
}
