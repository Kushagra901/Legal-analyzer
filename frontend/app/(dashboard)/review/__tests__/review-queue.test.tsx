/**
 * @file review-queue.test.tsx
 * @description Verifies ReviewQueuePage targets the exact clause UID even under severity filters.
 */

import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ReviewQueuePage from "../page";
import { apiClient } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  apiClient: {
    getDocuments: vi.fn(),
    getDocument: vi.fn(),
    getDocumentReviews: vi.fn(),
    createOrUpdateClauseReview: vi.fn(),
  },
}));

describe("ReviewQueuePage filtered mutation safety", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getDocuments).mockResolvedValue({
      items: [{ document_id: "doc-1", filename: "msa.pdf", status: "completed" }],
      total: 1,
      limit: 50,
      offset: 0,
    });
    vi.mocked(apiClient.getDocument).mockResolvedValue({
      document_id: "doc-1",
      filename: "msa.pdf",
      status: "completed",
      analysis: {
        clauses: [
          {
            id: "clause-low-1",
            type: "Governing Law",
            text: "Governed by Delaware law.",
            severity: "LOW",
          },
          {
            id: "clause-high-2",
            type: "Unlimited Indemnity",
            text: "Customer assumes unlimited liability.",
            severity: "HIGH",
          },
        ],
      },
    });
    vi.mocked(apiClient.getDocumentReviews).mockResolvedValue([]);
    vi.mocked(apiClient.createOrUpdateClauseReview).mockResolvedValue({
      id: "rev-1",
      clause_id: "clause-high-2",
      document_id: "doc-1",
      user_id: "user-1",
      decision: "redline_flagged",
      note: "",
      reviewed_at: "2026-12-01T00:00:00Z",
    });
  });

  it("submits review action for the filtered HIGH clause rather than index 0 (LOW clause)", async () => {
    render(<ReviewQueuePage />);

    await waitFor(() => {
      expect(screen.getByText("Unlimited Indemnity")).toBeDefined();
    });

    // Activate HIGH severity filter so clause-high-2 renders at filtered index 0
    fireEvent.click(screen.getByRole("button", { name: "HIGH" }));
    expect(screen.queryByText("Governing Law")).toBeNull();
    expect(screen.getByText("Unlimited Indemnity")).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Flag for Redline" }));

    await waitFor(() => {
      expect(apiClient.createOrUpdateClauseReview).toHaveBeenCalledWith(
        "doc-1",
        "clause-high-2",
        { decision: "redline_flagged", note: "" }
      );
    });
  });
});
