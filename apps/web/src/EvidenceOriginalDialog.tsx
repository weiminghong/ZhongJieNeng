import { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useResource } from './api';
import { Status } from './components';
import { businessText } from './presentation';
import { authorityName, citationName, environmentName, type KnowledgeClause } from './knowledgeTypes';
import type { EvidenceItem } from './evidenceTypes';

export default function EvidenceOriginalDialog({ evidence, close }: { evidence: EvidenceItem; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null), closeButton = useRef<HTMLButtonElement>(null), title = useId();
  const clauseId = evidence.citation?.clause_id || evidence.citation?.id;
  const result = useResource<{ clause: KnowledgeClause; notice: string }>(clauseId ? '/api/v1/knowledge/clauses/' + encodeURIComponent(clauseId) : null);
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialog.current?.showModal(); closeButton.current?.focus();
    return () => { dialog.current?.close(); document.body.style.overflow = overflow; previous?.focus(); };
  }, []);
  const clause = result.data?.clause;
  const source = clause?.citation.source_url;
  const safeSource = source && /^https?:\/\//i.test(source) ? source : null;
  return createPortal(<dialog ref={dialog} className="rag-evidence-dialog" aria-labelledby={title} onCancel={e => { e.preventDefault(); close(); }}>
    <header className="selection-dialog-heading"><div><h2 id={title}>核对引用原文</h2><p>{businessText(evidence.title)}</p></div><button ref={closeButton} type="button" aria-label="关闭原文弹窗" onClick={close}>关闭</button></header>
    <Status loading={result.loading} error={result.error} />
    {!clauseId && <p className="knowledge-warning">这条历史引用没有可定位的原文位置。已保留当时的引用内容，不能据此声称完成原件核验。</p>}
    {clause ? <article className="rag-original-content"><p className="knowledge-source-line">{businessText(citationName(clause.citation))}</p><p className="knowledge-source-line">{authorityName(clause.authority)} · {environmentName(clause.environment)}</p><h3>{businessText(clause.title || clause.heading || '引用条款')}</h3><p className="knowledge-original">{businessText(clause.text)}</p><p className="research-help">{businessText(evidence.notice || '当前展示引用对应的原文版本。原文相关性不等于已核验业务适用性，请结合分析中的适用判断。')}</p><div className="research-filters"><a className="button" href={'/api/v1/knowledge/versions/' + encodeURIComponent(clause.version_id) + '/original'}>查看授权原件</a>{safeSource && <a href={safeSource} target="_blank" rel="noopener noreferrer">打开发布来源</a>}</div>{!!evidence.context_clauses?.length && <section className="rag-original-context"><h3>同时核对上下文与条件</h3><p className="research-help">以下段落是本次检索一并返回的标题、连续条款、条件或表注，仍需结合全文判断适用性。</p>{evidence.context_clauses.map((item, i) => <RelatedClause key={item.clause_id || item.id || i} id={item.clause_id || item.id} />)}</section>}</article> : !result.loading && <article><h3>分析时保存的引用</h3><p className="knowledge-original">{businessText(evidence.text || evidence.summary || '当前未返回可核对原文。')}</p>{result.error && <p className="research-help">原件未能读取，以上仅为已保存的分析引用。</p>}</article>}
  </dialog>, document.body);
}

function RelatedClause({ id }: { id?: string }) {
  const result = useResource<{ clause: KnowledgeClause }>(id ? '/api/v1/knowledge/clauses/' + encodeURIComponent(id) : null);
  return <article className="knowledge-citation"><Status loading={result.loading} error={result.error}/>{result.data && <><h4>{businessText(result.data.clause.title || result.data.clause.heading || '关联原文')}</h4><p className="knowledge-source-line">{businessText(citationName(result.data.clause.citation))}</p><p className="knowledge-original">{businessText(result.data.clause.text)}</p></>}{!id && <p>关联原文缺少可定位信息。</p>}</article>;
}
