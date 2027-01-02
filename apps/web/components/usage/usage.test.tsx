// The usage limits in the page, driven as a person would: the meter under the list of
// conversations, what happens when a limit is reached, the model that costs nothing,
// another plan while a limit is held, and the warnings on the way there.
//
// Against the fake API (tests/fake-api.ts). A question at a limit is answered with the
// refusal the API was recorded giving (`limit_reached.json`): reached in a session
// that starts over five hours after noon, with one model, `local`, that costs nothing.
import { act, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Usage } from "@/lib/api/client";
import {
  clockAt,
  HOUR,
  MINUTE,
  SECOND,
  timersByHand,
  timersPass,
} from "@/tests/clock";
import {
  account,
  fakeApi,
  freeModel,
  GUEST,
  json,
  later,
  model,
  problem,
  refused,
  streamed,
  usage,
  usageWindow,
} from "@/tests/fake-api";
import type { Answer, FakeApi } from "@/tests/fake-api";
import { ask, open, windowIs } from "@/tests/open";

const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";
const USAGE = "GET /api/usage";
const MODELS = "GET /api/models";
const LIMIT = "limit_reached.json";
const SECOND_ANSWER = "01900000-0000-7000-8000-000000000004";

const REACHED = "You’ve reached your usage limit for this session.";
/** How long the page may take to notice that the clock was moved: it looks at least
 * once a second. */
const SOON = { timeout: 3000 };

/** What the API says of a conversation whose first question it refused. */
const missing = () => problem(404, "No such conversation.");
/** An installation that offers a second model, which costs nothing. */
const withFreeModel = () =>
  json(200, { default: "standard", models: [model(), freeModel()] });

function meter(name: string): HTMLElement {
  return screen.getByRole("meter", { name });
}

function box(): HTMLElement {
  return screen.getByLabelText("Message");
}

function send(): HTMLElement {
  return screen.getByRole("button", { name: "Send" });
}

/** Wait until the words of a refused question are back in the box. */
async function backInTheBox(words: string): Promise<void> {
  await waitFor(() => {
    expect(box()).toHaveValue(words);
  });
}

