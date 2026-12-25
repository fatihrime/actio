import path from "node:path";

import type { NextConfig } from "next";

/** What a page may load, and from where: this server alone, whatever is on the page. An
 * answer is a model's text, and a part of the page that draws one can be made to name
 * another site's address, as a diagram's picture (ADR 0016, revision "a page asks no
 * other site for anything"). So a new feature that needs another site has to be given
 * it here, by name. */
function policy(): string {
  // `next dev` runs text as code, for React's errors to say where they come from.
  const development =
    process.env.NODE_ENV === "development" ? " 'unsafe-eval'" : "";
  return [
    "default-src 'self'",
    // Inline: Next.js writes scripts into every page, and so does the app, one
    // (lib/frame.ts). A nonce for each instead would have every page rendered anew at
    // each request. WebAssembly: Shiki's, in the worker that colours code.
    `script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'${development}`,
    // Inline: a diagram's drawing brings its styles with it.
    "style-src 'self' 'unsafe-inline'",
    // `data:`: a diagram that is downloaded as a PNG is drawn from such an address.
    "img-src 'self' data:",
    "object-src 'none'",
    // The three that `default-src` doesn't stand for. No page of the app shows another
    // in a frame, so no site may show one of its pages in one, this site included.
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

const nextConfig: NextConfig = {
  // Build a self-contained server (server.js plus only the files it needs) for the
  // container image. Trace from the repository root, where pnpm keeps the packages:
  // the server then lands in .next/standalone/apps/web/server.js.
  output: "standalone",
  outputFileTracingRoot: path.join(import.meta.dirname, "../.."),
  // No X-Powered-By header; the API hides its server header the same way.
  poweredByHeader: false,
  // With every file too, not the pages alone: a worker is held to the policy its own
  // script was sent with.
  headers: () => [
    {
      source: "/:path*",
      headers: [{ key: "Content-Security-Policy", value: policy() }],
    },
  ],
  // Don't let `next dev` write into the AGENTS.md here, which holds the web app's
  // conventions. The root AGENTS.md already points agents to the docs bundled with this
  // Next.js version.
  agentRules: false,
  turbopack: {
    rules: {
      // Tailwind CSS v4's native Turbopack loader, so no PostCSS config is needed.
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
};

export default nextConfig;
