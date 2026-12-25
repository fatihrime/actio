// What the web app's server sends with everything it serves: the policy that keeps a
// page from asking another site for anything, whatever it shows (ADR 0016, revision "a
// page asks no other site for anything"). That a browser holds a page to it:
// e2e/answers.spec.ts.
import { afterEach, expect, test, vi } from "vitest";

import nextConfig from "./next.config";

afterEach(() => {
  vi.unstubAllEnvs();
});

/** The policy, and the paths it is sent with. */
async function policySent(): Promise<{ paths: string; policy: string[] }> {
  const rules = (await nextConfig.headers?.()) ?? [];
  expect(rules).toHaveLength(1);
  const [rule] = rules;
  expect(rule?.headers.map(({ key }) => key)).toEqual([
    "Content-Security-Policy",
  ]);
  return {
    paths: rule?.source ?? "",
    policy: rule?.headers[0]?.value.split("; ") ?? [],
  };
}

test("everything is sent with a policy that names no other site", async () => {
  // Word for word: each one looser than 'self' is there for a feature of the page
  // (next.config.ts), and another is added only on purpose, with the record.
  expect(await policySent()).toEqual({
    paths: "/:path*",
    policy: [
      "default-src 'self'",
      "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
      "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data:",
      "object-src 'none'",
      "base-uri 'self'",
      "form-action 'self'",
      "frame-ancestors 'none'",
    ],
  });
});

test("only the development server's pages may run text as code", async () => {
  vi.stubEnv("NODE_ENV", "development");
  const { policy } = await policySent();

  expect(policy).toContain(
    "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' 'unsafe-eval'",
  );
});
