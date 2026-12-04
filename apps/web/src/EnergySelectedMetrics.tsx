import type {ReactNode} from 'react';
import {TriangleAlert} from 'lucide-react';
import {fmt} from './api';
import type {EContext, Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {linkedValues, numberValue} from './energyLinkedPresentation';
import {inputRecordName, type InputRecordKind} from './energyInputPresentation';
import {actualAvailability} from './energyForecastPresentation';
import {marketLocalLabel} from './energyTimePresentation';

type Props = {ctx: EContext; start: string; module: Module; kind: InputRecordKind; warnings: AdoptedWarning[]; loading: boolean; error: string; openInputs: () => void; openRisk?: () => void; children?: ReactNode};
const signed = (value: number | null | undefined) => (value !== null && value !== undefined && value > 0 ? '+' : '') + fmt(value);

export default function EnergySelectedMetrics({ctx, start, module, kind, warnings, loading, error, openInputs, openRisk, children}: Props) {
  const point = ctx.points.find(item => item.start === start);
  const intraday = module.endsWith('update');
  const power = point ? linkedValues(point, 'power') : null, price = point ? linkedValues(point, 'price') : null;
  const powerPrediction = point?.predictions[intraday ? 'pv_update' : 'pv_day'];
  const pricePrediction = point?.predictions[intraday ? 'price_update' : 'price_day'];
  const actual = (quantity: 'power' | 'price') => point?.actual_visible
    ? quantity === 'power' ? point.pv_comparison : numberValue(point.observation_values?.[intraday ? 'rt_lmp' : 'dam_lmp'])
    : null;
  const actualText = (quantity:'power'|'price') => {const field=quantity==='power'?'solar_actual_mw':intraday?'rt_lmp':'dam_lmp';const state=point?actualAvailability(point,field):'not_revealed';return state==='not_revealed'?'未到时点':state==='missing'?'资料缺失':fmt(actual(quantity));};
  const current = warnings.filter(item => item.start === start && item.transition !== 'resolved');
  const names = [...new Set(current.map(item => item.name))];
  const end = point ? (point.end.slice(0, 10) !== point.start.slice(0, 10) ? '次日' : '') + point.end.slice(11, 16) : '—';
  const rawCorrection = point?.predictions.pv_update?.correction;

  return <aside className="energy-detail energy-detail-linked energy-detail-concise" aria-label="选中小时详情">
    <header className="energy-detail-heading"><h2>{start.slice(11, 16)}—{end} <small>UTC</small></h2><p>{marketLocalLabel(start)}</p></header>
    <div className="energy-slot-metrics">
      <section className="energy-slot-metric" aria-label="所选时段功率"><header><h3>光伏出力</h3><span>MW</span></header><dl>
        {intraday && <div><dt>日前基线</dt><dd>{fmt(power?.baseline)}</dd></div>}
        <div className="energy-slot-current"><dt>{intraday ? powerPrediction?'日内修正参考':'沿用日前基线' : '日前预测'}</dt><dd>{fmt(powerPrediction?.value??point?.predictions.pv_day?.value)}</dd></div>
        {intraday && <div><dt>较日前变化</dt><dd>{signed(power?.correction)}</dd></div>}
        <div><dt>已到实际</dt><dd>{actualText('power')}</dd></div>
        {intraday && rawCorrection !== null && rawCorrection !== undefined && power?.correction !== null && rawCorrection !== power?.correction && <div><dt>模型原始修正</dt><dd>{signed(rawCorrection)}</dd></div>}
      </dl></section>
      <section className="energy-slot-metric" aria-label="所选时段价格"><header><h3>电价</h3><span>美元/MWh</span></header><dl>
        {intraday && <div><dt>日前基线</dt><dd>{fmt(price?.baseline)}</dd></div>}
        <div className="energy-slot-current"><dt>{intraday ? pricePrediction?'模型加回参考':'沿用日前价格' : '日前预测'}</dt><dd>{fmt(pricePrediction?.value??point?.predictions.price_day?.value)}</dd></div>
        {intraday && <><div><dt>较日前变化</dt><dd>{signed(price?.correction)}</dd></div><div><dt>预测价差</dt><dd>{signed(pricePrediction?.correction)}</dd></div></>}
        <div><dt>已到实际</dt><dd>{actualText('price')}</dd></div>
      </dl></section>
    </div>
    <section className="energy-slot-risk" aria-label="本时段风险判断">{error ? <p role="alert">{error}</p> : loading ? <p role="status">正在核对风险…</p> : names.length ? <><span><TriangleAlert size={14}/>{names[0]}</span>{names.length > 1 && <small>另{names.length - 1}项</small>}</> : <span className="energy-muted">暂无风险记录</span>}</section>
    <footer className="energy-detail-actions"><button aria-label={inputRecordName(kind) + '与来源'} data-detail-entry="inputs" onClick={openInputs}>{inputRecordName(kind)}</button>{openRisk && (current.length > 0 || error) && <button onClick={openRisk}>核对风险{current.length ? ' · ' + current.length + '项' : ''}</button>}</footer>
    {children}
  </aside>;
}
