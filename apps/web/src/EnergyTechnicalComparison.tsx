import {useEffect, useId, useState} from 'react';
import type {EChartsOption} from 'echarts';
import Chart, {baseOption, color} from './Chart';
import type {EPlan, EReview} from './energyTypes';
import './styles/energy-technical-comparison.css';

type DeltaPoint = {start:string; end:string; left:number; right:number; delta:number};
type MatchedPoint = Omit<DeltaPoint, 'delta'> & {actual:number; left_error:number; right_error:number; absolute_error_change:number};
export type TechnicalTarget = {
  unit:string; target:string; count:number; covered_points:number; expected:number;
  points:MatchedPoint[]; delta_points:DeltaPoint[]; excluded:{start:string; reason:string}[];
  left_mae:number|null; right_mae:number|null; mae_change:number|null;
  left_rmse:number|null; right_rmse:number|null;
  improved_count:number; degraded_count:number; unchanged_count:number; estimated_energy_delta_mwh:number|null;
};
export type EnergyTechnicalReport = {
  plan_id:string; review_id:string|null; observed_until:string|null; formal_revenue:false;
  candidates:{key:string; name:string}[];
  pairs:{key:string; left:string; right:string; direction:string; targets:{pv:TechnicalTarget; price:TechnicalTarget}}[];
};
export type EnergyTechnicalComparisonProps = {
  plan:EPlan & {research_comparison?:EnergyTechnicalReport|null};
  review?:(EReview & {research_comparison?:EnergyTechnicalReport|null})|null;
  selected:string; choose:(start:string)=>void;
};
type Row = {start:string; end:string; delta?:DeltaPoint; match?:MatchedPoint; reason?:string};
const finite = (value:unknown):value is number => typeof value === 'number' && Number.isFinite(value);
const number = (value:unknown) => finite(value) ? value.toLocaleString('zh-CN', {maximumFractionDigits:3}) : '—';
const signed = (value:unknown) => finite(value) ? `${value > 0 ? '+' : ''}${number(value)}` : '—';
const stamp = (value:string) => value.replace('T', ' ').slice(0,16);
const interval = (row:{start:string; end:string}) => `${stamp(row.start)}–${row.end.slice(11,16)}`;
const changeName = (value:unknown) => !finite(value) ? '未配对' : value < 0 ? '改善' : value > 0 ? '退化' : '持平';
const changeClass = (value:unknown) => !finite(value) ? 'missing' : value < 0 ? 'improved' : value > 0 ? 'degraded' : 'unchanged';

/** Read only: the caller owns the selected plan, execution and review. */
export default function EnergyTechnicalComparison(props:EnergyTechnicalComparisonProps) {
  const {plan, review} = props;
  const report = review ? review.research_comparison : plan.research_comparison;
  const mismatch = report && (report.plan_id !== plan.id || report.review_id !== (review?.id ?? null));
  return <section className="energy-technical-comparison" aria-label="固定方案技术比较">
    <header className="etc-heading"><h3>技术比较</h3><span>固定方案 · 第{plan.version}版</span></header>
    {mismatch ? <p className="etc-empty" role="alert">比较结果与所选方案或复盘不一致。请返回记录列表选择对应版本。</p>
      : !report ? <p className="etc-empty" role="status">{review ? '这次复盘' : '这个方案'}尚无技术比较报告。请在支持技术比较的记录中查看；此处保留当前选择。</p>
      : !report.pairs.length ? <p className="etc-empty" role="status">当前版本没有可比较的候选结果。</p>
      : <ComparisonBody key={`${plan.id}:${review?.id ?? 'plan'}`} {...props} report={report}/>}
  </section>;
}

