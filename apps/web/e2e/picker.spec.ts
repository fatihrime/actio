// The reader chooses the model that answers, in a menu that the box's row opens (ADR
// 0032). What only the whole stack and a real browser show: the request the page sends,
// naming the model chosen, answered by that model at its own price; the choice kept by
// the browser over a reload and in a new chat; the picker driven by real keys, where a
// browser puts the keyboard on nothing inside an element that is hidden, and goes on
// from a row that Tab hid; the box's row in a window 320 px wide, where styles decide
// what the switch for reasoning shows and how much of a long title; a model whose
// server isn't there, chosen, answered for by the one that stands in for it; what
// each model costs, from the stack's plans file through the API, a line under its
// title; and what a question to a model would meet now, by the API's look at the
// stack's Valkey and its real chains, a line before the cost: why one whose server isn't
// there isn't given its own, and which model answers for it, and that one is at its
// provider's limit; and that a model runs outside the installation, by the models file's
// word for its server, a line between those two and a sentence of the empty chat's (ADR
// 0104); and the model
// named under a stored answer by the conversation's own read, before the list of models
// is, so that nothing under the answer moves when the list comes. And what a real browser
// does to the page: a window that changes its size while the menu is open, one that gives
// the page no storage, and a second tab, which the browser tells of what the first one
// keeps. The stack
// offers fourteen models, one of them under a title of 21 characters
// (deploy/e2e/config/models.toml), at three kinds of price (plans.toml beside it). The
// rule's variants are the component tests' (components/chat/model-picker.test.tsx,
// components/chat/kept.test.tsx, lib/chat/chosen.test.ts, lib/kept.test.ts,
// lib/chat/prices.test.ts, lib/chat/outcomes.test.ts).
import type { Locator, Page, Request } from "@playwright/test";

import { Chat, expect, test } from "./chat";
import { figuresOf, pickerOf } from "./models";

/** The page's next request for an answer. */
function nextTurn(page: Page): Promise<Request> {
  return page.waitForRequest(
    (request) =>
      request.method() === "POST" &&
      /^\/api\/conversations\/[^/]+\/turns$/.test(
        new URL(request.url()).pathname,
      ),
  );
}

/** What a request for an answer named, as far as this test reads it. */
function asked(request: Request): { model?: string } {
  return request.postDataJSON() as { model?: string };
}

/** Hold that each line under a row's title is a line of its own letters, and the row as
 * high as its lines, its title among `lines`, and no higher: left to stand in a line of the
 * title's larger letters, as one is without its own class when the others have theirs, it
 * stood 3 px lower and made its row 4 px higher, which no other check here sees (measured
 * on 2026-11-30, the same in Chromium, Firefox and WebKit). By the lines' heights as the
 * styles state them, and not by how high a line's own box is, which goes by its letters'
 * font. */
async function isAsHighAsItsLines(
  row: Locator,
  lines: readonly string[],
): Promise<void> {
  let stated = 0;
  for (const line of lines) {
    stated += await row
      .getByText(line, { exact: true })
      .evaluate((drawn) => parseFloat(getComputedStyle(drawn).lineHeight));
  }
  const high = await row.evaluate((drawn) => {
    const style = getComputedStyle(drawn);
    return {
      row: drawn.getBoundingClientRect().height,
      edges:
        parseFloat(style.paddingTop) +
        parseFloat(style.paddingBottom) +
        parseFloat(style.borderTopWidth) +
        parseFloat(style.borderBottomWidth),
    };
  });
  expect(Math.abs(high.row - high.edges - stated)).toBeLessThan(0.5);
}

test("a model chosen with the mouse answers at its own price, and stays chosen after a reload and in a new chat", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  await chat.open();
  await expect(picker.button).toHaveAccessibleName("Model: Fake model");

  await picker.button.click();
  await picker.row("Local").click();

  await expect(picker.menu).toBeHidden();
  await expect(picker.button).toHaveAccessibleName("Model: Local");
  const turn = nextTurn(page);
  await chat.ask("Name a bike part.");
  expect(asked(await turn).model).toBe("local");
  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await chat.answered();
  // Local costs nothing on this stack (deploy/e2e/config/plans.toml).
  await expect(figuresOf(page).filter({ hasText: /credits?$/ })).toHaveText(
    "0 credits",
  );

  await page.reload();

  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await expect(picker.button).toHaveAccessibleName("Model: Local");

  await chat.newChat.click();

  await expect(chat.questions).toHaveCount(0);
  await expect(picker.button).toHaveAccessibleName("Model: Local");
});

