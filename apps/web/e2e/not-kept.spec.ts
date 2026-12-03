// Nothing the API answers may be kept: every response of the API's says
// `Cache-Control: no-store` (ADR 0009, revision "no answer of the API's is kept"). What
// only the whole stack and a real browser show: the page's own requests say it through
// the proxy, the turn's stream among them, and the browser has kept none of them. Before,
// Chromium answered a request for the list of conversations from its own cache alone.
// Which responses of the API's say it is held by apps/api/tests/test_no_store.py.
import type { Response } from "@playwright/test";

import { expect, test } from "./chat";

const QUESTION = "Is anything kept?";

/** The lines of `Cache-Control` among `headers`, each as it came. */
function cacheControl(headers: { name: string; value: string }[]): string[] {
  return headers
    .filter(({ name }) => name.toLowerCase() === "cache-control")
    .map(({ value }) => value);
}

/** A response as a request names it, such as `GET /api/usage`. */
function named(response: Response): string {
  return `${response.request().method()} ${new URL(response.url()).pathname}`;
}

test("every answer of the API says that nothing may keep it, and the browser keeps none of what the page read", async ({
  chat,
  page,
  request,
}) => {
  const read: Response[] = [];
  page.on("response", (response) => {
    if (new URL(response.url()).pathname.startsWith("/api/")) {
      read.push(response);
    }
  });

  await chat.open();
  await chat.ask(QUESTION);
  await expect(chat.answers).toHaveText(`Echo: ${QUESTION}`);
  await chat.answered();

  // The list of conversations, which is asked again below, and the turn's stream.
  expect(read.map(named)).toContain("GET /api/conversations");
  expect(
    read.some(
      (response) =>
        response.request().method() === "POST" &&
        response.url().endsWith("/turns"),
    ),
  ).toBe(true);
  for (const response of read) {
    expect(
      cacheControl(await response.headersArray()),
      named(response),
    ).toEqual(["no-store"]);
  }

  // The browser has nothing of its own to answer the list with: it kept nothing.
  const fromItsCache = await page.evaluate(async () => {
    try {
      const response = await fetch("/api/conversations", {
        cache: "only-if-cached",
        mode: "same-origin",
      });
      return `answered ${String(response.status)}`;
    } catch {
      return "refused";
    }
  });
  expect(fromItsCache).toBe("refused");

  // A program's request with no key, refused at the gateway, says it too.
  const refused = await request.get("/v1/models");
  expect(refused.status()).toBe(401);
  expect(cacheControl(refused.headersArray())).toEqual(["no-store"]);
});