function ComparisonBody({plan, review, report, selected, choose}:EnergyTechnicalComparisonProps & {report:EnergyTechnicalReport}) {
  const [pairKey, setPairKey] = useState(report.pairs[0].key);
  const [variable, setVariable] = useState<'pv'|'price'>('pv');
  const pair = report.pairs.find(p => p.key === pairKey) ?? report.pairs[0];
  return <>
    <div className="etc-controls">
      <div className="etc-pairs" role="group" aria-label="比较候选">{report.pairs.slice(0,3).map(p =>
        <button type="button" key={p.key} aria-pressed={pair.key === p.key} onClick={() => setPairKey(p.key)}>{p.left} / {p.right}</button>)}</div>
      <div className="etc-pairs" role="group" aria-label="比较分项">{(['pv','price'] as const).map(v =>
        <button type="button" key={v} aria-pressed={variable === v} onClick={() => setVariable(v)}>{v === 'pv' ? '功率' : '价格'}</button>)}</div>
    </div>
    <p className="etc-scope">{review ? <>所选复盘观察截止：{stamp(report.observed_until ?? review.observed_until)} UTC</> : '尚未选择固定复盘：仅比较候选数值。请从复盘记录选择观察范围后查看误差。'}</p>
    <TargetComparison key={`${pair.key}:${variable}`} target={pair.targets[variable]} pair={pair} starts={plan.points}
      reviewed={!!review} selected={selected} choose={choose}/>
  </>;
}

