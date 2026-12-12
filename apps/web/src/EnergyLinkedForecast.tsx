import ChartZoom,{ChartGroup} from './ChartZoom';
import {ChevronLeft,ChevronRight} from 'lucide-react';
import {useEffect, useState} from 'react';
import {EnergyLine, type Line} from './EnergyCharts';
import type {EContext, Module} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {warningMarkers} from './energyWarnings';
import {forecastReading} from './energyForecastPresentation';
import {forecastErrorRows,forecastErrorTarget} from './energyForecastErrors';
import {linkedValues, type LinkedMeasure} from './energyLinkedPresentation';
import {currentRecordWarnings,isHistoricalRecord} from './energyRecordScope';
import './styles/energy-linked-workspace.css';
import EnergyTaskStatus from './EnergyTaskStatus';
import EnergyForecastReadings from './EnergyForecastReadings';
import {chartViews,chartViewKey,comparisonPair,savedChartView,type ChartView} from './energyChartDisplay';
import EnergyErrorAnalysis from './EnergyErrorAnalysis';

type Props = {overview?:boolean;individual?:boolean; ctx: EContext; module: Module; selected: string; choose: (start: string) => void; warnings?: AdoptedWarning[]; priceMeasure?:'level'|'spread'; onPriceViewChange?:(view:'level'|'spread')=>void};

export function linkedForecastLines(ctx:EContext,intraday:boolean,quantity:LinkedMeasure):Line[]{
 const historical=isHistoricalRecord(ctx),power=quantity==='power',spread=quantity==='spread';
 const errorRows=forecastErrorRows(ctx,forecastErrorTarget(intraday?'pv_update':'pv_day',quantity));
 const rows=ctx.points.map((point,index)=>{const v=intraday?linkedValues(point,quantity):(()=>{const x=forecastReading(point,power?'pv_day':'price_day');return {baseline:x.current,updated:null,correction:null,actual:x.actual};})();return {...v,actual:errorRows[index].actual};});
 const lines:Line[]=[
  ...(!spread?[{name:intraday?'日前基线':ctx.day_ahead_baseline?.current_model_inference?'本轮日前预测':ctx.day_ahead_baseline?'固定日前预测':'日前预测',style:intraday?'reference' as const:'model' as const,tone:intraday?undefined:power?'power' as const:'price' as const,values:rows.map(r=>r.baseline)}]:[]),
  ...(intraday?[{name:spread?'预测价差':historical?power?'历史日内修订':'历史实时价格参考':power?'修正后预测':'实时价格预测',style:'model' as const,tone:spread?'spread' as const:'update' as const,values:rows.map(r=>r.updated)}]:[]),
  ...(intraday&&!power&&!spread?[{name:'日前出清价',style:'reference' as const,tone:'price' as const,values:ctx.points.map(p=>forecastReading(p,'price_day').actual)}]:[]),
  ...(!rows.some(r=>r.baseline!==null)&&!spread&&ctx.display_reference?[{name:'上轮已计算基线（仅参考）',style:'reference' as const,values:ctx.points.map(p=>p.reference_predictions?.[power?'pv_day':'price_day']??null)}]:[]),
  {name:spread?'实际价差':power?'实际出力':intraday?'实时实际价':'日前出清价',style:'actual' as const,values:rows.map(r=>r.actual)},
 ];
 return lines.filter(line=>line.values.some(v=>typeof v==='number'&&Number.isFinite(v)));
}

