// What the reader chose on the page, the model that answers, whether it reasons first and
// whether it may use the chat's tools, is kept in the page's memory while the page lives,
// and in the browser's storage for the next one (lib/kept.ts, ADR 0032). So a browser that
// gives the page no storage keeps a choice for as long as the page is open, and a tab that
// is open follows a choice made in another: but not the list of conversations put away,
// which is about one window's room. Driven as a person would, against the fake API
// (tests/fake-api.ts).
//
// Each test opens the app from modules loaded anew, as a page that was just loaded: what a
// page keeps in its memory is that page's own.
import { act, screen, waitFor } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { clockAt } from "@/tests/clock";
import {
  fakeApi,
  freeModel,
  json,
  model,
  problem,
  refused,
  secondModel,
  streamed,
} from "@/tests/fake-api";
import type { Call, FakeApi } from "@/tests/fake-api";
import { ask } from "@/tests/open";

const MODELS = "GET /api/models";
const TURNS = "POST /api/conversations/*/turns";
const CONVERSATION = "GET /api/conversations/*";

// The names that this browser keeps each under.
const MODEL = "actio.model";
const THINKING = "actio.thinking";
const TOOLS = "actio.tools";
const LIST_AWAY = "actio.conversations.hidden";

const DEFAULT = "Model: Qwen 3.5 4B";
const LOCAL = "Model: Local";

/** The fake API with three models on offer, of which Local alone can't reason. */
function withModels(): FakeApi {
  return fakeApi().on(MODELS, () =>
    json(200, {
      default: "standard",
      models: [model(), freeModel(), secondModel({ thinking: true })],
    }),
  );
}

/** Open the app from modules loaded anew. */
async function open(path = "/"): Promise<UserEvent> {
  vi.resetModules();
  const page = await import("@/tests/open");
  return page.open(path);
}

/** The browser gives the page no storage from now on: each use of it throws. */
function storageIsOffLimits(): void {
  for (const use of ["getItem", "setItem", "removeItem"] as const) {
    vi.spyOn(Storage.prototype, use).mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });
  }
}

/** The picker's button, once it is there. */
function picker(): Promise<HTMLElement> {
  return screen.findByRole("button", { name: /^Model: / });
}

async function choose(user: UserEvent, name: string): Promise<void> {
  await user.click(await picker());
  await user.click(screen.getByRole("menuitemradio", { name }));
}

function reasoning(): Promise<HTMLElement> {
  return screen.findByRole("checkbox", { name: "Think before answering" });
}

function tools(): Promise<HTMLElement> {
  return screen.findByRole("checkbox", { name: "Use tools" });
}

/** The ways by which a page hears that something else is kept than it has: what another tab
 * did, and how the browser tells this one. */
const ELSEWHERE = {
  /** Another tab keeps `text` under `name`, which the browser tells of. */
  kept: (name: string, text: string) => {
    window.localStorage.setItem(name, text);
    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", { key: name, newValue: text }),
      );
    });
  },
  /** Another tab kept it while the browser had this page in its back/forward cache, where
   * it is told of nothing, and then shows the page again. */
  whileAway: (name: string, text: string) => {
    window.localStorage.setItem(name, text);
    act(() => {
      window.dispatchEvent(
        new PageTransitionEvent("pageshow", { persisted: true }),
      );
    });
  },
};

/** Another tab clears the storage, which the browser tells of with no name. */
function clearedElsewhere(): void {
  window.localStorage.clear();
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: null }));
  });
}

describe("in a browser that gives the page no storage", () => {
  it("a model chosen is still chosen after the form that logs in, and back in the chat", async () => {
    storageIsOffLimits();
    const api = withModels().on(TURNS, () => streamed("answer.sse"));
    const user = await open();
    await choose(user, "Local");
    expect(await picker()).toHaveAccessibleName(LOCAL);

    await user.click(screen.getByRole("link", { name: "Log in" }));
    await screen.findByLabelText("Email address");
    expect(
      screen.queryByRole("button", { name: /^Model: / }),
    ).not.toBeInTheDocument();
    act(() => {
      window.history.back();
    });

    expect(await picker()).toHaveAccessibleName(LOCAL);
    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");
    expect(api.to(TURNS)[0]?.body).toMatchObject({ model: "local" });
  });

  it("the switches for reasoning and for tools stay as they were set over a new chat", async () => {
    storageIsOffLimits();
    const api = withModels().on(TURNS, () => streamed("answer.sse"));
    const user = await open();
    await user.click(await reasoning());
    await user.click(await tools());
    await ask(user, "Why is the sky blue?");
    await screen.findByText("Echo: Why is the sky blue?");

    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");

    expect(await reasoning()).toBeChecked();
    expect(await tools()).toBeChecked();
    await ask(user, "And at night?");
    await waitFor(() => {
      expect(api.to(TURNS)).toHaveLength(2);
    });
    expect(api.to(TURNS)[1]?.body).toMatchObject({
      thinking: true,
      tools: true,
    });

    // Turned off again, they are off in the next one.
    await user.click(await reasoning());
    await user.click(await tools());
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    expect(await reasoning()).not.toBeChecked();
    expect(await tools()).not.toBeChecked();
  });
});

