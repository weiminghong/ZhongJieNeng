import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import KnowledgeGraph from './KnowledgeGraph';
import EvidenceOriginalDialog from './EvidenceOriginalDialog';
import type { EvidenceBundle, EvidenceItem } from './evidenceTypes';
import type { Theme } from './types';

export default function EvidenceGraphDialog({ bundle, theme, close }: { bundle: EvidenceBundle; theme: Theme; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null), closeButton = useRef<HTMLButtonElement>(null), title = useId();
  const [original, setOriginal] = useState<EvidenceItem | null>(null);
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow; document.body.style.overflow = 'hidden';
    dialog.current?.showModal(); closeButton.current?.focus();
    return () => { dialog.current?.close(); document.body.style.overflow = overflow; previous?.focus(); };
  }, []);
  return createPortal(<dialog ref={dialog} className="rag-evidence-dialog rag-graph-dialog" aria-labelledby={title} onCancel={e => { e.preventDefault(); close(); }}>
    <header className="selection-dialog-heading"><div><h2 id={title}>本次分析的证据关系</h2><p>沿已保存关联查看分析、结论、计算与原文。关闭后返回原来的结论位置。</p></div><button ref={closeButton} type="button" aria-label="关闭证据关系" onClick={close}>关闭</button></header>
    <p className="research-help">关系来自本次分析的保存记录；资料关联不代表规则已适用，适用判断与缺口仍以本次结论为准。</p>
    <KnowledgeGraph object={bundle.analysis_id} scope={{region:'',market:'',business_date:'',knowledge_at:'',environment:''}} revision={0} theme={theme} selectClause={id => setOriginal(bundle.evidence.find(item => item.citation?.clause_id === id || item.citation?.id === id) || {id,kind:'clause',title:'所选原文条款',summary:'请核对原文版本和业务适用条件。',citation:{clause_id:id,title:'所选原文条款'}})} />
    {original && <EvidenceOriginalDialog evidence={original} close={() => setOriginal(null)} />}
  </dialog>, document.body);
}