describe("the usage meter", () => {
  it("shows how much of each limit is used, and when it resets", async () => {
    clockAt();
    fakeApi().on(USAGE, () =>
      json(
        200,
        usage([
          usageWindow("session", {
            used: 10_500,
            resets_at: "2026-11-10T14:30:00Z",
          }),
          usageWindow("week", { used: 12_999 }),
        ]),
      ),
    );

    open();

    const region = await screen.findByRole("region", { name: "Usage" });
    expect(within(region).getByText("Guest plan")).toBeInTheDocument();
    expect(meter("Session")).toHaveAttribute("aria-valuenow", "42");
    expect(meter("Session")).toHaveAttribute("aria-valuetext", "42% used");
    expect(within(region).getByText("42% used")).toBeInTheDocument();
    expect(
      within(region).getByText(/^Resets at 2:30\sPM$/),
    ).toBeInTheDocument();
    // Rounded down: a limit isn't nearer than it is.
    expect(meter("Week")).toHaveAttribute("aria-valuetext", "12% used");
    expect(
      within(region).getByText(/^Resets on Mon, Nov 16, 12:00\sAM$/),
    ).toBeInTheDocument();
  });

  it("says the credits used of each limit too, as the API counted them, between its bar and when it resets", async () => {
    clockAt();
    fakeApi().on(USAGE, () =>
      json(
        200,
        usage([
          // What is held for answers under way isn't used yet, and isn't said.
          usageWindow("session", { used: 612, limit: 50_000, reserved: 300 }),
          // The last answer may pass the limit a little.
          usageWindow("week", { used: 1_000_250, limit: 1_000_000 }),
        ]),
      ),
    );

    open();

    const region = await screen.findByRole("region", { name: "Usage" });
    const session = within(region).getByText("612 of 50,000 credits");
    expect(session.previousElementSibling).toBe(meter("Session"));
    expect(session.nextElementSibling).toHaveTextContent(
      "Starts with your next question",
    );
    const week = within(region).getByText("1,000,250 of 1,000,000 credits");
    expect(week.previousElementSibling).toBe(meter("Week"));
    expect(week.nextElementSibling).toHaveTextContent(/^Resets on /);
    // The share is said as before, and is all that the meter itself says.
    expect(meter("Session")).toHaveAttribute("aria-valuetext", "1% used");
    expect(within(region).getByText("1% used")).toBeInTheDocument();
    expect(meter("Week")).toHaveAttribute("aria-valuetext", "100% used");
  });

  it("says a limit of one credit in the singular", async () => {
    fakeApi().on(USAGE, () =>
      json(200, usage([usageWindow("session", { limit: 1 })])),
    );

    open();

    expect(await screen.findByText("0 of 1 credit")).toBeInTheDocument();
  });

  it("says that a session starts with the next question", async () => {
    fakeApi();

    open();

    const region = await screen.findByRole("region", { name: "Usage" });
    expect(meter("Session")).toHaveAttribute("aria-valuetext", "0% used");
    expect(
      within(region).getByText("Starts with your next question"),
    ).toBeInTheDocument();
  });

  it("doesn't call a little nothing", async () => {
    fakeApi().on(USAGE, () =>
      json(200, usage([usageWindow("session", { used: 118 })])),
    );

    open();

    expect(await screen.findByText("under 1% used")).toBeInTheDocument();
    expect(meter("Session")).toHaveAttribute("aria-valuenow", "0");
  });

  it("is read again when an answer has ended", async () => {
    const api = fakeApi()
      .on(TURNS, () => streamed("answer.sse"))
      .on(
        USAGE,
        () => json(200, usage()),
        () =>
          json(
            200,
            usage([
              usageWindow("session", {
                used: 2_500,
                resets_at: "2026-11-10T17:00:00Z",
              }),
              usageWindow("week", { used: 2_500 }),
            ]),
          ),
      );
    const user = open();
    await screen.findByRole("region", { name: "Usage" });

    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");

    await waitFor(() => {
      expect(meter("Session")).toHaveAttribute("aria-valuetext", "10% used");
    });
    expect(meter("Week")).toHaveAttribute("aria-valuetext", "2% used");
    // Once to begin with, and once for the turn: not at every piece of the answer.
    expect(api.to(USAGE)).toHaveLength(2);
  });

  it("is read again when a window starts over", async () => {
    const clock = clockAt();
    fakeApi().on(
      USAGE,
      () =>
        json(
          200,
          usage([
            usageWindow("session", {
              used: 20_000,
              resets_at: "2026-11-10T12:00:01Z",
            }),
            usageWindow("week", { used: 20_000 }),
          ]),
        ),
      () => json(200, usage([usageWindow("session"), usageWindow("week")])),
    );
    open();
    await screen.findByRole("region", { name: "Usage" });
    expect(meter("Session")).toHaveAttribute("aria-valuetext", "80% used");

    clock.advance(2 * SECOND);

    await waitFor(() => {
      expect(meter("Session")).toHaveAttribute("aria-valuetext", "0% used");
    }, SOON);
    expect(
      screen.getByText("Starts with your next question"),
    ).toBeInTheDocument();
  });

  it("goes when the plan has no limits", async () => {
    fakeApi()
      .on(TURNS, () => streamed("answer.sse"))
      .on(
        USAGE,
        () => json(200, usage()),
        () => json(200, usage([])),
      );
    const user = open();
    await screen.findByRole("region", { name: "Usage" });

    await ask(user, "Why is the sky blue?");

    await waitFor(() => {
      expect(
        screen.queryByRole("region", { name: "Usage" }),
      ).not.toBeInTheDocument();
    });
  });

  it("says so quietly when the usage can't be read, and the chat goes on", async () => {
    fakeApi()
      .on(TURNS, () => streamed("answer.sse"))
      .on(USAGE, () =>
        problem(
          503,
          "Usage can't be counted right now. Try again in a moment.",
        ),
      );
    const user = open();

    expect(
      await screen.findByText("Your usage can’t be read right now."),
    ).toBeInTheDocument();
    for (const name of ["Session", "Week"]) {
      expect(screen.queryByRole("meter", { name })).not.toBeInTheDocument();
    }

    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
  });

  it("is read anew for the account a guest becomes", async () => {
    fakeApi()
      .on("POST /api/account", () => json(201, account({ id: GUEST.id })))
      .on(
        USAGE,
        () => json(200, usage()),
        () =>
          json(200, {
            plan: { id: "free", title: "Free" },
            windows: [
              usageWindow("session", { limit: 100_000 }),
              usageWindow("week", { limit: 600_000 }),
            ],
          }),
      );
    const user = open();
    await screen.findByText("Guest plan");

    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Sign up" }),
    );
    await user.type(
      await screen.findByLabelText("Email address"),
      "ada@example.com",
    );
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(
      within(screen.getByRole("main")).getByRole("button", { name: "Sign up" }),
    );

    // The same account, by its id: what was read for the guest's session is not
    // shown in the account's.
    expect(await screen.findByText("Free plan")).toBeInTheDocument();
    expect(screen.queryByText("Guest plan")).not.toBeInTheDocument();
  });
});

