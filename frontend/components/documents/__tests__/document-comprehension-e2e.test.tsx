/**
 * @file document-comprehension-e2e.test.tsx
 * @description Verifies Explain-one-clause end-to-end inside DocumentDetailPage with Pane 1 span highlight.
 */

import React, { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import DocumentDetailPage from "@/app/(dashboard)/documents/[id]/page";
import { apiClient } from "@/lib/api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("@/components/documents/document-chat-drawer", () => ({
  DocumentChatDrawer: () => <div data-testid="mock-chat-drawer" />,
}));

vi.mock("@/components/documents/deal-terms-matrix", () => ({
  DealTermsMatrix: () => <div data-testid="mock-deal-terms" />,
}));

vi.mock("@/components/documents/redline-workbench", () => ({
  RedlineWorkbench: () => <div data-testid="mock-redlines" />,
}));

vi.mock("@/lib/api", () => ({
  apiClient: {
    getDocument: vi.fn(),
    getQuickSummary: vi.fn(),
    getDocumentExplanations: vi.fn(),
    getDocumentOutline: vi.fn(),
    getSimplifyStatus: vi.fn(),
    explainClause: vi.fn(),
    submitExplanationFeedback: vi.fn(),
  },
}));

describe("DocumentDetailPage Explain-one-clause with Pane 1 highlight", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.HTMLElement.prototype.scrollIntoView = vi.fn();

    const docText = "Section 1. Intro.\nEither party may terminate upon 30 days notice.\nSection 2. End.";
    vi.mocked(apiClient.getDocument).mockResolvedValue({
      document_id: "doc-e2e",
      filename: "nda.pdf",
      status: "completed",
      extracted_text: docText,
      analysis: {
        safety_score: 78,
        risk_level: "MEDIUM",
        summary: "Standard mutual NDA.",
        clauses: [
          {
            id: "clause-e2e",
            type: "Termination",
            text: "Either party may terminate upon 30 days notice.",
            severity: "MEDIUM",
            explanation: "Requires 30 days written notice.",
          },
        ],
        compliance_violations: [],
      },
    });
    vi.mocked(apiClient.getQuickSummary).mockResolvedValue({
      document_id: "doc-e2e",
      filename: "nda.pdf",
      quick_summary: "Standard mutual NDA.",
      document_type: "NDA",
      key_points: [],
      estimated_risk_level: "MEDIUM",
      disclaimer: "Not legal advice.",
    });
    vi.mocked(apiClient.getDocumentExplanations).mockResolvedValue({
      document_id: "doc-e2e",
      language: "en",
      items: [],
    });
    vi.mocked(apiClient.getDocumentOutline).mockResolvedValue({
      document_id: "doc-e2e",
      total_reading_minutes: 1,
      sections: [
        {
          label: "Termination",
          clause_ids: ["clause-e2e"],
          summary: "Termination",
          severity: "medium",
          reading_minutes: 1,
          explanation_status: "none",
        },
      ],
    });
    vi.mocked(apiClient.getSimplifyStatus).mockResolvedValue({
      state: "idle",
      done: 0,
      total: 1,
    });

    const quoteStart = docText.indexOf("Either party may terminate upon 30 days notice.");
    const quoteEnd = quoteStart + "Either party may terminate upon 30 days notice.".length;

    vi.mocked(apiClient.explainClause).mockResolvedValue({
      explanation_id: "exp-e2e",
      document_id: "doc-e2e",
      clause_id: "clause-e2e",
      language: "en",
      explanation_text: "Either side can end the contract with 30 days notice.",
      sentences: [
        {
          idx: 0,
          text: "Either side can end the contract with 30 days notice.",
          source_quote: "Either party may terminate upon 30 days notice.",
          source_start: quoteStart,
          source_end: quoteEnd,
          link_method: "exact",
          faithfulness: "supported",
          issues: [],
        },
      ],
      glossary: [],
      faithfulness_score: 0.95,
      faithfulness_status: "verified",
      generator_tier: "gemini",
      judge_tier: "ollama",
      reading_grade_source: null,
      reading_grade_explained: null,
      cached: false,
      disclaimer: "This analysis assists document review and is not legal advice.",
      created_at: "2026-12-03T10:00:00Z",
    });
  });

  afterEach(() => cleanup());

  it("explains a clause and highlights the exact span in Pane 1 on hover", async () => {
    const paramsPromise = Promise.resolve({ id: "doc-e2e" });
    await act(async () => {
      render(
        <Suspense fallback={<div>Loading...</div>}>
          <DocumentDetailPage params={paramsPromise} />
        </Suspense>
      );
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Explain" })).toBeDefined();
    });

    fireEvent.click(screen.getByRole("button", { name: "Explain" }));

    await waitFor(() => {
      expect(screen.getByText("Either side can end the contract with 30 days notice.")).toBeDefined();
    });

    const sentenceBtn = screen.getByRole("button", {
      name: /Either side can end the contract with 30 days notice/i,
    });
    fireEvent.mouseEnter(sentenceBtn);

    const mark = screen.getByTestId("pane-1-span-highlight");
    expect(mark.textContent).toBe("Either party may terminate upon 30 days notice.");
  });
});