export default function EnergyLinkedForecast({overview=false,individual=false, ctx, module, selected, choose, warnings:providedWarnings = [], priceMeasure, onPriceViewChange}: Props) {
  const warnings=currentRecordWarnings(ctx,providedWarnings);
  const intraday = module.endsWith('update');
  const [compare,setCompare]=useState(false);
  const [errorView,setErrorView]=useState(false);
  const [style,setStyle]=useState(savedChartView);
  const alternative=style==='tracks'||style==='heat'||style==='distance';
  const picker=<select className="energy-view-picker" aria-label="图表样式" value={style} onChange={e=>{
    const next=e.currentTarget.value as ChartView;setStyle(next);
    try{sessionStorage.setItem(chartViewKey,next);}catch{/* Selection still works for this screen. */}
  }}>{chartViews.map(([key,name])=><option value={key} key={key}>{name}</option>)}</select>;
  const single=individual&&!compare&&!errorView;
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

  const powerSeries=series('power'),priceSeries=series(priceView);
  const visibleLines=overview?[...powerSeries,...priceSeries]:[];
  const hasMovement=style==='night'&&(comparisonPair(powerSeries,intraday,false)||comparisonPair(priceSeries,intraday,priceView==='spread'));
  const index=ctx.points.findIndex(p=>p.start===selected);
  const renderPlots=(large:boolean):React.ReactElement=>{
   const expand=!large&&<ChartZoom label={errorView?'误差分析图':single?'预测走势':'量价走势'} render={()=>renderPlots(true)}/>;
  return <section className="energy-linked-workspace energy-dual-forecast energy-direct-forecast energy-core-forecast" aria-label="量价联动工作区" data-graph-view={errorView?'errors':style} data-primary={module.startsWith('pv')?'power':'price'}>
    {large&&<div className="plot-zoom-time">
     <span>{ctx.day} · UTC</span>
     <div>
      <button type="button" aria-label="上一时段" disabled={index<=0} onClick={()=>choose(ctx.points[index-1].start)}><ChevronLeft size={17}/></button>
      <strong>{labels[index]||'—'}{index>=0?'–'+(ctx.points[index].end.slice(11,16)==='00:00'?'24:00':ctx.points[index].end.slice(11,16)):''}</strong>
      <button type="button" aria-label="下一时段" disabled={index<0||index+1>=ctx.points.length} onClick={()=>choose(ctx.points[index+1].start)}><ChevronRight size={17}/></button>
     </div>
    </div>}
    <div className="energy-meeting-forecast">
    {overview?<header className="overview-plot-heading">
      {!large&&<h2>{errorView?'误差分析':'量价走势'}</h2>}
      {!errorView&&!alternative&&<div className="overview-legend" aria-label="量价图例">
       {visibleLines.some(l=>l.name==='日前基线')&&<span data-curve="reference">日前基线</span>}
       {visibleLines.some(l=>l.style==='model')&&<span data-curve="model">{intraday?'日内修订':'日前预测'}</span>}
       {visibleLines.some(l=>l.style==='actual')&&<span data-curve="actual">已揭示实际</span>}
       {visibleLines.some(l=>l.name==='日前出清价'&&l.style==='reference')&&<span data-curve="clearing">日前出清价</span>}
       {hasMovement&&<><span data-curve="rise">{intraday?'上调':'实绩偏高'}</span><span data-curve="fall">{intraday?'下调':'实绩偏低'}</span></>}
       {visibleLines.some(l=>l.name.includes('上轮'))&&<span data-curve="reference">上轮参考</span>}
      </div>}
      {!errorView&&picker}
      <button type="button" className="overview-link" onClick={()=>setErrorView(v=>!v)}>{errorView?'预测曲线':'误差分析'}</button>{expand}
     </header>:<nav className="energy-tabs" aria-label="预测曲线与误差分析"><button aria-current={!errorView&&!compare?'page':undefined} onClick={()=>{setCompare(false);setErrorView(false);}}>预测曲线</button>{individual&&<button aria-current={compare&&!errorView?'page':undefined} onClick={()=>{setCompare(true);setErrorView(false);}}>双图对照</button>}<button aria-current={errorView?'page':undefined} onClick={()=>setErrorView(true)}>误差分析</button>{!errorView&&picker}{individual&&!large&&<EnergyTaskStatus ctx={ctx} module={module}/>}{expand}</nav>}
    <ChartGroup>{errorView?<><div className="energy-linked-charts">{(['power',priceView] as LinkedMeasure[]).map(quantity=><EnergyErrorAnalysis key={quantity} name={quantity==='power'?'光伏出力':quantity==='spread'?'实时减日前价差':'电价'} unit={quantity==='power'?'MW':'美元/MWh'} baseline={intraday&&quantity!=='spread'} rows={forecastErrorRows(ctx,forecastErrorTarget(module,quantity))} labels={labels} selected={selected.slice(11,16)} choose={index=>ctx.points[index]&&choose(ctx.points[index].start)}/>)}</div></>:<div className="energy-linked-charts" data-single={single}>
      {(!single||module.startsWith('pv'))&&<section className="energy-linked-chart" aria-label="功率联动图">
        <header><div><h2>{intraday&&!overview?'光伏出力与日内修正':'光伏出力'}</h2></div><span>MW</span></header>
        {ctx.simulation&&!hasValues(powerSeries)?missing(intraday?'pv_update':'pv_day'):<EnergyLine key={style} view={style} intraday={intraday} overview={overview?'top':undefined} label="光伏出力预测与已到实际" height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="MW" lines={powerSeries}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} warningScope={ctx.context_key}
          warnings={warningMarkers(markers, warnings, 'pv', index => {const row = reading(ctx.points[index], 'power'); return intraday ? row.updated : row.baseline;})}/>}
      </section>}
      {(!single||module.startsWith('price'))&&<section className="energy-linked-chart" aria-label="价格联动图">
        <header><div><h2>{priceView === 'spread' ? '日前—实时价差' : '电价'}</h2></div>{intraday&&<nav className="energy-linked-price-view" aria-label="价格图内容">{(['price','spread'] as const).map(next=><button key={next} aria-pressed={priceView===next} onClick={()=>{setPriceView(next);onPriceViewChange?.(next==='spread'?'spread':'level');}}>{next==='price'?'价格':'价差'}</button>)}</nav>}<span>美元/MWh</span></header>
        {ctx.simulation&&!hasValues(priceSeries)?missing(intraday?'price_update':'price_day'):<EnergyLine key={style+priceView} view={style} intraday={intraday} spread={priceView==='spread'} overview={overview?'bottom':undefined} signedBars={single&&priceView==='spread'} label={priceView === 'spread' ? '预测价差与已到实际' : '电价预测与已到实际'} height={190} labels={labels} selected={selected.slice(11, 16)} cutoff={cutoff} unit="美元/MWh" lines={priceSeries}
          onPoint={index => ctx.points[index] && choose(ctx.points[index].start)} warningScope={ctx.context_key}
          warnings={warningMarkers(markers, warnings, 'price', index => {const row = reading(ctx.points[index], priceView); return intraday ? row.updated : row.baseline;})}/>}
      </section>}
      {single&&!large&&<EnergyForecastReadings key={ctx.source_id+ctx.day+module+priceView} ctx={ctx} selected={selected} choose={choose}
        unit={module.startsWith('pv')?'MW':'美元/MWh'} lines={module.startsWith('pv')?powerSeries:priceSeries}/>}
    </div>}</ChartGroup>
    </div>
  </section>;
  };
  return renderPlots(false);
}