test("the picker is used with the keys alone, and the keyboard is put on a row once the menu is shown", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  await chat.open();
  await expect(picker.button).toHaveAccessibleName("Model: Fake model");
  // A question is in the box, ready to send: a key that chose and sent would show.
  await chat.box.fill("Not sent yet.");

  // The next stop after the box.
  await page.keyboard.press("Tab");
  await expect(picker.button).toBeFocused();
  await page.keyboard.press("Enter");

  await expect(picker.menu).toBeVisible();
  await expect(picker.button).toHaveAttribute("aria-expanded", "true");
  await expect(picker.row("Fake model")).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await expect(picker.row("Fake model")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(picker.row("Local")).toBeFocused();
  await page.keyboard.press("Enter");

  await expect(picker.menu).toBeHidden();
  await expect(picker.button).toBeFocused();
  await expect(picker.button).toHaveAccessibleName("Model: Local");
  // Enter chose, and sent nothing: the picker stands in the box's form.
  await expect(chat.questions).toHaveCount(0);
  await expect(chat.box).toHaveValue("Not sent yet.");

  await page.keyboard.press("ArrowDown");
  await expect(picker.row("Local")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(picker.row("Namer")).toBeFocused();

  // A letter goes to the next row whose title begins with it, and the same one again to
  // the one after: of the stack's models, in the list's order, Signed, then Stuck. None of
  // them comes into the box that the picker stands in.
  await page.keyboard.press("s");
  await expect(picker.row("Signed")).toBeFocused();
  await page.keyboard.press("s");
  await expect(picker.row("Stuck")).toBeFocused();
  // And one that no title begins with moves nothing.
  await page.keyboard.press("x");
  await expect(picker.row("Stuck")).toBeFocused();
  await expect(chat.box).toHaveValue("Not sent yet.");
  await expect(chat.questions).toHaveCount(0);
  await page.keyboard.press("Escape");

  await expect(picker.menu).toBeHidden();
  await expect(picker.button).toBeFocused();
  await expect(picker.button).toHaveAccessibleName("Model: Local");

  // Tab closes the menu, and the keyboard goes on from where its row was, a row that
  // is hidden by then: to what follows the picker, which for a model that can't reason
  // is "Attach files", right before Send, and with Shift back to the picker's button.
  await page.keyboard.press("Enter");
  await expect(picker.row("Local")).toBeFocused();
  await page.keyboard.press("Tab");

  await expect(picker.menu).toBeHidden();
  await expect(
    page.getByRole("button", { name: "Attach files" }),
  ).toBeFocused();

  await page.keyboard.press("Shift+Tab");
  await expect(picker.button).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(picker.row("Local")).toBeFocused();
  await page.keyboard.press("Shift+Tab");

  await expect(picker.menu).toBeHidden();
  await expect(picker.button).toBeFocused();
  await expect(chat.questions).toHaveCount(0);
});

test("in a window 320 px wide the box's row stays one line, and the switch for reasoning keeps its name", async ({
  chat,
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 640 });
  const picker = pickerOf(page);
  await chat.open();
  // The fake under the default name can reason: its switch stands beside the picker.
  await expect(picker.button).toHaveAccessibleName("Model: Fake model");
  const reasoning = page.getByRole("checkbox", {
    name: "Think before answering",
    exact: true,
  });

  // It shows one word there, and is named by all of them.
  const label = page.locator("label").filter({ has: reasoning });
  await expect(reasoning).toBeVisible();
  await expect(label).toHaveText("Think", { useInnerText: true });

  const place = async (of: Locator) => {
    const box = await of.boundingBox();
    if (box === null) {
      throw new Error("Something of the box's row isn't drawn.");
    }
    return { ...box, middle: box.y + box.height / 2, right: box.x + box.width };
  };
  const button = await place(picker.button);
  const toggle = await place(label);
  const send = await place(chat.send);
  const form = await place(page.locator("form"));
  // One line: the three at one height, in their order, inside the box.
  expect(Math.abs(button.middle - send.middle)).toBeLessThan(4);
  expect(Math.abs(toggle.middle - send.middle)).toBeLessThan(4);
  expect(button.x).toBeGreaterThanOrEqual(form.x);
  expect(button.right).toBeLessThanOrEqual(toggle.x);
  expect(toggle.right).toBeLessThanOrEqual(send.x);
  expect(send.right).toBeLessThanOrEqual(form.right);
  // And the page is no wider than the window.
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);

  // The menu opens inside the window.
  await picker.button.click();
  const menu = await place(picker.menu);
  expect(menu.x).toBeGreaterThanOrEqual(0);
  expect(menu.y).toBeGreaterThanOrEqual(0);
  expect(menu.right).toBeLessThanOrEqual(320);

  // A model that can reason too, with a title of 21 characters, which the row has no
  // room for beside the switch: the title gives way, and ends in "…".
  await picker.row("Hurried, in 3 seconds").click();
  await expect(picker.button).toHaveAccessibleName(
    "Model: Hurried, in 3 seconds",
  );
  await expect(label).toHaveText("Think", { useInnerText: true });
  const title = picker.button.getByText("Hurried, in 3 seconds");
  expect(
    await title.evaluate((shown) => shown.scrollWidth > shown.clientWidth),
  ).toBe(true);
  const long = await place(picker.button);
  const beside = await place(label);
  expect(Math.abs(long.middle - send.middle)).toBeLessThan(4);
  expect(Math.abs(beside.middle - send.middle)).toBeLessThan(4);
  expect(long.x).toBeGreaterThanOrEqual(form.x);
  expect(long.right).toBeLessThanOrEqual(beside.x);
  expect(beside.right).toBeLessThanOrEqual(send.x);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
});