describe("a usage limit that is reached", () => {
  it("says which limit, when it resets and how long that is, and sends nothing meanwhile", async () => {
    clockAt();
    const api = fakeApi()
      .on(TURNS, () => refused(LIMIT, { alternatives: [] }))
      .on(CONVERSATION, missing);
    const user = open();

    await ask(user, "Why is the sky blue?");

    // Said once, as a status. The time left is a timer beside it, which changes
    // without being said again.
    expect(await screen.findByText(REACHED)).toHaveAttribute("role", "status");
    expect(screen.getByText(/It resets at 5:00\sPM,/)).toBeInTheDocument();
    expect(screen.getByRole("timer")).toHaveTextContent(/^in 5 hours$/);
    // The question was never asked: its words are back in the box, for later.
    await backInTheBox("Why is the sky blue?");
    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute("title", "You’ve reached your usage limit.");
    await user.type(box(), "{Enter}");
    expect(api.to(TURNS)).toHaveLength(1);
    // It isn't this question's problem alone: there is nothing to dismiss, and here
    // no other model to choose.
    expect(
      screen.queryByRole("button", { name: "Dismiss" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Use / }),
    ).not.toBeInTheDocument();
  });

  it("counts down", async () => {
    const clock = clockAt();
    fakeApi()
      .on(TURNS, () => refused(LIMIT))
      .on(CONVERSATION, missing);
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText(REACHED);

    clock.advance(61 * MINUTE);

    await waitFor(() => {
      expect(screen.getByRole("timer")).toHaveTextContent(
        /^in 3 hours 59 minutes$/,
      );
    }, SOON);
    expect(screen.getByText(/It resets at 5:00\sPM,/)).toBeInTheDocument();
  });

  it("is over when the limit has started over, and questions are taken again", async () => {
    const clock = clockAt();
    const api = fakeApi()
      .on(
        TURNS,
        // The session starts over in a second.
        () => refused(LIMIT, { retry_after: 1 }),
        () => streamed("answer.sse"),
      )
      .on(CONVERSATION, missing);
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText(REACHED);
    await backInTheBox("Why is the sky blue?");
    const read = api.to(USAGE).length;

    clock.advance(2 * SECOND);

    await waitFor(() => {
      expect(screen.queryByText(REACHED)).not.toBeInTheDocument();
    }, SOON);
    expect(api.to(USAGE).length).toBeGreaterThan(read); // the counts, read again
    await user.click(send());
    expect(
      await screen.findByText("Echo: Why is the sky blue?"),
    ).toBeInTheDocument();
  });

  it("holds for every conversation, not only the one that met it", async () => {
    clockAt();
    const api = fakeApi()
      .on(TURNS, () => refused(LIMIT))
      .on(CONVERSATION, missing);
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText(REACHED);
    await backInTheBox("Why is the sky blue?");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await user.type(box(), "And in another conversation?{Enter}");

    expect(screen.getByText(REACHED)).toBeInTheDocument();
    expect(send()).toBeDisabled();
    expect(api.to(TURNS)).toHaveLength(1);
  });

  it("is the session's: whoever logs in isn't held to the guest's limit", async () => {
    clockAt();
    fakeApi()
      .on(TURNS, () => refused(LIMIT))
      .on(CONVERSATION, missing)
      .on("POST /api/session", () => json(200, account()));
    const user = open();
    await ask(user, "Why is the sky blue?");
    await screen.findByText(REACHED);

    await user.click(
      within(screen.getByRole("banner")).getByRole("link", { name: "Log in" }),
    );
    await user.type(
      await screen.findByLabelText("Email address"),
      "ada@example.com",
    );
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(
      within(screen.getByRole("main")).getByRole("button", { name: "Log in" }),
    );

    await user.type(await screen.findByLabelText("Message"), "Hello again");
    expect(screen.queryByText(REACHED)).not.toBeInTheDocument();
    expect(send()).toBeEnabled();
  });

  it("isn't taken for a question that is too large for the plan", async () => {
    const tooLarge =
      "This message alone needs more than your plan allows in a session.";
    fakeApi()
      .on(TURNS, () =>
        refused(LIMIT, {
          detail: tooLarge,
          retry_after: undefined,
          resets_at: null,
        }),
      )
      .on(CONVERSATION, missing);
    const user = open();

    await ask(user, "Why is the sky blue?");

    // No waiting helps this question. It is said, and the next one can be sent.
    expect(await screen.findByText(tooLarge)).toBeInTheDocument();
    expect(screen.queryByRole("timer")).not.toBeInTheDocument();
    await backInTheBox("Why is the sky blue?");
    expect(send()).toBeEnabled();
    expect(screen.getByRole("button", { name: "Dismiss" })).toBeInTheDocument();
  });

  it("isn't taken for as many answers being written as the plan allows at once", async () => {
    // What the API says then: no window, and no time to wait, since nobody knows when
    // an answer ends.
    const atOnce =
      "2 answers are already being written for you, as many as your plan allows at once. Wait for one to finish, or stop one.";
    const api = fakeApi()
      .on(TURNS, () => problem(429, atOnce, { at_once: 2 }))
      .on(CONVERSATION, missing);
    const user = open();

    await ask(user, "Why is the sky blue?");

    // In the API's words, as that question's own problem: once an answer ends, or is
    // stopped, it can be sent again.
    expect(await screen.findByText(atOnce)).toBeInTheDocument();
    await backInTheBox("Why is the sky blue?");
    expect(screen.queryByText(/usage limit/)).not.toBeInTheDocument();
    expect(screen.queryByRole("timer")).not.toBeInTheDocument();
    expect(send()).toBeEnabled();
    expect(screen.getByRole("button", { name: "Dismiss" })).toBeInTheDocument();
    expect(api.to(TURNS)).toHaveLength(1);
  });

  it("isn't taken for no model having budget left for the question", async () => {
    // What the API says then (`no_budget.json`): a time to wait and the model asked,
    // and no window. An installation's provider is at its limit, not the plan: the
    // chat counts that wait down itself, of the model asked, by its title
    // (components/chat/refused-for-now.test.tsx).
    clockAt();
    const api = fakeApi()
      .on(TURNS, () => refused("no_budget.json"))
      .on(CONVERSATION, missing);
    const user = open();

    await ask(user, "Why is the sky blue?");

    expect(
      await screen.findByText("Qwen 3.5 4B can’t take this message right now."),
    ).toBeInTheDocument();
    await backInTheBox("Why is the sky blue?");
    // Nothing of a usage limit is said, and the question can be sent again at once.
    expect(screen.queryByText(/usage limit/)).not.toBeInTheDocument();
    expect(send()).toBeEnabled();
    expect(send()).not.toHaveAttribute("title");
    expect(api.to(TURNS)).toHaveLength(1);
  });
});

