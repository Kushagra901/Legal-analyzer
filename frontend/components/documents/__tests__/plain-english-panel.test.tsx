/**
 * @file plain-english-panel.test.tsx
 * @description Verifies explain action, unverified gating, source highlight callbacks, unlinked text, and feedback buttons.
 */

import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { PlainEnglishPanel } from "../plain-english-panel";
import { apiClient } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  apiClient: {
    explainClause: vi.fn(),
    submitExplanationFeedback: vi.fn(),
  },
}));

describe("PlainEnglishPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => cleanup());

  it("generates an explanation, triggers source highlight on hover, shows Source not located, and records feedback", async () => {
    vi.mocked(apiClient.explainClause).mockResolvedValueOnce({
      explanation_id: "exp-1",
      document_id: "doc-1",
      clause_id: "clause-1",
      language: "en",
      explanation_text: "Either side can end with 30 days notice. No oral waivers allowed.",
      sentences: [
        {
          idx: 0,
          text: "Either side can end with 30 days notice.",
          source_quote: "terminate upon 30 days notice",
          source_start: 100,
          source_end: 130,
          link_method: "exact",
          faithfulness: "supported",
          issues: [],
        },
        {
          idx: 1,
          text: "No oral waivers allowed.",
          source_quote: "missing quote",
          source_start: null,
          source_end: null,
          link_method: "none",
          faithfulness: "unsupported",
          issues: ["unlinked_source_quote"],
        },
      ],
      glossary: [{ term: "Waiver", meaning: "Giving up a right." }],
      faithfulness_score: 0.92,
      faithfulness_status: "verified",
      generator_tier: "gemini",
      judge_tier: "ollama",
      reading_grade_source: null,
      reading_grade_explained: null,
      cached: false,
      disclaimer: "This analysis assists document review and is not legal advice.",
      created_at: "2026-12-03T10:00:00Z",
    });
    vi.mocked(apiClient.submitExplanationFeedback).mockResolvedValueOnce({ status: "recorded" });

    const onHighlightSpan = vi.fn();
    render(
      <PlainEnglishPanel
        documentId="doc-1"
        clauseId="clause-1"
        clauseText="Original legal clause wording."
        onHighlightSpan={onHighlightSpan}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Explain" }));

    await waitFor(() => {
      expect(screen.getByText("Either side can end with 30 days notice.")).toBeDefined();
    });

    expect(screen.getByText("Source not located")).toBeDefined();
    expect(screen.getByText("This analysis assists document review and is not legal advice.")).toBeDefined();

    const linkedSentenceBtn = screen.getByRole("button", { name: /Either side can end with 30 days notice/i });
    fireEvent.mouseEnter(linkedSentenceBtn);
    expect(onHighlightSpan).toHaveBeenCalledWith({
      start: 100,
      end: 130,
      quote: "terminate upon 30 days notice",
    });

    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    await waitFor(() => {
      expect(apiClient.submitExplanationFeedback).toHaveBeenCalledWith("doc-1", "clause-1", { helpful: true });
      expect(screen.getByText("Feedback recorded.")).toBeDefined();
    });
  });

  it("hides unverified explanations behind Show unverified explanation button and toggles Original view", async () => {
    vi.mocked(apiClient.explainClause).mockResolvedValueOnce({
      explanation_id: "exp-2",
      document_id: "doc-1",
      clause_id: "clause-2",
      language: "en",
      explanation_text: "Unverified paraphrase.",
      sentences: [
        {
          idx: 0,
          text: "Unverified paraphrase.",
          source_quote: "Original text",
          source_start: 0,
          source_end: 13,
          link_method: "exact",
          faithfulness: "unsupported",
          issues: ["number_not_in_source:99"],
        },
      ],
      glossary: [],
      faithfulness_score: 0.0,
      faithfulness_status: "unverified",
      generator_tier: "rules",
      judge_tier: null,
      reading_grade_source: null,
      reading_grade_explained: null,
      cached: false,
      disclaimer: "This analysis assists document review and is not legal advice.",
      created_at: "2026-12-03T10:00:00Z",
    });

    render(
      <PlainEnglishPanel
        documentId="doc-1"
        clauseId="clause-2"
        clauseText="Exact original contract clause text."
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Explain" }));

    await waitFor(() => {
      expect(screen.getByText("Exact original contract clause text.")).toBeDefined();
      expect(screen.getByRole("button", { name: "Show unverified explanation" })).toBeDefined();
    });
    expect(screen.queryByText("Unverified paraphrase.")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Show unverified explanation" }));
    expect(screen.getByText("Unverified paraphrase.")).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Original" }));
    expect(screen.getByText("Exact original contract clause text.")).toBeDefined();
  });

  it("displays approximate English reading grade comparison when present", () => {
    render(
      <PlainEnglishPanel
        documentId="doc-1"
        clauseId="clause-3"
        clauseText="Legal clause text."
        initialExplanation={{
          explanation_id: "exp-3",
          document_id: "doc-1",
          clause_id: "clause-3",
          language: "en",
          explanation_text: "Simple explanation.",
          sentences: [
            {
              idx: 0,
              text: "Simple explanation.",
              source_quote: "Legal clause text.",
              source_start: 0,
              source_end: 18,
              link_method: "exact",
              faithfulness: "supported",
              issues: [],
            },
          ],
          glossary: [],
          faithfulness_score: 1.0,
          faithfulness_status: "verified",
          generator_tier: "gemini",
          judge_tier: "ollama",
          reading_grade_source: 15.2,
          reading_grade_explained: 8.1,
          cached: true,
          disclaimer: "This analysis assists document review and is not legal advice.",
          created_at: "2026-12-09T10:00:00Z",
        }}
      />
    );

    expect(screen.getByText(/Reading grade 15 to 8/)).toBeDefined();
    expect(screen.getByText(/approximate automated formulas; English only/)).toBeDefined();
  });
});
