// The API's counts of what it answers are read at the API's own port, and never through
// the proxy, which sends the API `/api/*` and `/v1/*` alone (ADR 0051). What only the
// whole stack shows: at the stack's one entry point, `/metrics`, and a few spellings of
// it, are the web app's 404, with nothing of the counts in them. Which paths the proxy
// sends the API is held by deploy/tests/test_proxy.py, and the counts themselves by
// apps/api/tests/test_metrics_api.py.
import { expect, test } from "./chat";

/** A family of the API's counts, which an answer that held them would name. */
const A_FAMILY = "actio_http_requests_total";

for (const path of ["/metrics", "/Metrics", "/metrics/", "/%6Detrics"]) {
  test(`the stack's entry point hands out none of the API's counts at ${path}`, async ({
    request,
  }) => {
    const response = await request.get(path);

    expect(response.status()).toBe(404);
    expect(await response.text()).not.toContain(A_FAMILY);
  });
}