describe("a model that costs nothing", () => {
  it("is offered at the limit, and answers from then on", async () => {
    clockAt();
    const api = fakeApi()
      .on(MODELS, withFreeModel)
      .on(
        TURNS,
        () => refused(LIMIT),
        () => streamed("answer.sse"),
        () => streamed("cut_off.sse", SECOND_ANSWER),
      )
      .on(CONVERSATION, missing);
    const user = open();
    await ask(user, "Why is the sky blue?");

    await user.click(
      await screen.findByRole("button", { name: "Use Local (free)" }),
    );

    // The keyboard is where the refused question waits to be sent.
    expect(box()).toHaveFocus();
    expect(screen.getByText("Local is answering, at no cost.")).toHaveAttribute(
      "role",
      "status",
    );
    expect(
      screen.getByText(
        /You’ve reached your usage limit for this session\. It resets at 5:00\sPM,/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Answered by Local, which runs on this installation."),
    ).toBeInTheDocument();
    // The model that stands in can't reason, so the switch for it is gone.
    expect(
      screen.queryByLabelText("Think before answering"),
    ).not.toBeInTheDocument();
    await backInTheBox("Why is the sky blue?");

    await user.type(box(), "{Enter}");
    await screen.findByText("Echo: Why is the sky blue?");
    await ask(user, "Count to five.");
    await screen.findByText("One, two, three");

    const [first, second, third] = api.to(TURNS);
    expect(first?.body).not.toHaveProperty("model"); // the usual one: none named
    expect(second?.body).toMatchObject({ model: "local", thinking: false });
    expect(third?.body).toMatchObject({ model: "local" });
  });

  it("isn't offered when the installation no longer has it", async () => {
    clockAt();
    // The refusal names `local`, and the list of models doesn't.
    fakeApi()
      .on(TURNS, () => refused(LIMIT))
      .on(CONVERSATION, missing);
    const user = open();

    await ask(user, "Why is the sky blue?");

    await screen.findByText(REACHED);
    expect(
      screen.queryByRole("button", { name: /^Use / }),
    ).not.toBeInTheDocument();
    expect(send()).toBeDisabled();
  });

  it("gives way to the usual model when the limit has started over", async () => {
    const clock = clockAt();
    const api = fakeApi()
      .on(MODELS, withFreeModel)
      .on(
        TURNS,
        () => refused(LIMIT, { retry_after: 1 }),
        () => streamed("answer.sse"),
      )
      .on(CONVERSATION, missing);
    const user = open();
    await ask(user, "Why is the sky blue?");
    await user.click(
      await screen.findByRole("button", { name: "Use Local (free)" }),
    );
    await screen.findByText("Local is answering, at no cost.");
    await backInTheBox("Why is the sky blue?");

    clock.advance(2 * SECOND);

    await waitFor(() => {
      expect(
        screen.queryByText("Local is answering, at no cost."),
      ).not.toBeInTheDocument();
    }, SOON);
    expect(
      screen.getByText(
        "Answered by Qwen 3.5 4B, which runs on this installation.",
      ),
    ).toBeInTheDocument();
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(api.to(TURNS)[1]?.body).not.toHaveProperty("model");
  });
});

// The notice's buttons go with it, and would leave the keyboard on nothing (ADR 0015,
// revision "the keyboard goes on where what it was on is turned off or leaves the page").
// That the notice goes when another plan is read is the next part's, and where the keyboard
// is then too.
describe("the notice of a limit that has started over", () => {
  const carryOn = () =>
    screen.getByRole("button", { name: "Use Local (free)" });

  /** The page, with its first question refused at a limit that ends in a second, by a clock
   * that stands still. */
  async function atTheLimit({ strict = false } = {}) {
    const clock = clockAt();
    fakeApi()
      .on(MODELS, withFreeModel)
      .on(TURNS, () => refused(LIMIT, { retry_after: 1 }))
      .on(CONVERSATION, missing);
    const user = open("/", { strict });
    await ask(user, "Why is the sky blue?");
    await screen.findByText(REACHED);
    await backInTheBox("Why is the sky blue?");
    return { clock, user };
  }

  async function gone(): Promise<void> {
    await waitFor(() => {
      expect(screen.queryByText(REACHED)).not.toBeInTheDocument();
    }, SOON);
  }

  it.each([
    ["", false],
    [", in StrictMode as in development", true],
  ])(
    "leaves the keyboard on the box, where it was on its button%s",
    async (_, strict) => {
      const { clock } = await atTheLimit({ strict });
      act(() => {
        carryOn().focus();
      });

      clock.advance(2 * SECOND);

      await gone();
      expect(box()).toHaveFocus();
    },
  );

  it("does so in a conversation too that was opened at the limit", async () => {
    const { clock, user } = await atTheLimit();
    await user.click(screen.getByRole("button", { name: "New chat" }));
    act(() => {
      carryOn().focus();
    });

    clock.advance(2 * SECOND);

    await gone();
    expect(box()).toHaveFocus();
  });

  it.each([
    { on: "another button", element: () => screen.getByText("New chat") },
    { on: "nothing", element: () => document.body },
  ])("leaves it on $on, where its reader had it", async ({ element }) => {
    const { clock } = await atTheLimit();
    act(() => {
      box().blur();
      element().focus();
    });

    clock.advance(2 * SECOND);

    await gone();
    expect(element()).toHaveFocus();
  });
});

/** Another plan than the guest's, with the same limits: only its id and title differ. */
const ANOTHER_PLAN = usage(undefined, {
  plan: { id: "dev", title: "Developer" },
});

/** Give the page a turn with what has arrived: whatever it does with it, it has done. */
async function settled(): Promise<void> {
  await act(async () => {
    await new Promise((done) => {
      setTimeout(done, 20);
    });
  });
}

/** A minute goes by, and what it brings is on the page. The waits are the test's to move
 * (`timersByHand`). */
async function aMinutePasses(): Promise<void> {
  await timersPass(MINUTE);
  await settled();
}

/** Wait until the page has read the usage `count` times, and no more, and has heard what
 * the last said. */
async function hasReadUsage(api: FakeApi, count: number): Promise<void> {
  await waitFor(() => {
    expect(api.to(USAGE)).toHaveLength(count);
  });
  await settled();
  expect(api.to(USAGE)).toHaveLength(count);
}

/** How often the page has read the usage once a question of its first conversation was
 * refused at a limit: as it was opened, as the turn ended, and as the limit was told. */
const READ_BY_THEN = 3;

/** The page of someone whose question was refused at the session's limit, every read of
 * the usage in, and the page's waits the test's to move. The usage says `before` until
 * the question is refused, and `under` from then on, until the test has it answer
 * otherwise (`usageAnswers`). `then` answers the questions after that one. */
async function heldAtTheLimit({
  under = usage(),
  before = under,
  then = [],
  offers,
}: {
  under?: Usage;
  before?: Usage;
  then?: Answer[];
  offers?: Answer;
} = {}): Promise<{
  api: FakeApi;
  user: UserEvent;
  usageAnswers: (answer: () => Response) => void;
}> {
  timersByHand();
  let answer = () => json(200, before);
  const api = fakeApi()
    .on(USAGE, () => answer())
    .on(
      TURNS,
      () => {
        answer = () => json(200, under);
        return refused(LIMIT);
      },
      ...then,
    )
    .on(CONVERSATION, missing);
  if (offers !== undefined) {
    api.on(MODELS, offers);
  }
  const user = open();
  await screen.findByText(`${before.plan.title} plan`);
  await ask(user, "Why is the sky blue?");
  await screen.findByText(REACHED);
  await backInTheBox("Why is the sky blue?");
  await hasReadUsage(api, READ_BY_THEN);
  return {
    api,
    user,
    usageAnswers: (next) => {
      answer = next;
    },
  };
}

/** The limit is held: said, and nothing is sent. */
async function expectHeld(api: FakeApi, user: UserEvent): Promise<void> {
  const asked = api.to(TURNS).length;
  expect(screen.getByText(REACHED)).toBeInTheDocument();
  expect(send()).toBeDisabled();
  await user.type(box(), "{Enter}");
  expect(api.to(TURNS)).toHaveLength(asked);
}

/** The limit is let go: nothing is said of it, and a question can be sent. */
async function expectLetGo(): Promise<void> {
  await waitFor(() => {
    expect(screen.queryByText(REACHED)).not.toBeInTheDocument();
  });
  expect(screen.queryByRole("timer")).not.toBeInTheDocument();
  expect(send()).toBeEnabled();
}

describe("a usage limit that is held, and another plan", () => {
  it.each([
    { what: "another plan", under: usage(), now: ANOTHER_PLAN },
    {
      what: "more allowed in that window, by the same plan",
      under: usage(),
      now: usage([
        usageWindow("session", { limit: 50_000 }),
        usageWindow("week"),
      ]),
    },
    {
      // The page can't rank plans: what the refusal was said under no longer holds.
      what: "less allowed in that window, by the same plan",
      under: usage(),
      now: usage([
        usageWindow("session", { limit: 10_000 }),
        usageWindow("week"),
      ]),
    },
    {
      what: "no such window any more in the same plan",
      under: usage(),
      now: usage([usageWindow("week")]),
    },
    {
      what: "such a window in the same plan, which had none",
      under: usage([usageWindow("week")]),
      now: usage(),
    },
  ])(
    "is let go when a read of the usage names $what: the question is still in the box, and is asked when it is sent",
    async ({ under, now }) => {
      const { api, user, usageAnswers } = await heldAtTheLimit({
        under,
        then: [() => streamed("answer.sse")],
      });
      await expectHeld(api, user);

      usageAnswers(() => json(200, now));
      await aMinutePasses();

      await expectLetGo();
      // Nobody sent it meanwhile.
      expect(box()).toHaveValue("Why is the sky blue?");
      expect(api.to(TURNS)).toHaveLength(1);
      await user.type(box(), "{Enter}");
      expect(
        await screen.findByText("Echo: Why is the sky blue?"),
      ).toBeInTheDocument();
      expect(api.to(TURNS)).toHaveLength(2);
      expect(api.to(TURNS)[1]?.body).not.toHaveProperty("model");
    },
  );

  it.each([
    {
      what: "less used than the limit",
      now: usage([
        usageWindow("session", { used: 2_500 }),
        usageWindow("week"),
      ]),
      shows: "10% used",
    },
    {
      what: "another moment at which the window starts over",
      now: usage([
        usageWindow("session", {
          used: 25_000,
          resets_at: "2026-11-10T14:30:00Z",
        }),
        usageWindow("week"),
      ]),
      shows: "Nov 10",
    },
    {
      what: "another limit of the other window",
      now: usage([
        usageWindow("session", { used: 25_000 }),
        usageWindow("week", { limit: 50_000, used: 10_000 }),
      ]),
      shows: "20% used",
    },
    {
      what: "the same plan under another title",
      now: usage(undefined, { plan: { id: "guest", title: "Visitor" } }),
      shows: "Visitor plan",
    },
  ])("is held when a read of the usage says $what", async ({ now, shows }) => {
    const { api, user, usageAnswers } = await heldAtTheLimit({
      under: usage([
        usageWindow("session", { used: 25_000 }),
        usageWindow("week"),
      ]),
    });
    const meters = screen.getByRole("region", { name: "Usage" });
    expect(meters).not.toHaveTextContent(shows);

    usageAnswers(() => json(200, now));
    await aMinutePasses();

    // That read is on the page.
    await waitFor(() => {
      expect(meters).toHaveTextContent(shows);
    });
    await settled();
    await expectHeld(api, user);
  });

  it("is held under the plan that the first read after the refusal names, whatever the one before it named", async () => {
    // Put back on a smaller plan, and refused under that one: the page has yet to hear.
    const { api, user } = await heldAtTheLimit({
      before: ANOTHER_PLAN,
      under: usage(),
    });

    expect(screen.getByText("Guest plan")).toBeInTheDocument();
    await expectHeld(api, user);

    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 1);
    await expectHeld(api, user);
  });

  it("isn't held under what a read says that began before the refusal was told, and came after it", async () => {
    timersByHand();
    const reading = later(missing);
    const overlapping = later(() => json(200, ANOTHER_PLAN));
    const after = later(() => json(200, usage()));
    const api = fakeApi()
      .on(
        USAGE,
        () => json(200, ANOTHER_PLAN),
        overlapping.answer,
        after.answer,
        () => json(200, usage()),
      )
      .on(TURNS, () => refused(LIMIT))
      .on(CONVERSATION, reading.answer);
    const user = open();
    await screen.findByText("Developer plan");
    await ask(user, "Why is the sky blue?");
    // The question was refused, which has the usage read. The limit is told once the
    // conversation is read too.
    await hasReadUsage(api, 2);
    expect(screen.queryByText(REACHED)).not.toBeInTheDocument();
    reading.release();
    await screen.findByText(REACHED);

    overlapping.release();
    await settled();
    after.release();
    expect(await screen.findByText("Guest plan")).toBeInTheDocument();
    await aMinutePasses();

    await hasReadUsage(api, READ_BY_THEN + 1);
    await expectHeld(api, user);
  });

  it("leaves the keyboard on the box when it is let go, where it was on the notice's button", async () => {
    const { usageAnswers } = await heldAtTheLimit({ offers: withFreeModel });
    act(() => {
      screen.getByRole("button", { name: "Use Local (free)" }).focus();
    });

    usageAnswers(() => json(200, ANOTHER_PLAN));
    await aMinutePasses();

    await expectLetGo();
    expect(box()).toHaveFocus();
  });

  it("takes the model that stood in with it when it is let go: the usual one answers again", async () => {
    const { api, user, usageAnswers } = await heldAtTheLimit({
      offers: withFreeModel,
      then: [() => streamed("answer.sse")],
    });
    await user.click(screen.getByRole("button", { name: "Use Local (free)" }));
    expect(
      screen.getByText("Local is answering, at no cost."),
    ).toBeInTheDocument();

    usageAnswers(() => json(200, ANOTHER_PLAN));
    await aMinutePasses();

    await waitFor(() => {
      expect(
        screen.queryByText("Local is answering, at no cost."),
      ).not.toBeInTheDocument();
    });
    expect(
      screen.getByText(
        "Answered by Qwen 3.5 4B, which runs on this installation.",
      ),
    ).toBeInTheDocument();
    await user.click(send());
    await screen.findByText("Echo: Why is the sky blue?");
    expect(api.to(TURNS)[1]?.body).not.toHaveProperty("model");
  });

  it("is held again when the next question is refused again, by what the first read after that says", async () => {
    const { api, user, usageAnswers } = await heldAtTheLimit({
      then: [() => refused(LIMIT)],
    });
    usageAnswers(() => json(200, ANOTHER_PLAN));
    await aMinutePasses();
    await expectLetGo();

    await user.click(send());

    expect(await screen.findByText(REACHED)).toBeInTheDocument();
    await backInTheBox("Why is the sky blue?");
    expect(api.to(TURNS)).toHaveLength(2);
    // Read as before, then at the minute, and twice for the second refusal.
    await hasReadUsage(api, READ_BY_THEN + 3);
    // Under the plan it was refused under now, which every read names.
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 4);
    await expectHeld(api, user);

    usageAnswers(() => json(200, usage()));
    await aMinutePasses();
    await expectLetGo();
  });

  it("is held by what the first read after its newest refusal says, where it is told again while it is held", async () => {
    // The model that stood in costs something by now, and its question is refused at the
    // limit, the account on another plan since the page's last read. The read that the
    // refused turn's end began is still under way when the limit is told again, so nothing
    // has let the first limit go by then: what that one was reached under is not what this
    // refusal was said under.
    timersByHand();
    const overtaken = later(() => json(200, ANOTHER_PLAN));
    const api = fakeApi()
      .on(
        USAGE,
        // As the page was opened, as the first refused turn ended, as its limit was told.
        () => json(200, usage()),
        () => json(200, usage()),
        () => json(200, usage()),
        // As the second refused turn ended: overtaken by the read of the second telling.
        overtaken.answer,
        () => json(200, ANOTHER_PLAN),
      )
      .on(TURNS, () => refused(LIMIT))
      .on(CONVERSATION, missing)
      .on(MODELS, withFreeModel);
    const user = open();
    await screen.findByText("Guest plan");
    await ask(user, "Why is the sky blue?");
    await screen.findByText(REACHED);
    await backInTheBox("Why is the sky blue?");
    await hasReadUsage(api, READ_BY_THEN);
    await user.click(screen.getByRole("button", { name: "Use Local (free)" }));
    expect(
      screen.getByText("Local is answering, at no cost."),
    ).toBeInTheDocument();

    await user.click(send());

    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(2);
    });
    // Two reads more, for the second refusal: as its turn ended, and as it was told.
    await hasReadUsage(api, READ_BY_THEN + 2);
    expect(await screen.findByText("Developer plan")).toBeInTheDocument();
    overtaken.release();
    await settled();
    await expectHeld(api, user);
    // And held on, by the plan that every read since that refusal names.
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 3);
    await expectHeld(api, user);
  });

  it("is held when a read of the usage fails, and after it by a read that says the same", async () => {
    const { api, user, usageAnswers } = await heldAtTheLimit();

    usageAnswers(() => problem(503, "Usage can't be counted right now."));
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 1);
    await expectHeld(api, user);

    usageAnswers(() => json(200, usage()));
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 2);
    await expectHeld(api, user);
  });
});

