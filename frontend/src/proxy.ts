import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { apiBaseUrl } from "@/lib/api/client";
import { contentSecurityPolicy } from "@/lib/security/csp";

// Runs before every page is rendered (P8.02): makes this request's nonce and sets the
// Content-Security-Policy on the request, where Next.js reads the nonce for its own
// scripts, and on the response, where the browser enforces it. The headers that are the
// same for every response are in next.config.ts.
export function proxy(request: NextRequest): NextResponse {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const policy = contentSecurityPolicy({
    nonce,
    apiBaseUrl: apiBaseUrl(),
    development: process.env.NODE_ENV === "development",
  });

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", policy);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: [
    {
      // Pages only: built files and images need no policy of their own, and a prefetch
      // is rendered again, with its own nonce, when the visitor follows the link.
      source: "/((?!_next/static|_next/image|favicon.ico|icon.png).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
