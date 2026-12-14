// An answer whose model called the chat's tools holds each call as a part of its own
// (ADR 0068). The page draws nothing of a call yet, and must not break on one: a stored
// conversation with such an answer opens, an answer that streams its calls arrives, and
// each shows its thought and its words, with what it took under it, as any answer does.
// The recordings are the API's: a turn whose model called `current_time` twice, and
// answered in words after (`tools.sse`), and that conversation read back
// (`with_tools.json`).
import { screen, within } from "@testing-library/react";
import { expect, it } from "vitest";

import type { Conversation } from "@/lib/api/client";
import { fakeApi, json, streamed } from "@/tests/fake-api";
import { ask, open } from "@/tests/open";
import { recorded, RECORDED } from "@/tests/recorded";

const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";

/** What the recorded answer says, after its calls. */
const WORDS =
  "Echo: Tuesday, 10 November 2026, 21:00 in Asia/Tokyo (UTC+09:00)";
/** What it thought, before them. */
const THOUGHT = "They want the time in two places.";

/** What no element of the page may say: of the calls, their tool's name, an argument
 * the model gave, and what a call that wasn't run said. */
const OF_THE_CALLS = [
  /current_time/,
  /Mars\/Olympus_Mons/,
  /No time zone is called that/,
];

function withTools(): Conversation {
  return JSON.parse(recorded("with_tools.json")) as Conversation;
}

/** Whether the page says anything of the calls but in the question, whose directives
 * had the fake model make them. */
function saysTheCalls(): boolean {
  const asked = screen.getByRole("article", { name: "You" });
  return OF_THE_CALLS.some((said) =>
    screen.queryAllByText(said).some((element) => !asked.contains(element)),
  );
}

it("opens a stored answer with calls of the chat's tools on its words and its thought, and nothing of its calls", async () => {
  fakeApi().on(CONVERSATION, () => json(200, withTools()));
  open(`/c/${RECORDED.conversation}`);

  const answer = await screen.findByRole("article", { name: "Actio" });

  expect(await within(answer).findByText(WORDS)).toBeVisible();
  expect(within(answer).getByText(THOUGHT)).toBeInTheDocument();
  expect(
    await screen.findByRole("list", { name: "What this answer took" }),
  ).toBeVisible();
  expect(saysTheCalls()).toBe(false);
  // The turn completed: nothing is said of how it ended, and no other try is offered.
  expect(
    screen.queryByText("The model gave no answer."),
  ).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
});

it("shows an arriving answer's words after its calls, and nothing of the calls", async () => {
  fakeApi().on(TURNS, () => streamed("tools.sse"));
  const user = open();
  await screen.findByLabelText("Message");

  await ask(user, "What time is it on Mars, and in Tokyo?");

  const answer = await screen.findByRole("article", { name: "Actio" });
  expect(await within(answer).findByText(WORDS)).toBeVisible();
  expect(
    await screen.findByRole("list", { name: "What this answer took" }),
  ).toBeVisible();
  expect(saysTheCalls()).toBe(false);
});