test("a menu that is open has the room of its window once that was made smaller or larger, also where the list beside the chat goes or comes with it", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  await page.setViewportSize({ width: 1280, height: 720 });
  await chat.open();
  await picker.button.click();
  await expect(picker.menu).toBeVisible();

  // At 700 px the list beside the chat is gone, and the button is further left for it.
  for (const size of [
    { width: 700, height: 470 },
    { width: 1280, height: 900 },
  ]) {
    await page.setViewportSize(size);

    // 8 px clear of the window's top edge at the least, and of its right one, by what the
    // menu may be at the most: its rows take all of that height, and not of that width.
    await expect
      .poll(() =>
        picker.button.evaluate((button) => {
          const menu = button.nextElementSibling;
          if (menu === null) {
            throw new Error("The picker's button has no menu after it.");
          }
          const { maxHeight, maxWidth } = getComputedStyle(menu);
          const { bottom, left } = menu.getBoundingClientRect();
          return {
            inner: [window.innerWidth, window.innerHeight],
            top: Math.round(bottom - Number.parseFloat(maxHeight)),
            right: Math.round(
              window.innerWidth - left - Number.parseFloat(maxWidth),
            ),
          };
        }),
      )
      .toEqual({ inner: [size.width, size.height], top: 8, right: 8 });
    const menu = await picker.menu.boundingBox();
    expect(menu?.y).toBeGreaterThanOrEqual(0);
  }
  // The keyboard is where it was.
  await expect(picker.row("Fake model")).toBeFocused();
});

test("in a browser that gives the page no storage, a model chosen and the two switches stay as they were set for as long as the page is open", async ({
  chat,
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", {
      get() {
        throw new DOMException("The operation is insecure.", "SecurityError");
      },
    });
  });
  const picker = pickerOf(page);
  const reasoning = page.getByRole("checkbox", {
    name: "Think before answering",
  });
  const tools = page.getByRole("checkbox", { name: "Use tools" });
  await chat.open();
  // The control: the script works, and the page is there all the same.
  expect(
    await page.evaluate(() => {
      try {
        return typeof window.localStorage;
      } catch (error) {
        return (error as Error).name;
      }
    }),
  ).toBe("SecurityError");
  await picker.button.click();
  await picker.row("Hurried, in 3 seconds").click();
  await reasoning.check();
  await tools.check();

  // The form that logs in takes the chat's place, and the picker and the switches with it.
  await chat.logInLink.click();
  await expect(chat.email).toBeVisible();
  await expect(picker.button).toHaveCount(0);
  await page.goBack();

  await expect(picker.button).toHaveAccessibleName(
    "Model: Hurried, in 3 seconds",
  );
  await expect(reasoning).toBeChecked();
  await expect(tools).toBeChecked();

  await chat.ask("Name a bike part.");
  await expect(chat.answers).toContainText("Echo: Name a bike part.");
  await chat.answered();
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);

  await expect(picker.button).toHaveAccessibleName(
    "Model: Hurried, in 3 seconds",
  );
  await expect(reasoning).toBeChecked();
  await expect(tools).toBeChecked();
});

