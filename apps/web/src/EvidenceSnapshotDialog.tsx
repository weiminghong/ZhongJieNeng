import { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import BusinessTable from './BusinessTable';
import { fmt, time } from './api';
import { businessText } from './presentation';
import type { EvidenceItem } from './evidenceTypes';

const columns: [string, string][] = [['baseline', '日前基线'], ['revised', '本次修订'], ['predicted', '模型预测'], ['actual', '实际观测'], ['delta', '修订差值'], ['da_price', '日前价格'], ['rt_price', '实时价格']];
export default function EvidenceSnapshotDialog({ evidence, versionMismatch=false, close }: { evidence: EvidenceItem; versionMismatch?: boolean; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null), title = useId();
  useEffect(() => { const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null; dialog.current?.showModal(); return () => { dialog.current?.close(); previous?.focus(); }; }, []);
  const points = evidence.points || evidence.rows || [];
  const visible = columns.filter(([key]) => points.some(p => key in p));
  const value=(v:number|string|null)=>v===null?'未提供':typeof v==='number'?fmt(v,Number.isInteger(v)?0:3):businessText(v);
  return createPortal(<dialog ref={dialog} className="rag-evidence-dialog" aria-labelledby={title} onCancel={e => { e.preventDefault(); close(); }}><header className="selection-dialog-heading"><div><h2 id={title}>核对分析时的数据快照</h2><p>{businessText(evidence.title)}</p></div><button type="button" aria-label="关闭数据快照" onClick={close}>关闭</button></header>{versionMismatch&&<p className="knowledge-warning">当前数据版本与这条证据不同，未跳转到新的原始数据。以下保留分析当时的结果。</p>}<p>{businessText(evidence.summary)}</p>
    {!!evidence.metrics?.length&&<dl className="rag-snapshot-metrics">{evidence.metrics.map((metric,i)=><div key={i}><dt>{businessText(metric.label)}</dt><dd>{value(metric.value)}{metric.unit&&<small> {businessText(metric.unit)}</small>}</dd></div>)}</dl>}
    {!!evidence.inputs?.length&&<section><h3>本次使用的输入</h3><div className="table-wrap"><BusinessTable><thead><tr><th>业务输入</th><th>保存值</th><th>单位</th></tr></thead><tbody>{evidence.inputs.map((input,i)=><tr key={i}><td>{businessText(input.label)}</td><td>{value(input.value)}</td><td>{businessText(input.unit||'—')}</td></tr>)}</tbody></BusinessTable></div></section>}
    {!!evidence.basis?.length&&<section><h3>计算口径与使用范围</h3><ul className="rag-snapshot-basis">{evidence.basis.map((basis,i)=><li key={i}>{businessText(basis)}</li>)}</ul></section>}
    {points.length>0&&visible.length>0&&<section><h3>逐时段保存结果</h3><div className="table-wrap"><BusinessTable><thead><tr><th>时段</th>{visible.map(([key, label]) => <th key={key}>{label}{['da_price', 'rt_price'].includes(key) ? ' / 元每MWh' : evidence.unit ? ' / ' + evidence.unit : ''}</th>)}</tr></thead><tbody>{points.map((point, i) => <tr key={i}><td>{typeof point.time === 'string' ? point.time : typeof point.start === 'string' ? time(point.start) : typeof point.slot === 'number' ? `${String(Math.floor(point.slot / 4)).padStart(2, '0')}:${String(point.slot % 4 * 15).padStart(2, '0')}` : '未标明时段'}</td>{visible.map(([key]) => <td key={key}>{typeof point[key] === 'number' ? fmt(point[key] as number, 3) : '—'}</td>)}</tr>)}</tbody></BusinessTable></div></section>}
    {evidence.tables?.map((table,index)=><section key={index}><h3>{businessText(table.title)}</h3><div className="table-wrap"><BusinessTable><thead><tr>{table.columns.map((column,i)=><th key={i}>{businessText(column.label)}{column.unit?' / '+businessText(column.unit):''}</th>)}</tr></thead><tbody>{table.rows.map((row,i)=><tr key={i}>{table.columns.map((_,j)=><td key={j}>{value(row[j]??null)}</td>)}</tr>)}</tbody></BusinessTable></div>{!table.rows.length&&<p className="research-empty">本次没有符合范围的明细。</p>}</section>)}
    {!visible.length&&!evidence.metrics?.length&&!evidence.inputs?.length&&!evidence.tables?.length&&<p className="research-help">这条证据没有独立的数值明细；请核对其保存对象和原始版本。</p>}
  </dialog>, document.body);
}
