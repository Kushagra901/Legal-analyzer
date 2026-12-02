/**
 * @file document-chat-drawer.test.tsx
 * @description Verifies DocumentChatDrawer omits emojis, displays plain-text confidence, and surfaces errors.
 */

import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { DocumentChatDrawer } from "../document-chat-drawer";
import { apiClient } from "@/lib/api/client";

vi.mock("@/lib/api/client", () => ({
  apiClient: {
    getDocumentChatHistory: vi.fn(),
    sendDocumentChat: vi.fn(),
  },
}));

describe("DocumentChatDrawer UI compliance and error surfacing", () => {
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
});
