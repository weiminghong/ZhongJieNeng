import type { Selection } from './workspaceState';

export type SavedAnalysisObject = {
  id: string; source: string; date: string; scope: string; name: string;
  task: string; model: string; record: string; kind?: 'intraday';
  baselineName?: string; modelName?: string; cutoff?: string;
};

export function analysisCommandContext(selection: Selection, contextVersion: string, object?: SavedAnalysisObject | null) {
  if (object) {
    if (object.source !== selection.source || object.date !== selection.date) throw new Error('所选保存对象与当前数据来源或日期不一致，请返回该对象重新打开分析。');
    return { source_key: object.source, date: object.date, business_object_id: object.id, mode: 'post', until: '23:59', basis: 'snapshot' };
  }
  return {
    source_key: selection.source, date: selection.date,
    ...(selection.task ? { task_id: selection.task } : {}),
    ...(selection.model ? { model_id: selection.model } : {}),
    ...(selection.record ? { record_id: selection.record } : {}),
    ...(contextVersion ? { context_version: contextVersion } : {}),
  };
}