test("a second tab follows the model chosen and the two switches set in the first, and keeps its list of conversations", async ({
  chat,
  page,
  context,
}) => {
  await chat.open();
  const first = pickerOf(page);
  await expect(first.button).toHaveAccessibleName("Model: Fake model");
  const tab = await context.newPage();
  const other = new Chat(tab);
  await other.open();
  const second = pickerOf(tab);
  await expect(second.button).toHaveAccessibleName("Model: Fake model");
  await expect(other.list).toBeVisible();

  const switches = ["Think before answering", "Use tools"];
  for (const name of switches) {
    await page.getByRole("checkbox", { name }).check();
    await expect(tab.getByRole("checkbox", { name })).toBeChecked();
  }
  // Put away here, before the choice whose arrival there says that this was heard too.
  await chat.listButton.click();
  await expect(chat.list).toBeHidden();
  await first.button.click();
  await first.row("Local").click();

  await expect(second.button).toHaveAccessibleName("Model: Local");
  await expect(other.list).toBeVisible();
});

test("a model whose server isn't there, chosen, is answered for by the one that stands in for it, and the answer says so", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  await chat.open();
  await picker.button.click();
  await picker.row("Away").click();
  await expect(picker.button).toHaveAccessibleName("Model: Away");

  const turn = nextTurn(page);
  await chat.ask("Name a bike part.");

  expect(asked(await turn).model).toBe("away");
  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await chat.answered();
  await expect(figuresOf(page).last()).toHaveText(
    "answered by Fake model in place of Away, at the asked model's price",
  );
});

test("the menu says under each model's title what it costs, and a row is named by its title alone", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  await chat.open();

  await picker.button.click();

  await expect(picker.menu).toBeVisible();
  // The stack's prices (deploy/e2e/config/plans.toml): Local costs nothing, Namer has
  // the shipped price, and the others a credit a word, read or written. None of the three
  // rows says anything before its cost: each model runs on this installation, and its
  // server answers. The default model's breaker, which Local and Signed share, opens when
  // half or more of the calls it keeps have failed, five calls at the least and twenty at
  // the most, and one run of these tests has the fake fail four, among all that model
  // answers (e2e/turns.spec.ts, e2e/gateway.spec.ts): the log of a whole run had no line
  // of that breaker (ADR 0017, revision "servers that fail are tested here too"). A row
  // that says more is the next test's.
  const costs = {
    "Fake model": "1 credit a token",
    Local: "Free",
    Namer: "1 credit a token written, 0.25 read",
  };
  for (const [title, cost] of Object.entries(costs)) {
    const row = picker.row(title);
    await expect(row).toHaveAccessibleName(title);
    await expect(row).toHaveAccessibleDescription(cost);
    await expect(row.getByText(cost, { exact: true })).toBeVisible();
  }
  // A line under the title, inside the menu.
  const namer = picker.row("Namer");
  const title = await namer.getByText("Namer", { exact: true }).boundingBox();
  const cost = await namer
    .getByText("1 credit a token written, 0.25 read", { exact: true })
    .boundingBox();
  const menu = await picker.menu.boundingBox();
  if (title === null || cost === null || menu === null) {
    throw new Error("Something of the menu isn't drawn.");
  }
  expect(cost.y).toBeGreaterThanOrEqual(title.y + title.height - 1);
  expect(Math.abs(cost.x - title.x)).toBeLessThan(1);
  expect(cost.x + cost.width).toBeLessThanOrEqual(menu.x + menu.width);
  await isAsHighAsItsLines(namer, [
    "Namer",
    "1 credit a token written, 0.25 read",
  ]);
});

