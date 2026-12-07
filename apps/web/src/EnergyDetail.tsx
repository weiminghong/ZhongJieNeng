import {useEffect, useRef, useState} from 'react';
import {TriangleAlert} from 'lucide-react';
import {fmt} from './api';
import EnergyInputDialog, {type InputSelection} from './EnergyInputDialog';
import EnergySelectedMetrics from './EnergySelectedMetrics';
import EnergyPointWarnings from './EnergyPointWarnings';
import EnergyForecastRiskPanel from './EnergyForecastRiskPanel';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module} from './energyTypes';
import {numberValue} from './energyLinkedPresentation';
import {forecastReading, forecastUnit} from './energyForecastPresentation';
import {marketLocalLabel} from './energyTimePresentation';
import {isHistoricalRecord} from './energyRecordScope';
import {inputRecordName, type InputRecordKind} from './energyInputPresentation';

export const numeric = numberValue;
export const marketTime = marketLocalLabel;
export const moduleName: Record<Module, string> = {pv_day: '日前功率', pv_update: '日内功率修正', price_day: '日前价格', price_update: '日内价差修正'};
export function Pages({page, pages, set, total}: {page: number; pages: number; set: (page: number) => void; total: number}) {
  return <nav className="energy-pages" aria-label="明细翻页"><button disabled={!page} onClick={() => set(page - 1)}>上一页</button><span aria-live="polite" aria-atomic="true">第 {page + 1} / {pages} 页 · 共 {total} 项</span><button disabled={page + 1 >= pages} onClick={() => set(page + 1)}>下一页</button></nav>;
}

type Props = {
  ctx: EContext; start: string; module: Module; measure?: 'level' | 'spread'; linked?: boolean; compact?: boolean;
  initialTab?: 'point' | 'inputs'; openRaw?: (group?: string) => void; openRelated?: () => void; recordKind?: InputRecordKind; roundLabel?: string;
  openRisk?: () => void; closeRisk?: () => void; openPlan?: () => void; choose?: (start:string) => void; initialRiskOpen?: boolean; warnings?: AdoptedWarning[]; riskFocus?: number; riskLoading?: boolean; riskError?: string;
};

