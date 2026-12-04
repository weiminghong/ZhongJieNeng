import {businessText} from './presentation';
import {useEffect, useState, type ReactNode} from 'react';
import {fmt, useResource} from './api';
import EnergyDialog from './EnergyDialog';
import EnergyInputWindow from './EnergyInputWindow';
import type {EInputs, Module} from './energyTypes';
import {inputCategory, inputMethod} from './energyLinkedPresentation';
import {captureInputSelection, inputDialogTitle, inputEndpoint, inputPayloadProblem, inputNameParts, type InputRecordKind} from './energyInputPresentation';
import './styles/energy-linked-workspace.css';

export type InputSelection = {sourceId: string; module: Module; start: string; runId: string | null; simulationId?: string; bundleId?: string; recordKind?: InputRecordKind; roundLabel?: string};
const moduleNames: Record<Module, string> = {
  pv_day: '日前出力', pv_update: '日内出力修正', price_day: '日前电价', price_update: '日内价差',
};

export default function EnergyInputDialog({selection: requestedSelection, close, inline=false, actions}: {selection: InputSelection; close: () => void; inline?:boolean; actions?:ReactNode}) {
  const [selection] = useState(() => captureInputSelection(requestedSelection));
  const [search, setSearch] = useState('');
  const [group, setGroup] = useState('全部');
  const [page, setPage] = useState(0);
  const [index, setIndex] = useState<number | null>(null);
  const query = new URLSearchParams({source_id: selection.sourceId, module: selection.module, start: selection.start});
  if (selection.runId) query.set('run_id', selection.runId);
  if (selection.bundleId && !selection.simulationId) query.set('bundle_id', selection.bundleId);
  const endpoint = selection.runId ? inputEndpoint(selection.simulationId) + '?' + query : null;
  const resource = useResource<EInputs & {original_snapshot?: boolean; simulation_id?: string; input_cutoff?: string}>(endpoint);
  const sourceProblem = resource.data ? inputPayloadProblem(selection, resource.data) : '';
  const inputs = sourceProblem ? null : resource.data;
  const prepared = inputs?.status.includes('输入准备') ?? false;
  const items = inputs?.items.filter(item => (group === '全部' || inputCategory(item) === group) && item.name.includes(search.trim())) ?? [];
  const categories=['全部',...new Set(inputs?.items.map(inputCategory)??[])];
  const pages = Math.max(1, Math.ceil(items.length / 5));
  const current = Math.min(page, pages - 1);
  const visible = items.slice(current * 5, current * 5 + 5);
  const selectedIndex = index !== null && items.some(item => item.index === index) ? index : items[0]?.index ?? null;
  useEffect(() => {if (selectedIndex !== null && selectedIndex !== index) setIndex(selectedIndex);}, [selectedIndex, index]);
  const detail = useResource<EInputs & {simulation_id?: string}>(endpoint && selectedIndex !== null ? endpoint + '&index=' + selectedIndex : null);
  const detailProblem = detail.data ? inputPayloadProblem(selection, detail.data) : '';
  const filter = (nextGroup: string, nextSearch: string) => {
    const nextItems = inputs?.items.filter(item => (nextGroup === '全部' || inputCategory(item) === nextGroup) && item.name.includes(nextSearch.trim())) ?? [];
    const retained = nextItems.findIndex(item => item.index === selectedIndex);
    setGroup(nextGroup); setSearch(nextSearch); setPage(retained >= 0 ? Math.floor(retained / 5) : 0);
    if (retained < 0) setIndex(nextItems[0]?.index ?? null);
  };

  const content=<>
    <div className="energy-input-modal">
      <p className="energy-input-model-name">{moduleNames[selection.module]}{inputs?.input_summary?' · '+inputs.input_summary:''}{selection.roundLabel ? ' · ' + selection.roundLabel : inputs?.input_cutoff ? ' · 输入截至 ' + inputs.input_cutoff.slice(5, 16).replace('T', ' ') + ' UTC' : ''}{inputs ? ' · ' + (inputs.input_count_label??inputs.feature_count+'项输入') : ''}{inputs?.original_snapshot === false ? ' · 历史重建' : inputs?.original_snapshot === true ? ' · 保存输入' : ''}</p>
      {inputs?.input_notice&&<p className="energy-muted">{inputs.input_notice}</p>}
      {!selection.runId ? <p className="energy-empty">该时段没有对应的预测记录，无法查看输入。</p> : <>
        <div className="energy-input-controls">
          <nav aria-label="输入类别">{categories.map(name =>
            <button key={name} aria-pressed={group === name} onClick={() => filter(name, search)}>{name}</button>)}</nav>
          <input type="search" aria-label="搜索模型输入" placeholder="搜索输入名称" value={search}
            onChange={event => filter(group, event.target.value)}/>
        </div>
        {resource.error && <p role="alert" className="energy-error">{resource.error}</p>}
        {sourceProblem && <p role="alert" className="energy-error">{sourceProblem}</p>}
        {resource.loading && <p role="status">正在读取模型输入…</p>}
        {prepared && <p role="status">输入已准备，此时段尚无执行结果。</p>}
        {inputs && <div className="energy-input-columns">
          <section aria-label="模型输入列表">
            <table><thead><tr><th>输入名称</th><th>{prepared ? '准备值' : inputs.input_kind==='historical_sequence'?'输入内容／参数':'使用值'}</th><th>单位</th><th>处理方式</th></tr></thead>
              <tbody>{visible.map(item => <tr key={item.index} aria-selected={selectedIndex === item.index}>
                <td><button aria-label={businessText(item.name)} onClick={() => setIndex(item.index)}><span>{inputNameParts(businessText(item.name)).name}</span>{inputNameParts(businessText(item.name)).detail && <small>{inputNameParts(businessText(item.name)).detail}</small>}</button></td>
                <td>{item.display_value || fmt(item.value, 3)}</td><td>{item.unit || '—'}</td><td>{inputMethod(item)}</td>
              </tr>)}</tbody></table>
            {!items.length && <p className="energy-empty">{inputs.items.length ? '没有匹配的输入。' : '该轮暂无可核对的输入。'}</p>}
            <nav className="energy-pages" aria-label="模型输入翻页">
              <button disabled={!current} onClick={() => setPage(current - 1)}>上一页</button>
              <span>{current + 1} / {pages} · {items.length}项</span>
              <button disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>下一页</button>
            </nav>
          </section>
          {items.length > 0 && (detail.error || detailProblem ? <section className="energy-input-inspector"><p role="alert">{detail.error || detailProblem}</p></section>
            : detail.loading ? <section className="energy-input-inspector"><p role="status">正在读取所选输入的来源…</p></section>
              : <EnergyInputWindow input={detail.data?.window?.item.index === selectedIndex ? detail.data : {...inputs, window: null}} sourceId={selection.sourceId} simulationId={selection.simulationId}/>)}
        </div>}
      </>}
    </div>
  </>;
  return inline?<section className="energy-section energy-forecast-basis" aria-label="当前时段预测依据"><header className="energy-section-header"><div><h2>{inputDialogTitle(selection)}</h2><p className="energy-muted">用于该次预测的数据及来源。选择一项可查看原值、时间窗口和处理方法。</p></div>{actions}</header>{content}</section>:<EnergyDialog wide title={inputDialogTitle(selection)} close={close}>{content}</EnergyDialog>;
}
