import type { NextConfig } from "next";

// Security headers that are the same on every response (P8.02). The Content-Security-Policy
// changes per request (it carries a nonce) and is set in src/proxy.ts.
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  // Older browsers; newer ones follow frame-ancestors in the content policy.
  { key: "X-Frame-Options", value: "DENY" },
  // Another site learns which site a visitor came from, never which page.
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // The app uses none of these, so no script on its pages may either.
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
  },
];

// Only a production build is served over https. One year, as browsers' guidance asks; no
// "preload", which is a separate and hard to reverse decision about the whole domain.
const httpsOnly = {
  key: "Strict-Transport-Security",
  value: "max-age=31536000; includeSubDomains",
};

const nextConfig: NextConfig = {
  // A self-contained server in .next/standalone, which the Docker image runs (P8.04).
  output: "standalone",
  // The server does not say what it is built with.
  poweredByHeader: false,
  async headers() {
    const production = process.env.NODE_ENV === "production";
    return [
      {
        source: "/:path*",
        headers: production ? [...securityHeaders, httpsOnly] : securityHeaders,
      },
    ];
  },
};

export default nextConfig;
