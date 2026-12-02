/**
 * @file contract-alignment.test.tsx
 * @description Verifies DocumentDetailPage maps backend clause severity and compliance_violations cleanly.
 */

import React, { Suspense } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import DocumentDetailPage from "@/app/(dashboard)/documents/[id]/page";
import { apiClient } from "@/lib/api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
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
    escalateDocument: vi.fn(),
    deleteDocument: vi.fn(),
  },
}));

describe("DocumentDetailPage API contract alignment", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getDocument).mockResolvedValue({
      document_id: "doc-contract-1",
      filename: "msa.pdf",
      status: "completed",
      extracted_text: "Provider indemnifies Client without cap.",
      analysis: {
        safety_score: 62,
        risk_level: "HIGH",
        summary: "Contains uncapped indemnity.",
        clauses: [
          {
            id: "clause-1",
            type: "Indemnification",
            text: "Provider indemnifies Client without cap.",
            severity: "HIGH",
            explanation: "Uncapped indemnity increases liability.",
          },
        ],
        citations: [],
        compliance_violations: ["Missing liability cap clause"],
      },
    });
  });

  it("renders high-risk styling from clause.severity and violations from compliance_violations", async () => {
    const paramsPromise = Promise.resolve({ id: "doc-contract-1" });
    await act(async () => {
      render(
        <Suspense fallback={<div>Loading...</div>}>
          <DocumentDetailPage params={paramsPromise} />
        </Suspense>
      );
    });

    await waitFor(() => {
      expect(screen.getByText("Indemnification")).toBeDefined();
    });

    const clauseHeading = screen.getByText("Indemnification");
    const clauseCard = clauseHeading.closest("div");
    expect(clauseCard?.className).toContain("bg-red-50");
    expect(clauseCard?.className).toContain("border-red-200");

    expect(
      screen.getByText("VIOLATION: Missing liability cap clause")
    ).toBeDefined();
  });
});
