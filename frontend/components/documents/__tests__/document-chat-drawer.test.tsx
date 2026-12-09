/**
 * @file document-chat-drawer.test.tsx
 * @description Verifies DocumentChatDrawer omits emojis, displays plain-text confidence, and surfaces errors.
 */

import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { DocumentChatDrawer } from "../document-chat-drawer";
import { apiClient } from "@/lib/api/client";

vi.mock("@/lib/api/client", () => ({
  apiClient: {
    getDocumentChatHistory: vi.fn(),
    sendDocumentChat: vi.fn(),
  },
}));

describe("DocumentChatDrawer UI compliance and error surfacing", () => {
  afterEach(() => cleanup());

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getDocumentChatHistory).mockResolvedValue([
      {
        id: "hist-1",
        role: "assistant",
        content: "The governing law is Delaware.",
        citations: [{ clause_type: "Governing Law", snippet: "laws of Delaware" }],
        confidence: "HIGH",
        created_at: "2026-12-01T12:00:00Z",
      },
    ]);
  });

  it("renders citations without emojis and shows plain-text confidence", async () => {
    render(<DocumentChatDrawer documentId="doc-1" />);

    await waitFor(() => {
      expect(screen.getByText("The governing law is Delaware.")).toBeDefined();
    });

    const citeButton = screen.getByRole("button", { name: "Governing Law" });
    expect(citeButton.textContent).toBe("Governing Law");
    expect(document.body.textContent).not.toContain("📍");
    expect(screen.getByText("Confidence: HIGH")).toBeDefined();
  });

  it("displays an inline error alert when sending a message fails", async () => {
    vi.mocked(apiClient.sendDocumentChat).mockRejectedValueOnce(
      new Error("Chat service unavailable")
    );

    render(<DocumentChatDrawer documentId="doc-1" />);

    await waitFor(() => {
      expect(screen.getByText("The governing law is Delaware.")).toBeDefined();
    });

    const input = screen.getByPlaceholderText("Ask a question about this contract...");
    fireEvent.change(input, { target: { value: "What is the liability cap?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("Chat service unavailable");
    });
  });

  it("renders citation verification labels, click highlights, grounding summary, and abstention note", async () => {
    vi.mocked(apiClient.getDocumentChatHistory).mockResolvedValueOnce([]);
    const onSelectSnippet = vi.fn();

    vi.mocked(apiClient.sendDocumentChat)
      .mockResolvedValueOnce({
        answer: "Payment is due within 30 days. Late balances incur fees.",
        citations: [
          {
            clause_type: "Payment",
            snippet: "Payment is due within 30 days",
            chunk_id: "chunk-1",
            verdict: "verified",
            support_score: 0.92,
          },
          {
            clause_type: "Late Fees",
            snippet: "Late balances incur fees after grace period",
            chunk_id: "chunk-2",
            verdict: "weak",
            support_score: 0.55,
          },
        ],
        confidence: "HIGH",
        grounding_score: 0.5,
        disclaimer: "This AI response assists document review and is not legal advice.",
      })
      .mockResolvedValueOnce({
        answer: "I can't find that in this document",
        citations: [],
        confidence: "LOW",
        grounding_score: 0.0,
        disclaimer: "This AI response assists document review and is not legal advice.",
      });

    render(<DocumentChatDrawer documentId="doc-1" onSelectSnippet={onSelectSnippet} />);

    await waitFor(() => {
      expect(screen.getByText("No conversation yet")).toBeDefined();
    });

    const input = screen.getByPlaceholderText("Ask a question about this contract...");
    fireEvent.change(input, { target: { value: "When is payment due?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(screen.getByText("Verified")).toBeDefined();
      expect(screen.getByText("Partial support")).toBeDefined();
      expect(screen.getByText("Grounding: 1 of 2 claims supported")).toBeDefined();
    });

    const partialBtn = screen.getByRole("button", { name: /Late Fees/i });
    fireEvent.click(partialBtn);
    expect(onSelectSnippet).toHaveBeenCalledWith("Late balances incur fees after grace period");

    fireEvent.change(input, { target: { value: "What is the termination penalty?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(screen.getByText("I can't find that in this document")).toBeDefined();
      expect(
        screen.getByText(
          "No retrieved excerpt verified a specific claim in the draft response, so unverified citations were withheld."
        )
      ).toBeDefined();
      expect(screen.getByText("Grounding: 0 of 1 claims supported")).toBeDefined();
    });
  });
});
