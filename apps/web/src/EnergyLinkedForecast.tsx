import {useEffect, useState} from 'react';
import {EnergyLine, type Line} from './EnergyCharts';
import type {EContext, Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {warningMarkers} from './energyWarnings';
import {forecastReading} from './energyForecastPresentation';
import {linkedValues, type LinkedMeasure} from './energyLinkedPresentation';
import {currentRecordWarnings,isHistoricalRecord} from './energyRecordScope';
import './styles/energy-linked-workspace.css';

type Props = {ctx: EContext; module: Module; selected: string; choose: (start: string) => void; onWarning?:(start:string)=>void; warnings?: AdoptedWarning[]; priceMeasure?:'level'|'spread'; onPriceViewChange?:(view:'level'|'spread')=>void};

export function linkedForecastLines(ctx:EContext,intraday:boolean,quantity:LinkedMeasure):Line[]{
 const historical=isHistoricalRecord(ctx),power=quantity==='power',spread=quantity==='spread';
 const rows=ctx.points.map(point=>{if(intraday)return linkedValues(point,quantity);const v=forecastReading(point,power?'pv_day':'price_day');return {baseline:v.current,updated:null,correction:null,actual:v.actual};});
 return [
  ...(!spread?[{name:intraday?'日前基线':ctx.day_ahead_baseline?'固定日前预测':'日前预测',style:intraday?'reference' as const:'model' as const,tone:intraday?undefined:power?'power' as const:'price' as const,values:rows.map(r=>r.baseline)}]:[]),
  ...(intraday?[{name:spread?'预测价差':historical?power?'历史日内修订':'历史实时价格参考':power?'修正后预测（未更新处沿用日前）':'实时价格参考（未更新处沿用日前）',style:'model' as const,tone:spread?'spread' as const:'update' as const,values:rows.map(r=>r.updated??(historical||spread?null:r.baseline))}]:[]),
  ...(intraday&&!power&&!spread?[{name:'日前出清价',style:'reference' as const,tone:'price' as const,values:ctx.points.map(p=>forecastReading(p,'price_day').actual)}]:[]),
  ...(!rows.some(r=>r.baseline!==null)&&!spread&&ctx.display_reference?[{name:'上轮已计算基线（仅参考）',style:'reference' as const,values:ctx.points.map(p=>p.reference_predictions?.[power?'pv_day':'price_day']??null)}]:[]),
  {name:spread?'实际价差':power?'实际出力':intraday?'实时实际价':'日前出清价',style:'actual' as const,values:rows.map(r=>r.actual)},
 ];
}

export default function EnergyLinkedForecast({ctx, module, selected, choose, onWarning, warnings:providedWarnings = [], priceMeasure, onPriceViewChange}: Props) {
  const warnings=currentRecordWarnings(ctx,providedWarnings);
  const intraday = module.endsWith('update');
  const [priceView, setPriceView] = useState<'price' | 'spread'>(() => module === 'price_update' ? 'spread' : 'price');
  useEffect(() => {setPriceView(module === 'price_update' ? 'spread' : 'price');}, [module]);
  useEffect(()=>{if(priceMeasure!==undefined)setPriceView(priceMeasure==='spread'?'spread':'price');},[priceMeasure,module]);
  const reading = (point: EContext['points'][number], quantity: LinkedMeasure) => {
    if (intraday) return linkedValues(point, quantity);
    const value = forecastReading(point, quantity === 'power' ? 'pv_day' : 'price_day');
    return {baseline: value.current, updated: null, correction: null, actual: value.actual};
  };
  const series = (quantity: LinkedMeasure): Line[] => linkedForecastLines(ctx,intraday,quantity);
  const labels = ctx.points.map(point => point.hour);
  const markers = ctx.points.map(point => ({start: point.start, pv: point.predictions[intraday ? 'pv_update' : 'pv_day']?.value ?? null, price: point.predictions[intraday ? 'price_update' : 'price_day']?.value ?? null}));
  const cutoff = ctx.cutoff.slice(0, 10) === ctx.day ? ctx.cutoff.slice(11, 16) : undefined;
  const hasValues=(lines:Line[])=>lines.some(line=>line.values.some(value=>value!==null&&value!==undefined&&Number.isFinite(value)));
  const missing=(target:Module)=><div className="energy-linked-missing" role="status"><h3>本轮{target.startsWith('pv')?'出力':'价格'}预测尚未生成</h3><p>{ctx.coverage.find(c=>c.key===target)?.reason||'模型和输入条件尚未齐备。'}</p><span>原D日保存曲线未作为本轮预测；可在风险与偏差、模型执行中核对具体缺项。</span></div>;

  return <section className="energy-linked-workspace energy-dual-forecast energy-direct-forecast energy-core-forecast" aria-label="量价联动工作区">
    <div className="energy-linked-charts">{ctx.history_view&&<p className="energy-reference-loading" role="status">历史回看：使用已保存预测和修订，实绩按所选观察范围显示。</p>}{ctx.day_ahead_baseline&&<p className="energy-reference-loading" role="status">{ctx.day_ahead_baseline.name}。基线不随日内时点重算，实绩按到达时点增加。</p>}{module==='price_update'&&<p className="energy-reference-loading">{isHistoricalRecord(ctx)?'历史价差对照':'日内滚动价差'}：实时价 − 日前价。预测与实际分别保存。</p>}{ctx.display_reference&&<p className="energy-reference-loading" role="status">{ctx.display_reference.name}。灰线不计入本轮预测完成数。</p>}
      <section className="energy-linked-chart" aria-label="功率联动图">
        <header><h2>光伏出力</h2><span>MW</span></header>
        {ctx.simulation&&!hasValues(series('power'))?missing(intraday?'pv_update':'pv_day'):<EnergyLine label="光伏出力预测与已到实际" height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="MW" lines={series('power')}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} onWarning={onWarning ? index => ctx.points[index] && onWarning(ctx.points[index].start) : undefined}
          warnings={warningMarkers(markers, warnings, 'pv', index => {const row = reading(ctx.points[index], 'power'); return intraday ? row.updated : row.baseline;})}/>}
      </section>
      <section className="energy-linked-chart" aria-label="价格联动图">
        <header><h2>{priceView === 'spread' ? '日前—实时价差' : '电价'}</h2>{intraday&&<nav className="energy-linked-price-view" aria-label="价格图内容">{(['price','spread'] as const).map(next=><button key={next} aria-pressed={priceView===next} onClick={()=>{setPriceView(next);onPriceViewChange?.(next==='spread'?'spread':'level');}}>{next==='price'?'价格':'价差'}</button>)}</nav>}<span>美元/MWh</span></header>
        {ctx.simulation&&!hasValues(series(priceView))?missing(intraday?'price_update':'price_day'):<EnergyLine label={priceView === 'spread' ? '预测价差与已到实际' : '电价预测与已到实际'} height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="美元/MWh" lines={series(priceView)}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} onWarning={onWarning ? index => ctx.points[index] && onWarning(ctx.points[index].start) : undefined}
          warnings={warningMarkers(markers, warnings, 'price', index => {const row = reading(ctx.points[index], priceView); return intraday ? row.updated : row.baseline;})}/>}
      </section>
    </div>

  </section>;
}
