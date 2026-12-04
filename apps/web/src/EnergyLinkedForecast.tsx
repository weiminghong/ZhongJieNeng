import {useEffect, useState} from 'react';
import {fmt} from './api';
import {EnergyLine, type Line} from './EnergyCharts';
import type {EContext, Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {warningMarkers} from './energyWarnings';
import {forecastReading} from './energyForecastPresentation';
import {linkedValues, type LinkedMeasure} from './energyLinkedPresentation';
import {isHistoricalRecord,currentRecordWarnings} from './energyRecordScope';
import {utcLabel} from './energyTimePresentation';
import {businessText} from './presentation';
import './styles/energy-linked-workspace.css';

type Props = {ctx: EContext; module: Module; selected: string; choose: (start: string) => void; warnings?: AdoptedWarning[]; priceMeasure?:'level'|'spread'; onPriceViewChange?:(view:'level'|'spread')=>void; hourlyDetails?:boolean};

export default function EnergyLinkedForecast({ctx, module, selected, choose, warnings:providedWarnings = [], priceMeasure, onPriceViewChange, hourlyDetails=false}: Props) {
  const historical=isHistoricalRecord(ctx),warnings=currentRecordWarnings(ctx,providedWarnings);
  const intraday = module.endsWith('update');
  const initialMeasure = (): LinkedMeasure => module === 'price_update' ? 'spread' : module.startsWith('pv') ? 'power' : 'price';
  const [measure, setMeasure] = useState<LinkedMeasure>(initialMeasure);
  const [priceView, setPriceView] = useState<'price' | 'spread'>(() => module === 'price_update' ? 'spread' : 'price');
  const [page, setPage] = useState(0);
  const [view, setView] = useState<'charts'|'details'>('charts');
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
      ...(intraday ? [{name: spread ? '预测价差' : power ? '修正后预测' : '实时价格参考', style: 'model' as const, tone: spread ? 'spread' as const : 'update' as const, values: rows.map(row => row.updated)}] : []),
      {name: historical?'实际观测':'已揭示实绩', style: 'actual', values: rows.map(row => row.actual)},
    ];
  };
  const labels = ctx.points.map(point => point.hour);
  const markers = ctx.points.map(point => ({start: point.start, pv: point.predictions[intraday ? 'pv_update' : 'pv_day']?.value ?? null, price: point.predictions[intraday ? 'price_update' : 'price_day']?.value ?? null}));
  const cutoffLabel = utcLabel(ctx.cutoff);
  const cutoff = cutoffLabel.slice(0, 10) === ctx.day ? cutoffLabel.slice(11, 16) : undefined;
  const chooseMeasure = (next: LinkedMeasure) => {setMeasure(next); if (next !== 'power'){setPriceView(next);onPriceViewChange?.(next==='spread'?'spread':'level');}};
  const choosePrice = (next:'price'|'spread') => {setPriceView(next);onPriceViewChange?.(next==='spread'?'spread':'level');};
  const hasValues=(lines:Line[])=>lines.some(line=>line.values.some(value=>value!==null&&value!==undefined&&Number.isFinite(value)));
  const missing=(target:Module)=><div className="energy-linked-missing" role="status"><h3>本轮{target.startsWith('pv')?'出力':'价格'}预测尚未生成</h3><p>{businessText(ctx.coverage.find(c=>c.key===target)?.reason||'模型和输入条件尚未齐备。')}</p></div>;

  return <section className={'energy-linked-workspace energy-dual-forecast'+(hourlyDetails?'':' energy-core-forecast')} aria-label="量价联动工作区">
    {hourlyDetails&&<nav className="energy-result-switch" aria-label="结果展示方式"><button aria-pressed={view==='charts'} onClick={()=>setView('charts')}>量价曲线</button><button aria-pressed={view==='details'} onClick={()=>setView('details')}>逐时明细</button></nav>}
    {(!hourlyDetails||view==='charts')&&<div className="energy-linked-charts">
      <section className="energy-linked-chart" aria-label="功率联动图">
        <header><h2>光伏出力</h2><span>MW</span></header>
        {ctx.simulation&&!hasValues(series('power'))?missing(intraday?'pv_update':'pv_day'):<EnergyLine label="光伏出力预测与已到实际" height={260} labels={labels} selected={utcLabel(selected).slice(11, 16)} cutoff={cutoff} unit="MW" lines={series('power')}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)}
          warnings={warningMarkers(markers, warnings, 'pv', index => {const row = reading(ctx.points[index], 'power'); return intraday ? row.updated : row.baseline;})}/>}
      </section>
      <section className="energy-linked-chart" aria-label="价格联动图">
        <header><h2>{priceView === 'spread' ? '日前—实时价差' : '电价'}</h2>{intraday&&<nav className="energy-linked-price-view" aria-label="价格图内容"><button aria-pressed={priceView==='price'} onClick={()=>choosePrice('price')}>价格</button><button aria-pressed={priceView==='spread'} onClick={()=>choosePrice('spread')}>价差</button></nav>}<span>美元/MWh</span></header>
        {ctx.simulation&&!hasValues(series(priceView))?missing(intraday?'price_update':'price_day'):<EnergyLine label={priceView === 'spread' ? '预测价差与已到实际' : '电价预测与已到实际'} height={260} labels={labels} selected={utcLabel(selected).slice(11, 16)} cutoff={cutoff} unit="美元/MWh" lines={series(priceView)}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)}
          warnings={warningMarkers(markers, warnings, 'price', index => {const row = reading(ctx.points[index], priceView); return intraday ? row.updated : row.baseline;})}/>}
      </section>
    </div>}
    {hourlyDetails&&view==='details'&&<section className="energy-linked-table energy-quantity-details" data-quantity={measure} aria-label="逐时量价数值">
      <header><h2>{historical?'历史逐时记录':'本轮逐时数值'}</h2><nav aria-label="数值对象">{(['power', 'price', ...(intraday ? ['spread'] : [])] as LinkedMeasure[]).map(next => <button key={next} aria-pressed={measure === next} onClick={() => chooseMeasure(next)}>{next === 'power' ? '功率' : next === 'price' ? '价格' : '价差'}</button>)}</nav></header>
      <table><thead><tr><th rowSpan={2}>时段<br/>UTC</th><th className="energy-value-power" colSpan={intraday?4:2}>光伏出力 · MW</th><th className="energy-value-price" colSpan={intraday?4:2}>电价 · 美元/MWh</th>{intraday&&<th className="energy-value-spread" colSpan={2}>价差 · 美元/MWh</th>}</tr><tr>
        <th className="energy-value-power">日前</th>{intraday&&<><th className="energy-value-power">本轮</th><th className="energy-value-power">变化</th></>}<th className="energy-value-power">实际</th>
        <th className="energy-value-price">日前</th>{intraday&&<><th className="energy-value-price">加回参考</th><th className="energy-value-price">变化</th></>}<th className="energy-value-price">实际</th>
        {intraday&&<><th className="energy-value-spread">预测</th><th className="energy-value-spread">实际</th></>}
      </tr></thead><tbody>{ctx.points.slice(current*5,current*5+5).map(point=>{const p=reading(point,'power'),r=reading(point,'price'),s=reading(point,'spread');const actual=(v:number|null)=>v===null?point.actual_visible?'缺失':'未到':fmt(v);const delta=(v:number|null)=>(v!==null&&v>0?'+':'')+fmt(v);return <tr key={point.start} aria-selected={point.start===selected}>
        <td><button onClick={()=>choose(point.start)}>{point.hour}</button></td><td className="energy-value-power">{fmt(p.baseline)}</td>{intraday&&<><td className="energy-value-power">{fmt(p.updated)}</td><td className="energy-value-power">{delta(p.correction)}</td></>}<td className="energy-value-power">{actual(p.actual)}</td>
        <td className="energy-value-price">{fmt(r.baseline)}</td>{intraday&&<><td className="energy-value-price">{fmt(r.updated)}</td><td className="energy-value-price">{delta(r.correction)}</td></>}<td className="energy-value-price">{actual(r.actual)}</td>
        {intraday&&<><td className="energy-value-spread">{fmt(s.updated)}</td><td className="energy-value-spread">{actual(s.actual)}</td></>}
      </tr>;})}</tbody></table>
      <nav className="energy-pages" aria-label="量价明细翻页"><button disabled={!current} onClick={() => setPage(current - 1)}>上一页</button><span>{current + 1} / {pages} · {ctx.points.length}小时</span><button disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>下一页</button></nav>
    </section>}
  </section>;
}
