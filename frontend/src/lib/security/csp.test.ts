import { describe, expect, it } from "vitest";

import { contentSecurityPolicy, originOf } from "./csp";

const LIVE = { nonce: "abc123", apiBaseUrl: "https://api.example.com/", development: false };

function directive(policy: string, name: string): string | undefined {
  return policy.split("; ").find((part) => part === name || part.startsWith(`${name} `));
}

describe("contentSecurityPolicy", () => {
  it("lets scripts run only with this request's nonce", () => {
    const scripts = directive(contentSecurityPolicy(LIVE), "script-src");
    expect(scripts).toBe("script-src 'self' 'nonce-abc123' 'strict-dynamic'");
    expect(scripts).not.toContain("unsafe-inline");
    expect(scripts).not.toContain("unsafe-eval");
  });

  it("lets the browser talk to this site and the API only", () => {
    expect(directive(contentSecurityPolicy(LIVE), "connect-src")).toBe(
      "connect-src 'self' https://api.example.com",
    );
  });

  it("uses the origin of the API address, never its path", () => {
    const policy = contentSecurityPolicy({ ...LIVE, apiBaseUrl: "https://api.example.com/v2/x" });
    expect(directive(policy, "connect-src")).toBe("connect-src 'self' https://api.example.com");
  });

  it("allows no other origin when the API address is not a URL", () => {
    for (const apiBaseUrl of ["", "api.example.com", "javascript:alert(1)", "'none'; x"]) {
      const policy = contentSecurityPolicy({ ...LIVE, apiBaseUrl });
      expect(directive(policy, "connect-src")).toBe("connect-src 'self'");
    }
  });

  it("refuses framing, plugins, a changed base address and forms sent elsewhere", () => {
    const policy = contentSecurityPolicy(LIVE);
    expect(directive(policy, "frame-ancestors")).toBe("frame-ancestors 'none'");
    expect(directive(policy, "object-src")).toBe("object-src 'none'");
    expect(directive(policy, "base-uri")).toBe("base-uri 'self'");
    expect(directive(policy, "form-action")).toBe("form-action 'self'");
    expect(directive(policy, "default-src")).toBe("default-src 'self'");
  });

  it("gives style sheets the nonce and allows the style attribute", () => {
    const policy = contentSecurityPolicy(LIVE);
    expect(directive(policy, "style-src")).toBe("style-src 'self' 'nonce-abc123'");
    expect(directive(policy, "style-src-attr")).toBe("style-src-attr 'unsafe-inline'");
  });

  it("asks for https everywhere only when the API is on https", () => {
    expect(contentSecurityPolicy(LIVE)).toContain("upgrade-insecure-requests");
    const local = contentSecurityPolicy({ ...LIVE, apiBaseUrl: "http://localhost:8000" });
    expect(local).not.toContain("upgrade-insecure-requests");
    expect(directive(local, "connect-src")).toBe("connect-src 'self' http://localhost:8000");
  });

  it("loosens only what next dev needs", () => {
    const policy = contentSecurityPolicy({ ...LIVE, development: true });
    expect(directive(policy, "script-src")).toBe(
      "script-src 'self' 'nonce-abc123' 'strict-dynamic' 'unsafe-eval'",
    );
    expect(directive(policy, "style-src")).toBe("style-src 'self' 'unsafe-inline'");
    expect(directive(policy, "frame-ancestors")).toBe("frame-ancestors 'none'");
  });

  it("is one header line", () => {
    expect(contentSecurityPolicy(LIVE)).not.toMatch(/[\r\n]/);
  });
});

describe("originOf", () => {
  it("reads the origin of an http or https address", () => {
    expect(originOf("https://api.example.com/")).toBe("https://api.example.com");
    expect(originOf("http://localhost:8000")).toBe("http://localhost:8000");
  });

  it("answers null for anything else", () => {
    expect(originOf("")).toBeNull();
    expect(originOf("/relative")).toBeNull();
    expect(originOf("ftp://example.com")).toBeNull();
    expect(originOf("data:text/html,x")).toBeNull();
  });
});