function TargetComparison({target:t, pair, starts, reviewed, selected, choose}:{
  target:TechnicalTarget; pair:EnergyTechnicalReport['pairs'][number]; starts:EPlan['points'];
  reviewed:boolean; selected:string; choose:(start:string)=>void;
}) {
  const [page, setPage] = useState(0);
  const [view, setView] = useState<'delta'|'error'>('delta');
  const [windowSize, setWindowSize] = useState(0);
  const [windowStart, setWindowStart] = useState(0);
  const id = useId();
  const deltas = new Map(t.delta_points.map(p => [p.start,p]));
  const matches = new Map((reviewed ? t.points : []).map(p => [p.start,p]));
  const excluded = new Map(t.excluded.map(p => [p.start,p.reason]));
  const rows:Row[] = starts.map(p => ({start:p.start,end:p.end,delta:deltas.get(p.start),match:matches.get(p.start),reason:excluded.get(p.start)}));
  const selectedIndex = rows.findIndex(p => p.start === selected);
  useEffect(() => {if (selectedIndex >= 0) setPage(Math.floor(selectedIndex / 5));}, [selected, selectedIndex]);
  const pages = Math.max(1,Math.ceil(rows.length / 5));
  const currentPage = Math.min(page,pages - 1);
  const focus = rows.find(p => p.start === selected);
  const select = (start:string) => {const index = rows.findIndex(r => r.start === start); if (index >= 0) setPage(Math.floor(index / 5)); choose(start);};
  const maxStart = Math.max(0,rows.length - (windowSize || rows.length));
  const offset = Math.min(windowStart,maxStart);
  const visible = rows.slice(offset, windowSize ? offset + windowSize : rows.length);
  const sampleCount = reviewed ? t.count : 0;
  return <>
    <p className="etc-direction"><b>{pair.right} − {pair.left}</b> · 差量可比较 {t.covered_points}/{t.expected} 个时段{reviewed && <> · 共同实际 {sampleCount}/{t.expected} 个时段</>}</p>
    {reviewed && <><p className="etc-scope">两侧共同对照：{t.target}。误差变化为右侧绝对误差减左侧绝对误差，负值表示改善。</p>
      {sampleCount > 0 ? <>
        <dl className="etc-metrics"><div><dt>平均绝对误差（{t.unit}）</dt><dd>{number(t.left_mae)} → {number(t.right_mae)} <span>变化 {signed(t.mae_change)}</span></dd></div>
          <div><dt>均方根误差（{t.unit}）</dt><dd>{number(t.left_rmse)} → {number(t.right_rmse)}</dd></div></dl>
        <div className="etc-distribution"><svg viewBox="0 0 300 12" preserveAspectRatio="none" role="img" aria-label={`共同样本：改善${t.improved_count}，退化${t.degraded_count}，持平${t.unchanged_count}`}>
          <rect className="etc-improved-fill" width={300*t.improved_count/sampleCount} height="12"/>
          <rect className="etc-degraded-fill" x={300*t.improved_count/sampleCount} width={300*t.degraded_count/sampleCount} height="12"/>
          <rect className="etc-unchanged-fill" x={300*(t.improved_count+t.degraded_count)/sampleCount} width={300*t.unchanged_count/sampleCount} height="12"/>
        </svg><span>改善 {t.improved_count} · 退化 {t.degraded_count} · 持平 {t.unchanged_count}</span></div>
      </> : <p className="etc-empty" role="status">所选复盘没有共同合格实际样本，暂不能判断误差改善或退化；缺测不计作零误差。</p>}</>}
    <div className="etc-chart-controls">
      <div className="etc-pairs" role="group" aria-label="图表内容"><button type="button" aria-pressed={view === 'delta'} onClick={() => setView('delta')}>数值差量</button><button type="button" aria-pressed={view === 'error'} disabled={!reviewed || !sampleCount} onClick={() => setView('error')}>误差变化</button></div>
      <label>图表范围 <select aria-label="图表范围" value={windowSize} onChange={e => {setWindowSize(Number(e.target.value)); setWindowStart(0);}}><option value={0}>全部时段</option><option value={6}>连续6个时段</option><option value={12}>连续12个时段</option></select></label>
      {windowSize > 0 && maxStart > 0 && <label className="etc-window">移动图表范围<input aria-label="移动图表范围" type="range" min={0} max={maxStart} value={offset} onChange={e => setWindowStart(Number(e.target.value))}/></label>}
    </div>
    <div className="etc-main">
      <div><div className="etc-chart"><Chart label={`${view === 'delta' ? '候选同点数值差量' : '共同样本绝对误差变化'}，${t.unit}，可在下方明细选择同一时段`} theme="standard-light"
        onPoint={index => {if (visible[index]) select(visible[index].start);}}
        option={() => differenceOption(visible,view,t.unit,selected)}/></div>
        <p className="etc-scope">横轴为 UTC 时段开始；圆点表示零差量，空白为未配对。图表范围与明细页码独立。</p></div>
      <aside className="etc-point" aria-live="polite"><h4>所选时段</h4>{focus ? <>
        <p>{interval(focus)} UTC</p><dl>
          <div><dt>{pair.left}</dt><dd>{number(focus.delta?.left)} {t.unit}</dd></div>
          <div><dt>{pair.right}</dt><dd>{number(focus.delta?.right)} {t.unit}</dd></div>
          <div><dt>数值差量</dt><dd>{signed(focus.delta?.delta)} {t.unit}</dd></div>
          {reviewed && <><div><dt>共同实际</dt><dd>{number(focus.match?.actual)} {t.unit}</dd></div><div><dt>绝对误差变化</dt><dd>{signed(focus.match?.absolute_error_change)} {t.unit} · {changeName(focus.match?.absolute_error_change)}</dd></div></>}
        </dl>{focus.reason && <p className="etc-missing">{focus.reason}</p>}
      </> : <p>点击图中时段或下方明细，查看两侧数值与配对情况。</p>}</aside>
    </div>
    {finite(t.estimated_energy_delta_mwh) && <p className="etc-energy">研究估算电量差 {signed(t.estimated_energy_delta_mwh)} MWh：仅为可比较功率差 × 各原区间时长之和，不是计量或结算电量。</p>}
    <div className="etc-table-heading"><h4 id={id}>同时段明细</h4><span>{rows.length} 个时段 · {t.unit} · UTC</span></div>
    <table className="etc-table" aria-labelledby={id}><thead><tr><th scope="col">时段</th><th scope="col">{pair.left}</th><th scope="col">{pair.right}</th><th scope="col">数值差量</th>{reviewed && <><th scope="col">共同实际</th><th scope="col">误差变化</th></>}<th scope="col">配对情况</th></tr></thead>
      <tbody>{rows.slice(currentPage*5,currentPage*5+5).map(row => <tr key={row.start} aria-selected={selected === row.start}>
        <th scope="row"><button type="button" aria-pressed={selected === row.start} onClick={() => select(row.start)}>{interval(row)}</button></th>
        <td data-label={pair.left}>{number(row.delta?.left)}</td><td data-label={pair.right}>{number(row.delta?.right)}</td><td data-label="数值差量">{signed(row.delta?.delta)}</td>
        {reviewed && <><td data-label="共同实际">{number(row.match?.actual)}</td><td data-label="误差变化" className={`etc-${changeClass(row.match?.absolute_error_change)}`}>{signed(row.match?.absolute_error_change)}{row.match && ` · ${changeName(row.match.absolute_error_change)}`}</td></>}
        <td data-label="配对情况" className="etc-status">{row.reason || (row.match ? '共同实际已配对' : row.delta ? '仅数值差量' : '候选数值未齐')}</td>
      </tr>)}</tbody></table>
    {!rows.length && <p className="etc-empty">当前方案没有分时结果。</p>}
    <nav className="etc-pagination" aria-label="技术比较明细分页"><button type="button" disabled={currentPage === 0} onClick={() => setPage(currentPage-1)}>上一页</button><span aria-live="polite">第 {currentPage+1} / {pages} 页 · 每页最多5项</span><button type="button" disabled={currentPage+1 >= pages} onClick={() => setPage(currentPage+1)}>下一页</button></nav>
    <p className="etc-scope">比较仅限当前固定方案的技术结果，不代表正式经营收益或企业验收成绩。</p>
  </>;
}

