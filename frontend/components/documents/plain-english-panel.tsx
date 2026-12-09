"use client";

import React, { useState } from "react";
import { apiClient, type ClauseExplanation, type ExplanationSentence } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { FaithfulnessBadge } from "./faithfulness-badge";

export interface HighlightSpanSelection {
  start: number | null;
  end: number | null;
  quote: string;
}

export interface PlainEnglishPanelProps {
  documentId: string;
  clauseId?: string;
  clauseText: string;
  initialExplanation?: ClauseExplanation | null;
  onHighlightSpan?: (span: HighlightSpanSelection | null) => void;
  onExplanationLoaded?: (explanation: ClauseExplanation) => void;
}

export const PlainEnglishPanel = ({
  documentId,
  clauseId,
  clauseText,
  initialExplanation = null,
  onHighlightSpan,
  onExplanationLoaded,
}: PlainEnglishPanelProps) => {
  const [explanation, setExplanation] = useState<ClauseExplanation | null>(null);
  const [viewMode, setViewMode] = useState<"plain" | "original">("plain");
  const [revealUnverified, setRevealUnverified] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedbackState, setFeedbackState] = useState<"idle" | "submitting" | "recorded">("idle");
  const [feedbackChoice, setFeedbackChoice] = useState<boolean | null>(null);

  const activeExplanation = explanation ?? initialExplanation;

  const handleExplain = async (force = false) => {
    if (!clauseId) return;
    setLoading(true);
    setError(null);
    try {
      const result = await apiClient.explainClause(documentId, clauseId, "en", force);
      setExplanation(result);
      setViewMode(result.faithfulness_status === "unverified" ? "original" : "plain");
      setRevealUnverified(false);
      onExplanationLoaded?.(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to generate plain-English explanation.");
    } finally {
      setLoading(false);
    }
  };

  const handleFeedback = async (helpful: boolean) => {
    if (!clauseId || feedbackState === "submitting") return;
    setFeedbackState("submitting");
    setError(null);
    try {
      await apiClient.submitExplanationFeedback(documentId, clauseId, { helpful });
      setFeedbackChoice(helpful);
      setFeedbackState("recorded");
    } catch (err) {
      setFeedbackState("idle");
      setError(err instanceof Error ? err.message : "Failed to save explanation feedback.");
    }
  };

  const handleSentenceFocusOrHover = (sentence: ExplanationSentence) => {
    if (!onHighlightSpan) return;
    if (sentence.link_method === "none" || !sentence.source_quote) {
      onHighlightSpan(null);
      return;
    }
    onHighlightSpan({
      start: sentence.source_start,
      end: sentence.source_end,
      quote: sentence.source_quote,
    });
  };

  if (!clauseId) {
    return null;
  }

  const allIssues = activeExplanation
    ? Array.from(new Set(activeExplanation.sentences.flatMap((s) => s.issues || [])))
    : [];

  return (
    <div
      className="mt-2 border border-[var(--border-subtle)] bg-[var(--bg-page)] p-3 space-y-3 rounded-none"
      onClick={(e) => e.stopPropagation()}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Plain-English Review
        </span>
        {!activeExplanation ? (
          <Button
            type="button"
            variant="secondary"
            className="px-2.5 py-1 text-[11px]"
            onClick={() => handleExplain(false)}
            disabled={loading}
          >
            {loading ? "Explaining..." : "Explain"}
          </Button>
        ) : (
          <div className="flex items-center gap-2">
            <FaithfulnessBadge
              status={activeExplanation.faithfulness_status}
              score={activeExplanation.faithfulness_score}
              issues={allIssues}
            />
            <div className="inline-flex border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
              <button
                type="button"
                onClick={() => setViewMode("original")}
                className={`px-2 py-1 text-[11px] ${
                  viewMode === "original"
                    ? "bg-[var(--accent-primary)] text-white font-semibold"
                    : "text-[var(--text-muted)] hover:text-[var(--text-main)]"
                }`}
              >
                Original
              </button>
              <button
                type="button"
                onClick={() => setViewMode("plain")}
                className={`px-2 py-1 text-[11px] ${
                  viewMode === "plain"
                    ? "bg-[var(--accent-primary)] text-white font-semibold"
                    : "text-[var(--text-muted)] hover:text-[var(--text-main)]"
                }`}
              >
                Plain English
              </button>
            </div>
          </div>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="border border-[var(--border-dark)] bg-[var(--bg-surface)] p-2 text-xs text-[var(--text-main)]"
        >
          {error}
        </div>
      )}

      {loading && (
        <div aria-live="polite" className="space-y-2 py-1">
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-5/6" />
          <Skeleton className="h-3 w-2/3" />
        </div>
      )}

      {activeExplanation && !loading && (
        <div className="space-y-3">
          {activeExplanation.faithfulness_status === "unverified" && !revealUnverified ? (
            <div className="space-y-2 border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
              <p className="text-[11px] text-[var(--text-muted)]">
                Verification checks did not confirm this explanation. Review the original text first.
              </p>
              <p className="text-xs font-mono leading-relaxed text-[var(--text-main)] whitespace-pre-wrap">
                {clauseText}
              </p>
              <Button
                type="button"
                variant="outline"
                className="px-2.5 py-1 text-[11px]"
                onClick={() => {
                  setRevealUnverified(true);
                  setViewMode("plain");
                }}
              >
                Show unverified explanation
              </Button>
            </div>
          ) : viewMode === "original" ? (
            <div className="border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
              <p className="text-xs font-mono leading-relaxed text-[var(--text-main)] whitespace-pre-wrap">
                {clauseText}
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              <div className="space-y-1.5">
                {activeExplanation.sentences.map((s) => (
                  <button
                    key={s.idx}
                    type="button"
                    onMouseEnter={() => handleSentenceFocusOrHover(s)}
                    onFocus={() => handleSentenceFocusOrHover(s)}
                    onClick={() => handleSentenceFocusOrHover(s)}
                    onMouseLeave={() => onHighlightSpan?.(null)}
                    className="w-full text-left border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:bg-[var(--bg-page)] p-2 transition-colors focus:outline-none focus:border-[var(--border-dark)] rounded-none"
                  >
                    <p className="text-xs leading-relaxed text-[var(--text-main)]">{s.text}</p>
                    <div className="mt-1 flex items-center justify-between gap-2 text-[10px] text-[var(--text-muted)]">
                      {s.link_method === "none" ? (
                        <span>Source not located</span>
                      ) : (
                        <span>Source link: {s.link_method}</span>
                      )}
                      <span>Verdict: {s.faithfulness}</span>
                    </div>
                  </button>
                ))}
              </div>

              {activeExplanation.glossary.length > 0 && (
                <div className="border-t border-[var(--border-subtle)] pt-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    Glossary
                  </p>
                  <dl className="space-y-1">
                    {activeExplanation.glossary.map((g, gIdx) => (
                      <div key={gIdx} className="text-xs text-[var(--text-main)]">
                        <dt className="font-semibold inline">{g.term}: </dt>
                        <dd className="inline text-[var(--text-muted)]">{g.meaning}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              )}

              {activeExplanation.reading_grade_source !== null &&
                activeExplanation.reading_grade_explained !== null && (
                  <p className="text-[11px] text-[var(--text-muted)] border-t border-[var(--border-subtle)] pt-2">
                    Reading grade {Math.round(activeExplanation.reading_grade_source)} to{" "}
                    {Math.round(activeExplanation.reading_grade_explained)}{" "}
                    <span className="text-[10px]">
                      (approximate automated formulas; English only)
                    </span>
                  </p>
                )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2">
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-[var(--text-muted)]">Was this helpful?</span>
                  <Button
                    type="button"
                    variant={feedbackChoice === true ? "primary" : "outline"}
                    className="px-2.5 py-1 text-[11px]"
                    onClick={() => handleFeedback(true)}
                    disabled={feedbackState === "submitting"}
                  >
                    Clear
                  </Button>
                  <Button
                    type="button"
                    variant={feedbackChoice === false ? "primary" : "outline"}
                    className="px-2.5 py-1 text-[11px]"
                    onClick={() => handleFeedback(false)}
                    disabled={feedbackState === "submitting"}
                  >
                    Unclear
                  </Button>
                  {feedbackState === "recorded" && (
                    <span className="text-[11px] text-[var(--text-muted)]">Feedback recorded.</span>
                  )}
                </div>
                <span className="text-[10px] font-mono text-[var(--text-muted)]">
                  Generator: {activeExplanation.generator_tier}
                  {activeExplanation.judge_tier ? ` | Judge: ${activeExplanation.judge_tier}` : ""}
                </span>
              </div>
            </div>
          )}

          <p className="text-[11px] text-[var(--text-muted)] border-t border-[var(--border-subtle)] pt-2">
            {activeExplanation.disclaimer}
          </p>
        </div>
      )}
    </div>
  );
};

export default PlainEnglishPanel;
