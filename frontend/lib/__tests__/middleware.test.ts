/**
 * @file middleware.test.ts
 * @description Verifies Next.js route middleware blocks test-auth bypasses in production.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { NextRequest } from "next/server";

vi.mock("@supabase/ssr", () => ({
  createServerClient: () => ({
    auth: {
      getUser: vi.fn().mockResolvedValue({ data: { user: null } }),
    },
  }),
}));

describe("Next.js Auth Middleware Production Hardening", () => {
  const originalEnv = process.env.NODE_ENV;

  beforeEach(() => {
    vi.resetModules();
  });

  afterEach(() => {
    vi.stubEnv("NODE_ENV", originalEnv || "test");
  });

  it("blocks mock auth cookies and bypass headers when NODE_ENV is production", async () => {
    vi.stubEnv("NODE_ENV", "production");
    const { middleware } = await import("@/middleware");

    const req = new NextRequest("https://app.example.com/dashboard", {
      headers: {
        "x-test-bypass-auth": "true",
        cookie: "auth_token=mock-token; playwright_test_auth=true",
      },
    });

    const res = await middleware(req);
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toContain("/login?redirect=%2Fdashboard");
  });

  it("allows playwright test bypass only in non-production environments", async () => {
    vi.stubEnv("NODE_ENV", "test");
    const { middleware } = await import("@/middleware");

    const req = new NextRequest("http://localhost:3000/dashboard", {
      headers: {
        cookie: "playwright_test_auth=true",
      },
    });

    const res = await middleware(req);
    expect(res.status).toBe(200);
  });
});
