import type { KnowledgeCitation } from './knowledgeTypes';

export type EvidenceDataLink = {
  source_key: string; source_hash?: string; date: string; task_id?: string;
  model_id?: string; record_id?: string; slot?: number | null; group?: string;
  mode?: 'live' | 'post' | 'replay'; until?: string; basis?: 'latest' | 'snapshot';
};
export type EvidenceItem = {
  id: string; kind: 'data' | 'calculation' | 'clause' | 'case'; title: string;
  summary: string; unit?: string; text?: string; notice?: string;
  data_link?: EvidenceDataLink;
  citation?: KnowledgeCitation & { version_id?: string; clause_id?: string };
  points?: Record<string, unknown>[]; rows?: Record<string, unknown>[];
  metrics?: { label: string; value: number | string | null; unit?: string }[];
  inputs?: { label: string; value: number | string | null; unit?: string }[];
  basis?: string[];
  tables?: { title: string; columns: { label: string; unit?: string }[]; rows: (string | number | null)[][] }[];
  context_clauses?: { id?: string; clause_id?: string; title?: string; heading?: string; context_relation?: string; citation?: KnowledgeCitation }[];
};
export type EvidenceClaim = {
  id: string; kind: 'fact' | 'calculation' | 'reference' | 'hypothesis' | 'missing';
  title: string; text: string; status: 'supported' | 'partial' | 'missing' | 'conflict';
  evidence_ids: string[];
};
export type EvidenceBundle = {
  analysis_id?: string;
  context: { source_key?: string; source_hash?: string; date?: string; task?: string; model_id?: string; record_id?: string; slot?: number | null; mode?: string; until?: string; source_name?: string; task_name?: string };
  claims: EvidenceClaim[]; evidence: EvidenceItem[]; gaps: string[];
  policy_scope?: { region?: string | null; market?: string | null; notice?: string; status?: string };
  retrieval?: { notice?: string; status?: string; candidate_scope_truncated?: boolean };
};
