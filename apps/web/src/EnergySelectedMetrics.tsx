import type {ReactNode} from 'react';
import {TriangleAlert} from 'lucide-react';
import {fmt} from './api';
import type {EContext, Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {linkedValues, numberValue} from './energyLinkedPresentation';
import type {InputRecordKind} from './energyInputPresentation';
import {actualAvailability,forecastTitle,forecastUnit} from './energyForecastPresentation';
import {forecastErrorSummary,forecastPointError,revealedActual} from './energyForecastErrors';
import './styles/energy-forecast-errors.css';
import {utcRange} from './energyTimePresentation';
import {currentRecordWarnings, isHistoricalRecord} from './energyRecordScope';
import {businessText} from './presentation';
import EnergyReplaySummary from './EnergyReplaySummary';

type Props = {ctx: EContext; start: string; module: Module; kind: InputRecordKind; warnings: AdoptedWarning[]; loading: boolean; error: string; openInputs: () => void; openRisk?: () => void; children?: ReactNode};
const intervalNumber=(v:number)=>v!==0&&(Math.abs(v)<.001||Math.abs(v)>=1e8)?v.toExponential(4):v.toLocaleString('zh-CN',{maximumSignificantDigits:5});
const signed = (value: number | null | undefined) => (value !== null && value !== undefined && value > 0 ? '+' : '') + fmt(value);

function Comparison({name, unit, baseline, value, change, actual, intraday, historical,retained=false,currentName,actualName='实际',interval}: {name: string; unit: string; baseline: number|null; value: number|null; change: number|null; actual: string; intraday: boolean; historical:boolean;retained?:boolean;currentName?:string;actualName?:string;interval?:{lower?:number|null;upper?:number|null;interval_kind?:string}|null}) {
  return <section className="energy-slot-metric" aria-label={'所选时段' + name}><header><h3>{name}</h3><span>{unit}</span></header>
    <table className="energy-slot-comparison"><thead><tr>{intraday && <th>日前</th>}<th>{currentName??(intraday ? retained?'沿用日前':historical?'历史修订':'日内预测' : '日前预测')}</th>{intraday && <th>修订幅度</th>}</tr></thead>
      <tbody><tr>{intraday && <td>{fmt(baseline)}</td>}<td className="energy-slot-adopted">{fmt(value)}</td>{intraday && <td>{signed(change)}</td>}</tr></tbody></table>
    <p className="energy-slot-actual"><span>{actualName}</span><strong>{actual}</strong></p>
    {typeof interval?.lower==='number'&&typeof interval?.upper==='number'&&<p className="energy-slot-actual"><span>{interval.interval_kind==='conditional_quantiles_10_90'?'模型10%—90%区间':'模型区间'}</span><strong>{intervalNumber(interval.lower)}—{intervalNumber(interval.upper)}</strong></p>}
  </section>;
}

export default function EnergySelectedMetrics({ctx, start, module, warnings, loading, error, openRisk, children}: Props) {
  const point = ctx.points.find(item => item.start === start);
  const intraday = module.endsWith('update'), historical = isHistoricalRecord(ctx);
  const power = point ? linkedValues(point, 'power') : null, price = point ? linkedValues(point, 'price') : null;
  const spread = point ? linkedValues(point, 'spread') : null;
  const powerPrediction = point?.predictions[intraday ? 'pv_update' : 'pv_day'];
  const pricePrediction = point?.predictions[intraday ? 'price_update' : 'price_day'];
  const actual = (quantity: 'power' | 'price') => point?revealedActual(ctx,point,quantity==='power'?'pv_day':intraday?'rt_price':'price_day'):null;
  const shownActual=(value:number|null,field:string)=>value===null?(point&&field!=='dam_lmp'&&(ctx.simulation||ctx.day_ahead_baseline?.wall_clock)&&Date.parse(point.end)>Date.parse(ctx.cutoff)?'本小时尚未结束':point&&actualAvailability(point,field)==='not_revealed'?'未到时点':'资料缺失'):fmt(value);
  const current = currentRecordWarnings(ctx, warnings).filter(item => (item.start === start || item.start === null) && item.transition !== 'resolved');
  const names = [...new Set(current.map(item => businessText(item.name)))];
  const rawCorrection = point?.predictions.pv_update?.correction;
  const dayClearing=point?revealedActual(ctx,point,'price_day'):null;
  const errorSummary=forecastErrorSummary(ctx,module),pointError=forecastPointError(ctx,module,start);
  const latestKnown=intraday&&!historical&&actual('price')===null?[...ctx.points].filter(p=>Date.parse(p.end)<=Date.parse(ctx.cutoff)&&p.actual_visible&&actualAvailability(p,'rt_lmp')==='available').sort((a,b)=>Date.parse(b.end)-Date.parse(a.end))[0]:undefined;

  return <aside className={'energy-detail energy-detail-linked energy-detail-concise' + (historical ? ' energy-historical-detail' : '')} aria-label="选中小时详情" data-record-kind={historical?'history':'simulation'}>
    <header className="energy-detail-heading"><h2>{point ? utcRange(point.start, point.end).slice(11) : '时段待核对'} <small>UTC</small></h2></header>
    <Comparison name="光伏出力" unit="MW" interval={powerPrediction} currentName={intraday?'修订预测':ctx.day_ahead_baseline?.current_model_inference?'本轮日前预测':ctx.day_ahead_baseline?'固定日前预测':undefined} actualName="实际出力" intraday={intraday} historical={historical} baseline={power?.baseline ?? null} value={powerPrediction?.value??null} change={power?.correction ?? null} actual={shownActual(actual('power'),'solar_actual_mw')}/>
    {!ctx.history_view&&!ctx.bundle_id&&(ctx.simulation?.wall_clock||ctx.day_ahead_baseline?.wall_clock)&&<EnergyReplaySummary ctx={ctx} layout="detail"/>}
    {intraday && rawCorrection !== null && rawCorrection !== undefined && power?.correction !== null && fmt(rawCorrection) !== fmt(power?.correction) && <p className="energy-slot-original-correction"><span>模型原始修正</span><strong>{signed(rawCorrection)} MW</strong></p>}
    <Comparison name="电价" unit="美元/MWh" interval={pricePrediction} actualName={intraday?'实时实际价':'日前出清价'} currentName={intraday?'实时价格参考':ctx.day_ahead_baseline?.current_model_inference?'本轮日前预测':ctx.day_ahead_baseline?'固定日前预测':undefined} intraday={intraday} historical={historical} baseline={price?.baseline ?? null} value={pricePrediction?.value??null} change={price?.correction ?? null} actual={shownActual(actual('price'),intraday?'rt_lmp':'dam_lmp')}/>
    {intraday&&<p className="energy-slot-actual"><span>日前出清价</span><strong>{shownActual(dayClearing,'dam_lmp')} <small>美元/MWh</small></strong></p>}
    {latestKnown&&<p className="energy-slot-actual"><span>最近实时价</span><strong>{fmt(numberValue(latestKnown.observation_values?.rt_lmp))} <small>{latestKnown.start.slice(11,16)}—{latestKnown.end.slice(11,16)} UTC</small></strong></p>}
    {intraday && <section className="energy-slot-spread" aria-label="所选时段价差"><table className="energy-slot-comparison"><thead><tr><th>预测价差</th><th>实际价差</th></tr></thead><tbody><tr><td>{signed(spread?.updated)}</td><td>{shownActual(point?revealedActual(ctx,point,'price_update'):null,'rt_minus_da_lmp')}</td></tr></tbody></table><small>美元/MWh</small></section>}
    <section className="energy-selected-error" aria-label="所选任务误差量化"><header><h3>{forecastTitle(module).replace(/预测$/,'' )}误差</h3><span>{forecastUnit(module)}</span></header><dl><div><dt>本点偏差</dt><dd>{pointError.error===null?pointError.pending:signed(pointError.error)}</dd></div><div><dt>绝对误差</dt><dd>{pointError.absoluteError===null?pointError.pending:fmt(pointError.absoluteError)}</dd></div><div><dt>当日平均偏差</dt><dd>{errorSummary.bias===null?errorSummary.pending:signed(errorSummary.bias)}</dd></div></dl></section>
    {!historical && <section className="energy-slot-risk" aria-label="本时段风险判断">{error ? <p role="alert">{businessText(error)}</p> : loading ? <p role="status">正在核对风险…</p> : names.length ? <><span><TriangleAlert size={14}/>{names[0]}</span>{names.length > 1 && <small>另{names.length - 1}项</small>}</> : null}</section>}
    {!historical && openRisk && (current.length > 0 || error) && <footer className="energy-detail-actions"><button onClick={openRisk}>查看风险{current.length ? ' · ' + current.length + '项' : ''}</button></footer>}
    {children}
  </aside>;
}
