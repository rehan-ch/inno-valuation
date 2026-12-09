// The website's Content-Security-Policy (P8.02), built per request in src/proxy.ts.
//
// Scripts run only when they carry this request's nonce (Next.js puts it on its own
// scripts) or were loaded by one that does ('strict-dynamic'). So text that ever reached
// a page as markup could not run as a script. Everything else comes from this site, and
// the browser may talk to this site and the API only.

export interface CspOptions {
  /** This request's nonce. */
  nonce: string;
  /** The API's base URL (NEXT_PUBLIC_API_BASE_URL): the one other origin pages talk to. */
  apiBaseUrl: string;
  /** `next dev`: React needs eval for its error overlay, and styles arrive inline. */
  development: boolean;
}

/** The origin of `url`, or null when it is not an absolute http(s) URL. */
export function originOf(url: string): string | null {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.origin : null;
  } catch {
    return null;
  }
}

export function contentSecurityPolicy({ nonce, apiBaseUrl, development }: CspOptions): string {
  const api = originOf(apiBaseUrl);
  const directives: string[] = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${development ? " 'unsafe-eval'" : ""}`,
    // Style sheets are files of this site. In development they are injected inline.
    `style-src 'self' ${development ? "'unsafe-inline'" : `'nonce-${nonce}'`}`,
    // The style attribute, which the compass and the bars use for sizes and colours.
    // An attribute cannot load or run anything.
    "style-src-attr 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self'",
    `connect-src 'self'${api ? ` ${api}` : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];
  // Only a site whose API is on https can promise that nothing is fetched over http.
  // Locally the API is http://localhost and this would break every call to it.
  if (api?.startsWith("https://")) {
    directives.push("upgrade-insecure-requests");
  }
  return directives.join("; ");
}