export default function EnergyDetail({ctx, start, module, measure, linked = false, compact = false, initialTab = 'point', openRaw, openRelated, openRisk, closeRisk, openPlan, choose, initialRiskOpen = false, riskFocus = 0, recordKind, roundLabel, warnings = [], riskLoading = false, riskError = ''}: Props) {
  const historical=isHistoricalRecord(ctx);
  const [riskOpen, setRiskOpen] = useState(initialRiskOpen);
  const previousFocus = useRef(riskFocus);
  const riskScope = [ctx.source_id, ctx.day, module, ctx.bundle_id || '', ctx.simulation?.id || '', ctx.simulation?.round || ''].join('|');
  useEffect(() => {setRiskOpen(initialRiskOpen); previousFocus.current = riskFocus;}, [riskScope]);
  useEffect(() => {if (initialRiskOpen || previousFocus.current !== riskFocus) {previousFocus.current = riskFocus; setRiskOpen(true);}}, [initialRiskOpen, riskFocus]);
  const scope = ctx as EContext & {simulation?: {id?: string}; simulation_id?: string};
  const kind = recordKind ?? (scope.simulation?.id ? 'current' : 'history');
  const capture = (): InputSelection => {
    return {sourceId: ctx.source_id, module, start, runId: ctx.coverage.find(item => item.key === module)?.run_id ?? null, simulationId: scope.simulation_id || scope.simulation?.id, bundleId: ctx.bundle_id, recordKind: kind, roundLabel};
  };
  const [inputSelection, setInputSelection] = useState<InputSelection | null>(() => initialTab === 'inputs' ? capture() : null);
  const point = ctx.points.find(item => item.start === start), prediction = point?.predictions[module];
  const spread = module === 'price_update' && (measure??'spread') === 'spread', power = module.startsWith('pv'), intraday = module.endsWith('update');
  const values = point ? forecastReading(point, module) : null;
  const value = spread ? prediction?.correction : prediction?.value, unit = forecastUnit(module);
  const actual = point?.actual_visible ? power ? point.pv_comparison : numberValue(point.observation_values?.[spread ? 'rt_minus_da_lmp' : module === 'price_day' ? 'dam_lmp' : 'rt_lmp']) : null;
  const currentWarnings = (historical?[]:warnings).filter(warning => warning.start === start && warning.state !== 'missing');
  const otherModule:Module = power ? intraday?'price_update':'price_day' : intraday?'pv_update':'pv_day';
  const other = point?.predictions[otherModule]?.value ?? null;
  const otherName = power ? intraday?'原模型实时价格参考':'同点日前电价预测' : intraday?'同点修正后出力':'同点日前出力预测';
  const end = point ? (point.end.slice(0,10)!==point.start.slice(0,10)?'次日':'')+point.end.slice(11,16) : '—';
  if (linked) return riskOpen && !historical
    ? <EnergyForecastRiskPanel ctx={ctx} start={start} module={module} warnings={warnings} loading={riskLoading} error={riskError} choose={choose} close={() => {setRiskOpen(false);closeRisk?.();}} openPlan={openPlan}/>
    : <EnergySelectedMetrics ctx={ctx} start={start} module={module} kind={kind} warnings={warnings} loading={riskLoading} error={riskError} openInputs={()=>{}} openRisk={historical ? undefined : () => {setRiskOpen(true);openRisk?.();}}/>;
  return <aside className={'energy-detail energy-detail-stack' + (linked ? ' energy-detail-linked' : '')} aria-label="选中小时详情">
    <header className="energy-detail-heading"><h2>{start.slice(11,16)}—{end} <small>UTC</small></h2><p className="energy-detail-local-time">市场当地 {marketTime(start)}</p></header>
    <section className="energy-point-result" aria-label="预测与实际对照"><dl className="energy-detail-hero"><div><dt>{spread?'预测价差':intraday?'修正后预测':'日前预测'}</dt><dd className="energy-model-value">{fmt(value)}</dd><small>{unit}</small></div><div><dt>{historical?'实际观测':'已揭示实绩'}</dt><dd>{fmt(actual)}</dd><small>{actual===null?point?.actual_visible?'资料缺失':'尚未揭示':unit}</small></div></dl></section>
    {linked && intraday && !spread && <dl className="energy-forecast-equation"><div><dt>日前基线</dt><dd>{fmt(values?.baseline)} {unit}</dd></div><div><dt>模型修正量</dt><dd>{values?.correction!==null&&values?.correction!==undefined&&values.correction>0?'+':''}{fmt(values?.correction)} {unit}</dd></div></dl>}
    {linked && spread && <dl className="energy-forecast-equation"><div><dt>原模型日前价</dt><dd>{fmt(point?.predictions.price_day?.value)} 美元/MWh</dd></div><div><dt>原模型加回参考</dt><dd>{fmt(prediction?.value)} 美元/MWh</dd></div></dl>}
    {linked && !historical && <section className="energy-detail-judgement" aria-label="本时段风险判断"><h3>本时段关注</h3>{riskError?<p role="alert">{riskError}</p>:riskLoading?<p role="status">正在核对风险…</p>:currentWarnings.length?currentWarnings.slice(0,compact?1:2).map(warning=><div key={warning.key}><strong><TriangleAlert size={14}/>{warning.name}</strong><p>{compact?"当前条件已触发，请核对本时段采用值；完整依据与处理在风险核对中查看。":warning.text}</p></div>):<p className="energy-muted">当前时段没有已记录的触发条件，资料资格与缺项仍需核对。</p>}{currentWarnings.length>(compact?1:2)&&<p className="energy-muted">另有 {currentWarnings.length-(compact?1:2)} 项，完整条件在风险核对中查看。</p>}{openRisk&&<button className="energy-text-button" onClick={openRisk}>查看风险依据与处理</button>}</section>}
    {!linked && !historical && <EnergyPointWarnings concise warnings={currentWarnings} loading={riskLoading} error={riskError} open={openRisk}/>}
    {historical&&<p className="energy-historical-point-note">历史同点偏差 {value!==null&&value!==undefined&&actual!==null?fmt(value-actual)+' '+unit:'缺少共同样本'}</p>}
    {linked && <section className="energy-detail-related-value" aria-label="同点量价参考"><span>{otherName}</span><strong>{fmt(other)} <small>{power?'美元/MWh':'MW'}</small></strong></section>}
    <div className="energy-detail-actions"><button aria-label={inputRecordName(kind)+'与来源'} data-detail-entry="inputs" onClick={()=>setInputSelection(capture())}>{inputRecordName(kind)}</button>{!linked&&openRelated&&<button onClick={openRelated}>关联基础数据</button>}{openRaw&&!linked&&<button className="energy-text-button" onClick={()=>openRaw(power?'光伏与风电':'市场价格')}>查看原始记录</button>}</div>
    {inputSelection&&<EnergyInputDialog selection={inputSelection} close={()=>setInputSelection(null)}/>}
  </aside>;
}