describe("the usage, while a limit is held", () => {
  it("is read every minute, and a read that names another plan lets the limit go", async () => {
    const { api, usageAnswers } = await heldAtTheLimit();

    // Not a moment sooner. In numbers, not by the constant's name: that it is a minute is
    // what this holds.
    await timersPass(59_999);
    await hasReadUsage(api, READ_BY_THEN);
    await timersPass(1);
    await hasReadUsage(api, READ_BY_THEN + 1);
    await timersPass(60_000);
    await hasReadUsage(api, READ_BY_THEN + 2);
    expect(send()).toBeDisabled();

    usageAnswers(() => json(200, ANOTHER_PLAN));
    await timersPass(60_000);
    await hasReadUsage(api, READ_BY_THEN + 3);

    expect(await screen.findByText("Developer plan")).toBeInTheDocument();
    await expectLetGo();
  });

  it("isn't read by the minute where no limit is held", async () => {
    timersByHand();
    const api = fakeApi();
    open();
    await screen.findByRole("region", { name: "Usage" });
    await hasReadUsage(api, 1);

    for (let minute = 0; minute < 5; minute += 1) {
      await aMinutePasses();
    }

    expect(api.to(USAGE)).toHaveLength(1);
  });

  it("isn't read by the minute while the window is hidden, and is once it is seen again", async () => {
    const { api } = await heldAtTheLimit();

    windowIs("hidden");
    await aMinutePasses();
    await aMinutePasses();
    await aMinutePasses();
    expect(api.to(USAGE)).toHaveLength(READ_BY_THEN);

    windowIs("visible");
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 1);
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 2);
  });

  it("is read by the minute no more once the limit is over", async () => {
    const { api } = await heldAtTheLimit();

    // The clock alone, past the five hours: `clockAt` would take the timers over again.
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 6 * HOUR);
    await timersPass(30 * SECOND); // the page looks at the clock that often
    await expectLetGo();
    // The counts, read again as the window starts over.
    await hasReadUsage(api, READ_BY_THEN + 1);

    await aMinutePasses();
    await aMinutePasses();
    await aMinutePasses();
    expect(api.to(USAGE)).toHaveLength(READ_BY_THEN + 1);
  });

  it("is read by the minute no more once the limit is let go", async () => {
    const { api, usageAnswers } = await heldAtTheLimit();
    usageAnswers(() => json(200, ANOTHER_PLAN));
    await aMinutePasses();
    await expectLetGo();
    await hasReadUsage(api, READ_BY_THEN + 1);

    await aMinutePasses();
    await aMinutePasses();
    await aMinutePasses();
    expect(api.to(USAGE)).toHaveLength(READ_BY_THEN + 1);
  });

  it("is read again a minute after a read that failed", async () => {
    const { api, usageAnswers } = await heldAtTheLimit();

    usageAnswers(() => problem(503, "Usage can't be counted right now."));
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 1);
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 2);

    usageAnswers(() => json(200, ANOTHER_PLAN));
    await aMinutePasses();
    await hasReadUsage(api, READ_BY_THEN + 3);
    await expectLetGo();
  });
});

