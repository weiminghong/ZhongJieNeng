import type { Selection } from './workspaceState';
import type { EvidenceDataLink } from './evidenceTypes';

export function prepareEvidenceNavigation(selection: Selection, currentSourceHash: string | undefined, link: EvidenceDataLink) {
  if (!link.source_hash || link.source_key !== selection.source || link.source_hash !== currentSourceHash) return { kind: 'snapshot' as const };
  const aliases: Record<string, string> = { pv: 'renewable', wind: 'renewable', import: 'load', nuclear: 'other', self: 'other', local: 'other' };
  const group = aliases[link.group || ''] || link.group || 'renewable';
  return {
    kind: 'navigate' as const,
    group: ['calendar', 'load', 'renewable', 'other', 'pump', 'price'].includes(group) ? group : 'renewable',
    sourceHash: link.source_hash,
    selection: {
      ...selection, source: link.source_key, date: link.date, task: link.task_id || selection.task,
      model: link.model_id || selection.model, record: link.record_id || selection.record,
      slot: link.slot === undefined ? selection.slot : link.slot,
      mode: link.mode || selection.mode, until: link.until || selection.until, basis: link.basis || selection.basis, tab: 'raw',
    },
  };
}