describe("a choice made in another tab", () => {
  it.each([
    ["as the browser tells of it", ELSEWHERE.kept],
    ["as the page comes back from the browser's cache", ELSEWHERE.whileAway],
  ])(
    "is followed %s: the model chosen, reasoning and tools",
    async (_, elsewhere) => {
      const api = withModels().on(TURNS, () => streamed("answer.sse"));
      const user = await open();
      expect(await picker()).toHaveAccessibleName(DEFAULT);
      expect(await reasoning()).not.toBeChecked();
      expect(await tools()).not.toBeChecked();

      elsewhere(THINKING, "on");
      expect(await reasoning()).toBeChecked();
      elsewhere(TOOLS, "on");
      expect(await tools()).toBeChecked();
      elsewhere(MODEL, "second");
      expect(await picker()).toHaveAccessibleName("Model: Second model");

      await ask(user, "Why is the sky blue?");
      await screen.findByText("Echo: Why is the sky blue?");
      expect(api.to(TURNS).map((call: Call) => call.body)).toMatchObject([
        { model: "second", thinking: true, tools: true },
      ]);
      // And this tab wrote nothing over what the other one kept.
      expect(window.localStorage.getItem(MODEL)).toBe("second");

      elsewhere(THINKING, "off");
      expect(await reasoning()).not.toBeChecked();
      elsewhere(TOOLS, "off");
      expect(await tools()).not.toBeChecked();
    },
  );

  it("is gone where the storage was cleared there", async () => {
    window.localStorage.setItem(MODEL, "second");
    window.localStorage.setItem(THINKING, "on");
    window.localStorage.setItem(TOOLS, "on");
    withModels();
    await open();
    expect(await picker()).toHaveAccessibleName("Model: Second model");
    expect(await reasoning()).toBeChecked();
    expect(await tools()).toBeChecked();

    clearedElsewhere();

    expect(await picker()).toHaveAccessibleName(DEFAULT);
    expect(await reasoning()).not.toBeChecked();
    expect(await tools()).not.toBeChecked();
  });

  it("is believed as one read at the page's load is, and nothing else is", async () => {
    window.localStorage.setItem(MODEL, "second");
    withModels();
    await open();
    expect(await picker()).toHaveAccessibleName("Model: Second model");

    ELSEWHERE.kept(MODEL, "m".repeat(33));
    expect(await picker()).toHaveAccessibleName(DEFAULT);
    ELSEWHERE.kept(THINKING, "ON");
    expect(await reasoning()).not.toBeChecked();
    ELSEWHERE.kept(TOOLS, "true");
    expect(await tools()).not.toBeChecked();
  });

  it("is there once this tab comes back to the chat from the form that logs in, where nothing followed it", async () => {
    withModels();
    const user = await open();
    await choose(user, "Local");
    await user.click(screen.getByRole("link", { name: "Log in" }));
    await screen.findByLabelText("Email address");

    ELSEWHERE.kept(MODEL, "second");
    act(() => {
      window.history.back();
    });

    expect(await picker()).toHaveAccessibleName("Model: Second model");
  });

  it("is kept where this tab's list is older than it, and answers once the list is read", async () => {
    const two = () =>
      json(200, { default: "standard", models: [model(), freeModel()] });
    const three = () =>
      json(200, {
        default: "standard",
        models: [model(), freeModel(), secondModel()],
      });
    const api = fakeApi().on(MODELS, two, three);
    const user = await open();
    expect(await picker()).toHaveAccessibleName(DEFAULT);

    // The installation offers one more model since, and the other tab has it chosen.
    ELSEWHERE.kept(MODEL, "second");

    expect(await picker()).toHaveAccessibleName(DEFAULT);
    expect(window.localStorage.getItem(MODEL)).toBe("second");

    // Opening the menu reads the list.
    await user.click(await picker());

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: "Model: Second model" }),
      ).toBeInTheDocument();
    });
    expect(api.to(MODELS)).toHaveLength(2);
    expect(window.localStorage.getItem(MODEL)).toBe("second");
  });

  it("ends no stand-in at a usage limit, as one made in this tab's picker does", async () => {
    clockAt();
    withModels()
      .on(TURNS, () => refused("limit_reached.json"))
      .on(CONVERSATION, () => problem(404, "No such conversation."));
    const user = await open();
    await ask(user, "Why is the sky blue?");
    await user.click(
      await screen.findByRole("button", { name: "Use Local (free)" }),
    );
    await screen.findByText("Local is answering, at no cost.");

    ELSEWHERE.kept(MODEL, "second");

    expect(await picker()).toHaveAccessibleName(LOCAL);
    expect(screen.getByText("Local is answering, at no cost.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();

    // The control: the same model, chosen here.
    await choose(user, "Second model");
    expect(await picker()).toHaveAccessibleName("Model: Second model");
    expect(
      screen.queryByText("Local is answering, at no cost."),
    ).not.toBeInTheDocument();
  });
});

describe("the list of conversations", () => {
  it("is not taken from this window, nor given to it, by a press in another tab", async () => {
    withModels();
    const user = await open();
    const list = () =>
      screen.queryByRole("navigation", { name: "Conversations" });
    const button = await screen.findByRole("button", { name: "Conversations" });
    await screen.findByText(/No conversations yet/);

    ELSEWHERE.kept(LIST_AWAY, "on");
    expect(list()).toBeInTheDocument();
    ELSEWHERE.whileAway(LIST_AWAY, "on");
    expect(list()).toBeInTheDocument();
    // Nor at a later draw of the page.
    await user.click(screen.getByRole("button", { name: "New chat" }));
    await screen.findByText("What would you like to know?");
    expect(list()).toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "true");

    // Put away here, it stays away.
    await user.click(button);
    expect(list()).not.toBeInTheDocument();
    ELSEWHERE.kept(LIST_AWAY, "off");
    clearedElsewhere();
    expect(list()).not.toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "false");
  });
});