function differenceOption(rows:Row[], view:'delta'|'error', unit:string, selected:string):EChartsOption {
  const values = rows.map(r => view === 'delta' ? r.delta?.delta : r.match?.absolute_error_change);
  const tooltip = (params:unknown) => {
    const first = (Array.isArray(params) ? params[0] : params) as {dataIndex?:number}|undefined;
    const row = first?.dataIndex == null ? undefined : rows[first.dataIndex];
    if (!row) return '';
    const value = view === 'delta' ? row.delta?.delta : row.match?.absolute_error_change;
    return `${interval(row)} UTC\n${view === 'delta' ? '数值差量' : '绝对误差变化'}：${signed(value)} ${unit}${view === 'error' ? ` · ${changeName(value)}` : ''}`;
  };
  return {...baseOption(), legend:{show:false}, grid:{left:62,right:16,top:34,bottom:38},
    tooltip:{...baseOption().tooltip,renderMode:'richText',formatter:tooltip},
    xAxis:{type:'category',data:rows.map(r => stamp(r.start)),axisLabel:{formatter:(v:string) => v.slice(11),hideOverlap:true,color:color('on-surface-variant')},axisTick:{show:false},axisLine:{lineStyle:{color:color('outline')}}},
    yAxis:{type:'value',name:unit,min:(range:{min:number}) => Math.min(0,range.min),max:(range:{max:number}) => Math.max(0,range.max),nameTextStyle:{color:color('on-surface-variant')},axisLabel:{color:color('on-surface-variant')},splitLine:{lineStyle:{color:color('chart-grid')}}},
    series:[{type:'bar',name:view === 'delta' ? '数值差量' : '绝对误差变化',barMaxWidth:24,data:values.map(value => ({value:finite(value) ? value : null,itemStyle:{color:color(view === 'delta' ? 'chart-update' : finite(value) && value < 0 ? 'success' : finite(value) && value > 0 ? 'warning' : 'data')}})),
      markLine:{silent:true,symbol:'none',label:{show:false},data:[{yAxis:0,lineStyle:{color:color('outline'),width:1}},...(rows.some(r => r.start === selected) ? [{xAxis:stamp(selected),lineStyle:{color:color('chart-baseline'),type:'dashed' as const}}] : [])]}},
      {type:'scatter',name:'零差量',symbolSize:6,data:values.map(value => value === 0 ? 0 : null),itemStyle:{color:color('data')}}]};
}