describe("a share of a limit that is passed", () => {
  const halfUsed = () =>
    json(
      200,
      usage([
        usageWindow("session", {
          limit: 1000,
          used: 550,
          resets_at: "2026-11-10T17:00:00Z",
        }),
        usageWindow("week", { used: 550 }),
      ]),
    );

  it("is said once, with when the limit resets, until it is dismissed", async () => {
    clockAt();
    fakeApi()
      .on(TURNS, () => streamed("usage_warning.sse"))
      .on(USAGE, () => json(200, usage()), halfUsed);
    const user = open();

    await ask(user, "How much may I still ask?");

    const warning = await screen.findByText(
      /^You’ve used over 50% of your usage limit for this session\./,
    );
    // When that is, the counts say, which are read again when the turn has ended.
    await waitFor(() => {
      expect(warning).toHaveTextContent(/ It resets at 5:00\sPM\.$/);
    });
    expect(screen.getByText("That was half of it.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Dismiss" }));

    expect(warning).not.toBeInTheDocument();
    expect(box()).toHaveFocus();
    expect(screen.getByText("That was half of it.")).toBeInTheDocument();
  });

  it("is put away when the next question is sent", async () => {
    fakeApi()
      .on(
        TURNS,
        () => streamed("usage_warning.sse"),
        () => streamed("cut_off.sse", SECOND_ANSWER),
      )
      .on(USAGE, () => json(200, usage()), halfUsed);
    const user = open();
    await ask(user, "How much may I still ask?");
    await screen.findByText(/^You’ve used over 50% of your usage limit/);

    await ask(user, "Count to five.");

    await screen.findByText("One, two, three");
    expect(
      screen.queryByText(/^You’ve used over 50% of your usage limit/),
    ).not.toBeInTheDocument();
  });
});
