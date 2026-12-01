import type { NextConfig } from "next";
import { withSentryConfig } from "@sentry/nextjs/config";

const backendUrl = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const nextConfig: NextConfig = {
  turbopack: {},
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${backendUrl}/api/v1/:path*`,
      },
    ];
  },
};


export default withSentryConfig(nextConfig, {
  silent: true,
});

