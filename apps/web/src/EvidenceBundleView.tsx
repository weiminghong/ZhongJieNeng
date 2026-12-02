import { useState } from 'react';
import { Panel } from './components';
import { businessText } from './presentation';
import EvidenceOriginalDialog from './EvidenceOriginalDialog';
import EvidenceGraphDialog from './EvidenceGraphDialog';
import type { EvidenceBundle, EvidenceDataLink, EvidenceItem } from './evidenceTypes';
import type { Theme } from './types';
import './styles/rag-evidence.css';

const claimNames: Record<string, string> = { fact: '数据事实', calculation: '计算结果', reference: '资料参考', hypothesis: '待核线索', missing: '信息缺口' };
const statusNames: Record<string, string> = { supported: '已有对应证据', partial: '部分依据待补', missing: '缺少依据', conflict: '存在冲突' };
export default function EvidenceBundleView({ bundle, openData, openSnapshot, page, setPage, theme }: { bundle: EvidenceBundle; openData: (link: EvidenceDataLink, item: EvidenceItem) => void; openSnapshot: (item: EvidenceItem) => void; page: number; setPage: (page: number) => void; theme: Theme }) {
  const [original, setOriginal] = useState<EvidenceItem | null>(null);
  const [graphOpen, setGraphOpen] = useState(false);
  const current = Math.min(page, Math.max(0, Math.ceil(bundle.claims.length / 6) - 1));
  const policy = bundle.policy_scope;
  return <Panel title="分析结论与证据" subtitle="每条结论对应本次保存的数据、计算或原文。点击核对后可以返回继续查看。">
    <div className="rag-analysis-scope"><span>{businessText(bundle.context.source_name || '当前选定数据')}</span><span>{bundle.context.date}</span>{bundle.context.task_name && <span>{businessText(bundle.context.task_name)}</span>}<span>政策范围：{businessText([policy?.region, policy?.market].filter(Boolean).join(' · ') || '通用资料参考')}</span></div>
    {policy?.notice && <p className="research-help">{businessText(policy.notice)}</p>}
    <div className="research-filters"><button type="button" disabled={!bundle.analysis_id} onClick={() => setGraphOpen(true)}>查看证据关系</button>{!bundle.analysis_id && <span className="research-help">这份历史分析尚未返回可追溯的关系入口。</span>}</div>
    {!bundle.claims.length && <p className="research-empty">本次尚未形成可列出的结论，请查看资料缺口。</p>}
    <ol className="rag-claim-list">{bundle.claims.slice(current * 6, current * 6 + 6).map(claim => {
      const evidence = claim.evidence_ids.map(id => bundle.evidence.find(e => e.id === id)).filter((item): item is EvidenceItem => !!item);
      return <li key={claim.id} className={'rag-claim rag-claim-' + claim.status}><div className="rag-claim-heading"><h3>{businessText(claim.title)}</h3><span>{claimNames[claim.kind] || '分析结论'} · {statusNames[claim.status] || '待核对'}</span></div><p>{businessText(claim.text)}</p>{evidence.length ? <ul className="rag-evidence-links">{evidence.map(item => <li key={item.id}><div><strong>{businessText(item.title)}</strong>{item.summary !== claim.text && <p>{businessText(item.summary.length>220?item.summary.slice(0,220)+'…':item.summary)}</p>}</div><div className="rag-evidence-actions">{(!!item.metrics?.length||!!item.inputs?.length||!!item.tables?.length||!!item.points?.length)&&<button type="button" onClick={()=>openSnapshot(item)}>核对计算明细</button>}{item.data_link && <button type="button" onClick={() => openData(item.data_link!, item)}>查看对应数据</button>}{item.citation && <button type="button" onClick={() => setOriginal(item)}>查看原文依据</button>}{!item.data_link && !item.citation && <span className="research-help">已保存的分析证据</span>}</div></li>)}</ul> : <p className="research-help">这条结论尚无可打开的对应证据。</p>}</li>;
    })}</ol>
    {bundle.claims.length > 6 && <nav className="research-filters" aria-label="分析结论分页"><button type="button" disabled={!current} onClick={() => setPage(current - 1)}>上一页结论</button><span>第 {current + 1} / {Math.ceil(bundle.claims.length / 6)} 页</span><button type="button" disabled={(current + 1) * 6 >= bundle.claims.length} onClick={() => setPage(current + 1)}>下一页结论</button></nav>}
    {!!bundle.gaps.length && <div className="rag-evidence-gaps" role="status"><h3>尚需核对</h3><ul>{bundle.gaps.map((gap, i) => <li key={i}>{businessText(gap)}</li>)}</ul></div>}
    {bundle.retrieval?.notice && <p className="research-help">{businessText(bundle.retrieval.notice)}</p>}
    {original && <EvidenceOriginalDialog evidence={original} close={() => setOriginal(null)} />}
    {graphOpen && bundle.analysis_id && <EvidenceGraphDialog bundle={bundle} theme={theme} close={() => setGraphOpen(false)} />}
  </Panel>;
}