test("a model that runs outside the installation says so in its row, after why it isn't given its own question and before its cost, and in the empty chat once it is chosen", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  const answeredBy = page.getByText(/^Answered by /);
  await chat.open();
  // The fake is a container of the stack's, by a name that no other network resolves.
  await expect(answeredBy).toHaveText(
    "Answered by Fake model, which runs on this installation.",
  );

  await picker.button.click();

  // Away's server isn't there, and the model that stands in for it is ready: the list
  // says Away is ready, that a question to it is given to the default model first, and
  // why. And the stack's models file says that its server is outside (`outside`, in
  // deploy/e2e/config/models.toml). Each of the two lines ends with a full stop that only
  // a screen reader is given, so that what comes after it is a sentence of its own.
  const away = picker.row("Away");
  const said = [
    "Can't be reached: Fake model answers for now.",
    "Runs outside this installation.",
    "1 credit a token",
  ];
  await expect(away).toHaveAccessibleName("Away");
  await expect(away).toHaveAccessibleDescription(said.join(" "));
  // As they are drawn, the lines are in the order of the description, each under the one
  // before it and in line with the title.
  const title = await away.getByText("Away", { exact: true }).boundingBox();
  let above = title;
  for (const line of said) {
    const drawn = away.getByText(line, { exact: true });
    await expect(drawn).toBeVisible();
    const box = await drawn.boundingBox();
    if (title === null || above === null || box === null) {
      throw new Error("Something of Away's row isn't drawn.");
    }
    expect(box.y).toBeGreaterThanOrEqual(above.y + above.height - 1);
    expect(Math.abs(box.x - title.x)).toBeLessThan(1);
    above = box;
  }
  await isAsHighAsItsLines(away, ["Away", ...said]);
  // It is said of no other model: the others run here, and none of them has Away to
  // answer in its place.
  await expect(picker.menu.getByText(/outside this installation/)).toHaveCount(
    1,
  );

  await away.click();

  await expect(picker.button).toHaveAccessibleName("Model: Away");
  await expect(answeredBy).toHaveText(
    "Answered by Away, which runs outside this installation: what you write is sent to its server.",
  );
});

test("a model chosen and asked until it is at its provider's limit says so in its row, before its cost", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  /** What Rationed's row says while a question to it is refused for now: for a minute
   * at the most, which is said "about 1 minute", and in its last second "under a
   * minute". The full stop is a screen reader's alone. */
  const atItsLimit =
    /^At its provider's limit for (under a minute|about 1 minute)\. 1 credit a token$/;
  await chat.open();
  await picker.button.click();
  await picker.row("Rationed").click();
  await expect(picker.button).toHaveAccessibleName("Model: Rationed");

  // Rationed has a budget of one request a minute (deploy/e2e/config/models.toml),
  // counted in the stack's Valkey, which keeps the count between tests: a fresh stack
  // has the request, and a stack kept running, or e2e/no-budget.spec.ts beside this
  // test, may have taken it. So the test asks until the list, read again as the menu
  // opens, says that Rationed is at its limit:
  //
  // - after a question that was answered, which took the minute's request, it says so
  //   for a minute;
  // - after one refused for now it says so too, unless the wait was over by the time
  //   the list was read: then the next question is asked.
  //
  // So two questions at the most: after a refusal whose wait was over, the next is
  // answered, or refused for a minute where the test beside this one took the request
  // in between, and the list says so either way. The loop allows four.
  const questions = [
    "Name a bike part.",
    "Name another.",
    "And a third.",
    "A fourth.",
  ];
  for (const question of questions) {
    const turn = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        /^\/api\/conversations\/[^/]+\/turns$/.test(
          new URL(response.url()).pathname,
        ),
    );
    await chat.ask(question);
    const came = await turn;
    expect(asked(came.request()).model).toBe("rationed");
    if (came.status() === 200) {
      await expect(chat.answers.last()).toHaveText(`Echo: ${question}`);
      await chat.answered();
    } else {
      expect(came.status()).toBe(429);
    }

    const read = page.waitForResponse(
      (response) =>
        response.request().method() === "GET" &&
        new URL(response.url()).pathname === "/api/models",
    );
    await picker.button.click();
    const listed = (await (await read).json()) as {
      models: { id: string; retry_after: number | null }[];
    };
    const rationed = listed.models.find((model) => model.id === "rationed");
    if (rationed !== undefined && rationed.retry_after !== null) {
      const row = picker.row("Rationed");
      await expect(row).toHaveAccessibleName("Rationed");
      await expect(row).toHaveAccessibleDescription(atItsLimit);
      await expect(
        row.getByText(/^At its provider's limit for /),
      ).toBeVisible();
      return;
    }
    await page.keyboard.press("Escape");
    await expect(picker.menu).toBeHidden();
  }
  throw new Error(
    "the list never said that Rationed is at its provider's limit",
  );
});

