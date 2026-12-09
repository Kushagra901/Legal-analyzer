/**
 * TypeScript contracts for Phase 1 plain-English clause explanations,
 * faithfulness checks, explanation feedback, and guided-reading outlines.
 */

export type ExplanationLinkMethod = "exact" | "normalized" | "fuzzy" | "none";
export type SentenceFaithfulness = "supported" | "partial" | "unsupported";
export type FaithfulnessStatus = "verified" | "needs_review" | "unverified";
export type ModelTier = "claude" | "gemini" | "ollama" | "rules";

export interface ExplanationSentence {
  idx: number;
  text: string;
  source_quote: string;
  source_start: number | null;
  source_end: number | null;
  link_method: ExplanationLinkMethod;
  faithfulness: SentenceFaithfulness;
  issues: string[];
}

export interface GlossaryItem {
  term: string;
  meaning: string;
}

export interface ClauseExplanation {
  explanation_id: string;
  document_id: string;
  clause_id: string;
  language: string;
  explanation_text: string;
  sentences: ExplanationSentence[];
  glossary: GlossaryItem[];
  faithfulness_score: number;
  faithfulness_status: FaithfulnessStatus;
  generator_tier: ModelTier;
  judge_tier: Exclude<ModelTier, "rules"> | null;
  reading_grade_source: number | null;
  reading_grade_explained: number | null;
  cached: boolean;
  disclaimer: string;
  created_at: string;
}

export interface DocumentExplanationsResponse {
  document_id: string;
  language: string;
  items: ClauseExplanation[];
}

export interface SimplifyTriggerResponse {
  task_id: string;
  state: "queued";
  total: number;
}

export interface SimplifyStatusResponse {
  state: "idle" | "queued" | "running" | "completed" | "failed";
  done: number;
  total: number;
}

export interface ExplanationFeedbackRequest {
  helpful: boolean;
  comment?: string;
}

export interface ExplanationFeedbackResponse {
  status: string;
}

export interface OutlineSection {
  label: string;
  clause_ids: string[];
  summary: string;
  severity: "low" | "medium" | "high" | null;
  reading_minutes: number;
  explanation_status: "none" | FaithfulnessStatus;
}

export interface DocumentOutlineResponse {
  document_id: string;
  total_reading_minutes: number;
  sections: OutlineSection[];
}

export interface DocumentReadabilitySummary {
  source_grade: number | null;
  explained_grade: number | null;
  reading_ease_source: number | null;
  reading_ease_explained: number | null;
  avg_sentence_length_source: number | null;
  avg_sentence_length_explained: number | null;
  note: string;
}

export interface ClauseReadabilityItem {
  clause_id: string;
  source_grade: number | null;
  explained_grade: number | null;
  reading_ease_source: number | null;
  reading_ease_explained: number | null;
  avg_sentence_length_source: number | null;
  avg_sentence_length_explained: number | null;
}

export interface DocumentReadabilityResponse {
  document: DocumentReadabilitySummary;
  clauses: ClauseReadabilityItem[];
}
