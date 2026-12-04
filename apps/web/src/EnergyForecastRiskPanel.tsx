import {useEffect, useMemo, useState} from 'react';
import {ChevronLeft, ChevronRight, TriangleAlert, Info} from 'lucide-react';
import {fmt} from './api';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module} from './energyTypes';
import {businessText} from './presentation';
import {marketLocalLabel, utcRange} from './energyTimePresentation';
import {conditionAt, forecastRiskGroups} from './energyForecastRiskPresentation';
import './styles/energy-forecast-risk-panel.css';

type Props = {ctx:EContext; module:Module; start:string; warnings:AdoptedWarning[]; loading:boolean; error:string; choose?:(start:string)=>void; close:()=>void; openPlan?:()=>void};

export default function EnergyForecastRiskPanel({ctx, module, start, warnings, loading, error, choose, close, openPlan}:Props) {
  const groups = useMemo(() => forecastRiskGroups(ctx, warnings), [ctx, warnings]);
  const [chosen, setChosen] = useState(''), [page, setPage] = useState(0), [query, setQuery] = useState('');
  const point = ctx.points.find(item => item.start === start);
  const matches = groups.filter(group => !query || group.name.includes(query));
  const currentGroups = matches.filter(group => conditionAt(group, start));
  const shown = currentGroups.length ? currentGroups : matches;
  const selected = shown.find(group => group.key === chosen) || shown[0];
  const warning = conditionAt(selected, start);
  const pages = Math.max(1, Math.ceil(shown.length / 2)), currentPage = Math.min(page, pages - 1);
  const values = Object.entries(warning?.values || {}).filter(([, item]) => Number.isFinite(item.value));
  const [valuePage, setValuePage] = useState(0), valuePages = Math.max(1, Math.ceil(values.length / 4)), currentValuePage = Math.min(valuePage, valuePages - 1);
  const scope = [ctx.source_id, ctx.day, ctx.bundle_id || '', ctx.simulation?.id || '', ctx.simulation?.round || '', module].join('|');
  useEffect(() => {setChosen(''); setPage(0); setQuery(''); setValuePage(0);}, [scope]);
  useEffect(() => {setChosen(''); setPage(0); setValuePage(0);}, [start]);
  const pick = (key:string) => {setChosen(key); setValuePage(0);};
  const locate = () => {const index = selected?.indices[0]; if (index !== undefined && ctx.points[index]) choose?.(ctx.points[index].start);};

  return <aside className="energy-detail energy-detail-linked energy-detail-concise energy-forecast-risk-panel" aria-label="所选时段风险详情" aria-live="polite">
    <header className="energy-detail-heading"><button className="energy-risk-back" onClick={close}><ChevronLeft size={15}/>返回时段概况</button><h2>{point ? utcRange(point.start, point.end).slice(11) : '时段待核对'} <small>UTC</small></h2><p>{marketLocalLabel(start)}</p></header>
    {loading ? <p role="status">正在核对本轮风险…</p> : error ? <p className="energy-error" role="alert">{businessText(error)}</p> : <>
      {groups.length > 8 && <input className="energy-risk-search" type="search" value={query} aria-label="搜索风险条件" placeholder="搜索风险条件" onChange={event => {setQuery(event.target.value);setPage(0);setChosen('');}}/>}
      {shown.length > 1 && <nav className="energy-risk-choices" aria-label="风险条件">{shown.slice(currentPage * 2, currentPage * 2 + 2).map(group => <button key={group.key} aria-pressed={selected?.key === group.key} onClick={() => pick(group.key)}>{businessText(group.name)}</button>)}</nav>}
      {pages > 1 && <nav className="energy-risk-pager" aria-label="风险条件翻页"><button aria-label="上一组风险条件" disabled={!currentPage} onClick={() => {setPage(currentPage - 1);pick(shown[(currentPage - 1) * 2].key);}}><ChevronLeft size={16}/></button><span>{currentPage + 1} / {pages} · {shown.length}类</span><button aria-label="下一组风险条件" disabled={currentPage + 1 >= pages} onClick={() => {setPage(currentPage + 1);pick(shown[(currentPage + 1) * 2].key);}}><ChevronRight size={16}/></button></nav>}
      {selected ? <section className="energy-risk-condition" aria-label="当前风险条件"><h3>{selected.state === 'missing' ? <Info size={16}/> : <TriangleAlert size={16}/>} {businessText(selected.name)}</h3><span className={'energy-risk-state is-' + selected.state}>{selected.state === 'resolved' ? '经新版本核验，条件不再触发' : selected.state === 'missing' ? '资料缺项 · 待核对' : warning?.temporal === 'past_unresolved' ? '保留原条件记录' : '条件已触发 · 待核对'}</span>
        {warning ? <><p className="energy-risk-description">{businessText(warning.resolution || warning.text)}</p>{values.length > 0 && <><h4>{warning.evidence_current === false ? '原版本触发值' : '本时段条件值'}</h4><dl className="energy-risk-values">{values.slice(currentValuePage * 4, currentValuePage * 4 + 4).map(([name, item]) => <div key={name}><dt>{businessText(name)}</dt><dd>{fmt(item.value)} <small>{item.unit}</small></dd></div>)}</dl>{valuePages > 1 && <nav className="energy-risk-pager" aria-label="条件值翻页"><button disabled={!currentValuePage} onClick={() => setValuePage(currentValuePage - 1)}>上一页</button><span>{currentValuePage + 1} / {valuePages}</span><button disabled={currentValuePage + 1 >= valuePages} onClick={() => setValuePage(currentValuePage + 1)}>下一页</button></nav>}</>}{warning.clear_condition && <p className="energy-risk-clear">解除条件：{businessText(warning.clear_condition)}</p>}</> : <><p className="energy-risk-description">该条件不覆盖当前时段，定位后查看对应触发值。</p><button disabled={!choose} onClick={locate}>定位涉及的时段</button></>}
        <p className="energy-risk-coverage">覆盖：{selected.coverage}</p>
      </section> : <p className="energy-muted">当前时段没有已记录的触发条件，缺项状态仍按实际核对结果保留。</p>}
    </>}
    <footer className="energy-risk-footer">{openPlan && ctx.plans.length > 0 && <button onClick={openPlan}>在采用方案中记录处理</button>}<small>处理意见保留原条件；解除须由新版本数值重新核验。</small></footer>
  </aside>;
}