test("two answers of one conversation, by the default model and by one chosen after it, each say which model wrote it, also after a reload", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  const lines = page.getByRole("list", { name: "What this answer took" });
  /** What each item of the line under the answer `index` says, from the top. */
  const itemsOf = (index: number) => lines.nth(index).getByRole("listitem");
  await chat.open();
  await expect(picker.button).toHaveAccessibleName("Model: Fake model");

  // Nobody chose: the question names no model, and the default answers.
  const first = nextTurn(page);
  await chat.ask("Name a bike part.");
  expect(asked(await first).model).toBeUndefined();
  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await chat.answered();
  await picker.button.click();
  await picker.row("Local").click();
  await expect(picker.button).toHaveAccessibleName("Model: Local");
  const second = nextTurn(page);
  await chat.ask("Name another.");
  expect(asked(await second).model).toBe("local");
  await expect(chat.answers).toHaveText([
    "Echo: Name a bike part.",
    "Echo: Name another.",
  ]);
  await chat.answered();

  await expect(lines).toHaveCount(2);
  await expect(itemsOf(0).last()).toHaveText("answered by Fake model");
  await expect(itemsOf(1).last()).toHaveText("answered by Local");
  const said = [
    await itemsOf(0).allTextContents(),
    await itemsOf(1).allTextContents(),
  ];

  await page.reload();

  await expect(chat.answers).toHaveText([
    "Echo: Name a bike part.",
    "Echo: Name another.",
  ]);
  await expect(lines).toHaveCount(2);
  await expect(itemsOf(0)).toHaveText(said[0] ?? []);
  await expect(itemsOf(1)).toHaveText(said[1] ?? []);
});

test("after a reload, an answer's line names its model before the list of models is read, and nothing under the answer moves when the list comes", async ({
  chat,
  page,
}) => {
  // A window too narrow for the line's items in one row, had the name come later.
  await page.setViewportSize({ width: 320, height: 640 });
  const picker = pickerOf(page);
  const line = page.getByRole("list", { name: "What this answer took" });
  await chat.open();
  await chat.ask("Name a bike part.");
  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await chat.answered();
  await expect(page).toHaveURL(/\/c\//);

  // The list of models is held back from here, at the reload and until the test lets
  // it go: the conversation's own read is all the page has of the models meanwhile.
  let letGo: () => void = () => undefined;
  const goes = new Promise<void>((resolve) => {
    letGo = resolve;
  });
  let asked: () => void = () => undefined;
  const isAsked = new Promise<void>((resolve) => {
    asked = resolve;
  });
  await page.route("**/api/models", async (route) => {
    asked();
    await goes;
    await route.continue();
  });

  await page.reload();

  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  const items = line.getByRole("listitem");
  await expect(items.last()).toHaveText("answered by Fake model");
  // The hold works: the page has asked for the list, and the picker, which comes with
  // it, isn't there.
  await isAsked;
  await expect(picker.button).toHaveCount(0);
  const before = {
    line: await line.boundingBox(),
    box: await chat.box.boundingBox(),
  };
  expect(before.line).not.toBeNull();
  expect(before.box).not.toBeNull();
  // The name stands in a row of its own here: had it come with the list, the line
  // would have got a row higher, and what is under it would have moved.
  const firstItem = await items.first().boundingBox();
  const name = await items.last().boundingBox();
  expect(name?.y).toBeGreaterThan(firstItem?.y ?? Infinity);

  letGo();

  await expect(picker.button).toHaveAccessibleName("Model: Fake model");
  await expect(items.last()).toHaveText("answered by Fake model");
  expect(await line.boundingBox()).toEqual(before.line);
  expect(await chat.box.boundingBox()).toEqual(before.box);
});
