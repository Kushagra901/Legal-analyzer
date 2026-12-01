/**
 * @file admin-audit.test.tsx
 * @description Verifies AdminPage renders timestamp and actor returned by /api/v1/admin/audit-logs.
 */

import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import AdminPage from "../page";
import { apiClient } from "@/lib/api";

const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
}));

vi.mock("@/lib/supabase", () => ({
  supabase: {
    auth: {
      getSession: vi.fn().mockResolvedValue({
        data: {
          session: {
            access_token: "jwt",
            user: { user_metadata: { role: "admin" }, app_metadata: {} },
          },
        },
      }),
    },
  },
}));

vi.mock("@/lib/api", () => ({
  apiClient: {
    getAuditLogs: vi.fn(),
  },
}));

describe("AdminPage audit log contract", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getAuditLogs).mockResolvedValue({
      items: [
        {
          id: "log-1",
          document_id: "doc-abc",
          action: "Document uploaded",
          user: "partner@firm.com",
          timestamp: "2026-12-01 10:15:00",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    });
  });

  it("displays actor and backend timestamp field without blank cells", async () => {
    render(<AdminPage />);

    await waitFor(() => {
      expect(screen.getByText("partner@firm.com")).toBeDefined();
      expect(screen.getByText("2026-12-01 10:15:00")).toBeDefined();
      expect(screen.getByText("Document uploaded")).toBeDefined();
    });
  });
});
