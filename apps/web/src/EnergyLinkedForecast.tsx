import {useEffect, useState} from 'react';
import {EnergyLine, type Line} from './EnergyCharts';
import type {EContext, Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {warningMarkers} from './energyWarnings';
import {forecastReading} from './energyForecastPresentation';
import {linkedValues, type LinkedMeasure} from './energyLinkedPresentation';
import {currentRecordWarnings,isHistoricalRecord} from './energyRecordScope';
import './styles/energy-linked-workspace.css';
import EnergyErrorAnalysis from './EnergyErrorAnalysis';

type Props = {ctx: EContext; module: Module; selected: string; choose: (start: string) => void; onWarning?:(start:string)=>void; warnings?: AdoptedWarning[]; priceMeasure?:'level'|'spread'; onPriceViewChange?:(view:'level'|'spread')=>void};

export function linkedForecastLines(ctx:EContext,intraday:boolean,quantity:LinkedMeasure):Line[]{
 const historical=isHistoricalRecord(ctx),power=quantity==='power',spread=quantity==='spread';
 const rows=ctx.points.map(point=>{const v=intraday?linkedValues(point,quantity):(()=>{const x=forecastReading(point,power?'pv_day':'price_day');return {baseline:x.current,updated:null,correction:null,actual:x.actual};})();return ctx.simulation&&(power||intraday)&&Date.parse(point.end)>Date.parse(ctx.cutoff)?{...v,actual:null}:v;});
 const lines:Line[]=[
  ...(!spread?[{name:intraday?'日前基线':ctx.day_ahead_baseline?'固定日前预测':'日前预测',style:intraday?'reference' as const:'model' as const,tone:intraday?undefined:power?'power' as const:'price' as const,values:rows.map(r=>r.baseline)}]:[]),
  ...(intraday?[{name:spread?'预测价差':historical?power?'历史日内修订':'历史实时价格参考':power?'修正后预测':'实时价格预测',style:'model' as const,tone:spread?'spread' as const:'update' as const,values:rows.map(r=>r.updated)}]:[]),
  ...(intraday&&!power&&!spread?[{name:'日前出清价',style:'reference' as const,tone:'price' as const,values:ctx.points.map(p=>forecastReading(p,'price_day').actual)}]:[]),
  ...(!rows.some(r=>r.baseline!==null)&&!spread&&ctx.display_reference?[{name:'上轮已计算基线（仅参考）',style:'reference' as const,values:ctx.points.map(p=>p.reference_predictions?.[power?'pv_day':'price_day']??null)}]:[]),
  {name:spread?'实际价差':power?'实际出力':intraday?'实时实际价':'日前出清价',style:'actual' as const,values:rows.map(r=>r.actual)},
 ];
 return lines.filter(line=>line.values.some(v=>typeof v==='number'&&Number.isFinite(v)));
}

export default function EnergyLinkedForecast({ctx, module, selected, choose, onWarning, warnings:providedWarnings = [], priceMeasure, onPriceViewChange}: Props) {
  const warnings=currentRecordWarnings(ctx,providedWarnings);
  const intraday = module.endsWith('update');
  const [errorView,setErrorView]=useState(false);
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
  const missing=(target:Module)=><div className="energy-linked-missing" role="status"><h3>{target.startsWith('pv')?'出力':'价格'}暂无可绘制结果</h3></div>;

  return <section className="energy-linked-workspace energy-dual-forecast energy-direct-forecast energy-core-forecast" aria-label="量价联动工作区" data-primary={module.startsWith('pv')?'power':'price'}>
    <div className="energy-meeting-forecast">
    <nav className="energy-tabs" aria-label="预测曲线与误差分析"><button aria-current={!errorView?'page':undefined} onClick={()=>setErrorView(false)}>预测曲线</button><button aria-current={errorView?'page':undefined} onClick={()=>setErrorView(true)}>误差分析</button></nav>
    {errorView?<><p className="energy-error-explanation">{ctx.day} · 实绩截至 {ctx.cutoff.slice(0,16).replace('T',' ')} UTC。按当前显示版本与已揭示实绩配对，历史统计用于事后研究。</p><div className="energy-linked-charts">{(['power',priceView] as LinkedMeasure[]).map(quantity=><EnergyErrorAnalysis key={quantity} name={quantity==='power'?'光伏出力':quantity==='spread'?'实时减日前价差':'电价'} unit={quantity==='power'?'MW':'美元/MWh'} baseline={intraday&&quantity!=='spread'} rows={ctx.points.map(point=>{const row=reading(point,quantity);const revealed=!ctx.simulation||(!(quantity==='power'||intraday)||Date.parse(point.end)<=Date.parse(ctx.cutoff));return {predicted:intraday?row.updated:row.baseline,actual:revealed?row.actual:null,baseline:intraday&&quantity!=='spread'?row.baseline:null};})} labels={labels} selected={selected.slice(11,16)} choose={index=>ctx.points[index]&&choose(ctx.points[index].start)}/>)}</div></>:<div className="energy-linked-charts">
      <section className="energy-linked-chart" aria-label="功率联动图">
        <header><div><span className="business-chart-role">{module.startsWith('pv')?'当前任务':'量价对照'}</span><h2>{intraday?'光伏出力与日内修正':'光伏出力'}</h2></div><span>MW</span></header>
        {ctx.simulation&&!hasValues(series('power'))?missing(intraday?'pv_update':'pv_day'):<EnergyLine label="光伏出力预测与已到实际" height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="MW" lines={series('power')}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} onWarning={onWarning ? index => ctx.points[index] && onWarning(ctx.points[index].start) : undefined}
          warnings={warningMarkers(markers, warnings, 'pv', index => {const row = reading(ctx.points[index], 'power'); return intraday ? row.updated : row.baseline;})}/>}
      </section>
      <section className="energy-linked-chart" aria-label="价格联动图">
        <header><div><span className="business-chart-role">{module.startsWith('price')?'当前任务':'量价对照'}</span><h2>{priceView === 'spread' ? '日前—实时价差' : '电价'}</h2></div>{intraday&&<nav className="energy-linked-price-view" aria-label="价格图内容">{(['price','spread'] as const).map(next=><button key={next} aria-pressed={priceView===next} onClick={()=>{setPriceView(next);onPriceViewChange?.(next==='spread'?'spread':'level');}}>{next==='price'?'价格':'价差'}</button>)}</nav>}<span>美元/MWh</span></header>
        {ctx.simulation&&!hasValues(series(priceView))?missing(intraday?'price_update':'price_day'):<EnergyLine label={priceView === 'spread' ? '预测价差与已到实际' : '电价预测与已到实际'} height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="美元/MWh" lines={series(priceView)}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} onWarning={onWarning ? index => ctx.points[index] && onWarning(ctx.points[index].start) : undefined}
          warnings={warningMarkers(markers, warnings, 'price', index => {const row = reading(ctx.points[index], priceView); return intraday ? row.updated : row.baseline;})}/>}
      </section>
    </div>}
    </div>

  </section>;
}

