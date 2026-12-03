/**
 * @file outline-rail.test.tsx
 * @description Verifies OutlineRail section rendering, clause scroll selection, and batch simplify trigger.
 */

import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { OutlineRail } from "../outline-rail";
import { apiClient } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  apiClient: {
    getDocumentOutline: vi.fn(),
    getSimplifyStatus: vi.fn(),
    triggerSimplifyDocument: vi.fn(),
  },
}));

describe("OutlineRail", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getDocumentOutline).mockResolvedValue({
      document_id: "doc-1",
      total_reading_minutes: 6,
      sections: [
        {
          label: "Termination For Convenience",
          clause_ids: ["clause-10"],
          summary: "Either side can end the contract with 30 days notice.",
          severity: "medium",
          reading_minutes: 3,
          explanation_status: "verified",
        },
      ],
    });
    vi.mocked(apiClient.getSimplifyStatus).mockResolvedValue({
      state: "idle",
      done: 0,
      total: 1,
    });
    vi.mocked(apiClient.triggerSimplifyDocument).mockResolvedValue({
      task_id: "task-1",
      state: "queued",
      total: 1,
    });
  });

  afterEach(() => cleanup());

  it("renders outline sections with reading estimate and selects clause on click", async () => {
    const onSelectClause = vi.fn();
    render(<OutlineRail documentId="doc-1" onSelectClause={onSelectClause} />);

    await waitFor(() => {
      expect(screen.getByText("Termination For Convenience")).toBeDefined();
    });

    expect(screen.getByText("Estimated review time: 6 min")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: /Termination For Convenience/i }));
    expect(onSelectClause).toHaveBeenCalledWith("clause-10");
  });

  it("queues batch simplification cleanly when Simplify key clauses is clicked", async () => {
    render(<OutlineRail documentId="doc-1" />);

    await waitFor(() => {
      expect(screen.getByText("Termination For Convenience")).toBeDefined();
    });

    fireEvent.click(screen.getByRole("button", { name: "Simplify key clauses" }));

    await waitFor(() => {
      expect(apiClient.triggerSimplifyDocument).toHaveBeenCalledWith("doc-1");
      expect(screen.getByText(/Batch simplification: 0 of 1 \(queued\)/)).toBeDefined();
    });
  });
});
