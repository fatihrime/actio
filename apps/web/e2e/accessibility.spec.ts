// The page's places and states, each gone through by an accessibility checker, axe-core, as
// the browser has them (ADR 0103): in the light and in the dark at a desktop's width, and
// in a window as narrow as a phone's. A state holds when the checker is sure of nothing
// wrong there.
//
// What the checker says: it works out the contrast of words as they are drawn, reads
// roles, names and how they stand in each other, and measures what is pressed. What it
// can't say: whether the page makes sense to somebody who hears it. It hears nothing, and
// what it can't decide itself, as the ground of words that lie half under something else,
// it lists apart: that is a person's to look at, and isn't asserted here.
//
// In Chromium alone, as every test here. Safari's engine found the same things in the same
// places, once, before this was written, and Playwright's Firefox dies under the checker
// (ADR 0103).
//
// A new place of the page, or a new state of one, is added to the walk below: one that isn't
// in it isn't checked. Among those not in it: a usage limit that is reached, a question
// refused for now, with its countdown, the notice while the server can't be reached, a
// tool's call under way, a key that was revoked, and a chat of the inbox that is there, which
// this stack has none of: the place of one that isn't there any more is in the walk.
import { randomUUID } from "node:crypto";

import { AxeBuilder } from "@axe-core/playwright";
import type { Locator, Page } from "@playwright/test";

import { anAccountsKeys, make } from "./api-keys";
import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { attach, CARE, READ_WITHIN, row } from "./files";
import { pickerOf } from "./models";

/** The windows' height: more than any state here fills, so that nothing of it is scrolled
 * out of sight. The ground of words that are, the checker can't work out: in a window
 * 720 px high it left 16 to 28 things of an answer as the one of markdown below
 * undecided, its headings among them, and 5 in one 2,400 high. In a window this high
 * nothing scrolls down, so one state is read again in one of an ordinary height. */
const HIGH = 3000;

test.use({ viewport: { width: 1280, height: HIGH } });

/** Something the checker is sure of that stays as it is for now: the rule, and a selector
 * of the element it is found at. Named at the one state it is expected in, with the reason
 * where it is declared. */
interface Exception {
  rule: string;
  at: string;
}

/** The one there is. A table on the full screen stands in a box of the markdown library's own,
 * which scrolls and holds nothing the keyboard can be on: the library draws the table there
 * from its rows alone, without the attributes by which the one in the answer takes the
 * keyboard, and the page can't write that markup. */
const THE_TABLES_FULL_SCREEN: Exception = {
  rule: "scrollable-region-focusable",
  at: '[data-streamdown="table-fullscreen"] .overflow-auto',
};

/** Wait until nothing on the page is on its way from one look to another: a colour half-way
 * through its change is no state of the page. What goes on without end, as the pulse of the
 * line that waits, isn't waited for: its test holds it still (`heldAt`). */
async function settled(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const changing = () =>
      document
        .getAnimations()
        .filter(
          ({ playState, effect }) =>
            playState === "running" &&
            effect?.getComputedTiming().iterations !== Infinity,
        );
    for (let now = changing(); now.length > 0; now = changing()) {
      await Promise.allSettled(now.map(({ finished }) => finished));
    }
  });
}

/** What the checker is sure is wrong with the page as it is now, a line each: the rule, the
 * element, and why. Every rule it ships turned on, and the one of WCAG 2.2 at AA that it
 * ships turned off, on the size of what is pressed (2.5.8). Nothing is left out of its
 * reading: what is named in `exceptions` has to be found, and is then no line; one that
 * isn't found any more is a line too. */
async function wrongWith(
  page: Page,
  exceptions: readonly Exception[],
): Promise<string[]> {
  await settled(page);
  const { violations } = await new AxeBuilder({ page })
    .options({ rules: { "target-size": { enabled: true } } })
    .analyze();

  const lines: string[] = [];
  const met = new Set<Exception>();
  for (const { id, nodes } of violations) {
    for (const { target, failureSummary = "" } of nodes) {
      const element = target.flat().join(" ");
      // The checker names an element by a selector of its own, and an exception is told by
      // what the element is.
      const matched = await page.evaluate(
        ([found, selectors]) => {
          const at = document.querySelector(found);
          return selectors.map((selector) => at?.matches(selector) === true);
        },
        [element, exceptions.map(({ at }) => at)] as const,
      );
      const exception = exceptions.find(
        ({ rule }, index) => rule === id && matched[index],
      );
      if (exception === undefined) {
        lines.push(`${id}: ${element}: ${failureSummary.replace(/\s+/g, " ")}`);
      } else {
        met.add(exception);
      }
    }
  }
  for (const exception of exceptions) {
    if (!met.has(exception)) {
      lines.push(
        `${exception.rule} isn't found at ${exception.at} any more: take the exception out`,
      );
    }
  }
  return lines;
}

/** Hold that the checker is sure of nothing wrong with the page as it is now, but for
 * `exceptions`. A state that fails doesn't end its test: the walk goes on, so that one run
 * says everything that is wrong, and where. */
async function holds(
  page: Page,
  state: string,
  exceptions: readonly Exception[] = [],
): Promise<void> {
  expect.soft(await wrongWith(page, exceptions), state).toEqual([]);
}

/** Hold the line that waits still at `part` of its pulse, 0 its beginning and 0.5 its
 * middle: caught wherever it is, a pulse that fades would fail in some runs and not in
 * others. */
async function heldAt(line: Locator, part: number): Promise<void> {
  await line.evaluate((element, share) => {
    const [pulse] = element.getAnimations();
    const duration = pulse?.effect?.getComputedTiming().duration;
    if (pulse === undefined || typeof duration !== "number") {
      throw new Error("The line that waits has no pulse.");
    }
    pulse.pause();
    pulse.currentTime = duration * share;
  }, part);
}

function colourOf(words: Locator): Promise<string> {
  return words.evaluate((element) => getComputedStyle(element).color);
}

/** How high each folded line under an answer is to press, in pixels, from the top. Measured
 * beside what the checker says: it lets a lower one be where there is room around it. */
function foldedLines(page: Page): Promise<number[]> {
  return page
    .getByRole("log")
    .locator("summary")
    .evaluateAll((lines) =>
      lines.map((line) => line.getBoundingClientRect().height),
    );
}

/** Ask a question, and wait for its answer, which ends in `last`. */
async function converse(
  chat: Chat,
  question: string,
  last: string,
): Promise<void> {
  await chat.ask(question);
  await expect(chat.answers.last()).toContainText(last);
  await chat.answered();
}

/** How long to wait for code in colours, or a diagram drawn: the first of each fetches a
 * large library, while the rest of the suite runs beside it. */
const DRAWN = { timeout: 20_000 };

/** Wait until the block of code of the answer is in its colours. */
async function coloured(chat: Chat): Promise<void> {
  await expect(
    chat.answers.locator('pre span[style*="--shiki-dark"]'),
  ).not.toHaveCount(0, DRAWN);
}

/** What an answer of markdown can hold. The fake model echoes it, as it is laid out here:
 * with a directive in it, it would be given back in one line, and be one paragraph. Its
 * code has a function's parameter and a comment, the two kinds of word whose colour was
 * too faint on the page's ground, the one in the light and the other in the dark, with the
 * themes that code had first. */
const MARKDOWN = [
  "this:",
  "",
  "# A heading",
  "",
  "## A second heading",
  "",
  "> A quote, of a line.",
  "",
  "A sentence with `code in it`, **bold**, *slanted*, ~~struck through~~, a formula, $E = mc^2$, and a link to [the help pages](https://velora.example/help).[^1]",
  "",
  // A link that is a formula alone is a button with a name by what the page writes on the
  // formula, and by nothing else (ADR 0016).
  "The law: [$F = ma$](https://velora.example/law).",
  "",
  // A picture is named and never fetched: quiet words on the muted ground, by the
  // page's own classes (components/chat/markdown.tsx).
  "![a chart](https://velora.example/chart.png)",
  "",
  // HTML is shown as it was written.
  "<b>written as a tag</b>",
  "",
  "| Model | Tyre | Pressure in bar |",
  "|---|---|---|",
  "| Tern 3 | 28 x 1.75 | 4.5 to 6.0 |",
  "",
  "```ts",
  "function pressure(rider: number): number {",
  "  return rider / 20; // in bar",
  "}",
  "```",
  "",
  String.raw`$$p = \frac{m}{w \cdot d}$$`,
  "",
  "```mermaid",
  "flowchart TD",
  "  A[Pump] --> B[Ride]",
  "```",
  "",
  "1. first",
  "    - under it",
  "",
  "- [ ] a box to tick",
  "",
  "---",
  "",
  "[^1]: A note at the foot.",
  "",
  "the last line",
].join("\n");

/** The four kinds of thing in an answer that scroll sideways by themselves, each wider here
 * than a window 390 px wide: a formula that stands alone, a table, a block of code, and a
 * diagram that can't be drawn, shown as it was written. */
const WIDE_THINGS = [
  "this:",
  "",
  String.raw`$$p = \frac{m_{rider} + m_{bicycle} + m_{luggage}}{w_{tyre} \cdot d_{rim}} + \frac{a_1 + a_2 + a_3 + a_4 + a_5 + a_6 + a_7 + a_8}{b}$$`,
  "",
  // Wider than the whole window too, which the table has on the full screen.
  "| Model | Tyre | Pressure in bar | What it is for | Weight in grams |",
  "|---|---|---|---|---|",
  "| Tern 3 | 28 x 1.75 | 4.5 to 6.0 | Commuting on paved roads | 640 |",
  "",
  "```python",
  "def pressure(rider_kilograms: float, tyre_width_millimetres: float) -> float:",
  "    return 0.5",
  "```",
  "",
  "```mermaid",
  "flowchart TD",
  "  A[Pump (to the pressure that is written on the side of the tyre)] --> B[Ride]",
  "```",
  "",
  "the last line",
].join("\n");

for (const scheme of ["light", "dark"] as const) {
  test.describe(`in the ${scheme}`, () => {
    test.use({ colorScheme: scheme });

    test("the checker finds nothing wrong with a new chat, its menu of models, or an answer that waits, at both ends of its line's pulse", async ({
      chat,
      page,
    }) => {
      const picker = pickerOf(page);
      await chat.open();
      await expect(picker.button).toBeVisible();
      await expect(chat.meter("Session")).toBeVisible();
      await expect(chat.theme).toBeVisible();
      await holds(page, "a new chat");

      // Quiet words have a colour of their own. Made of a colour the styles don't have,
      // theirs would be none, and they would be as loud as the words around them: with
      // contrast enough, for the checker.
      const quiet = page.getByText(/^Answered by /);
      expect(await colourOf(quiet)).not.toBe(await colourOf(chat.title));

      await picker.button.click();
      await expect(picker.menu).toBeVisible();
      await holds(page, "the menu of models");
      await page.keyboard.press("Escape");
      await expect(picker.menu).toBeHidden();

      // Kept to the model asked, by its name on its server: the one that names
      // conversations would wait as long before it gave this one its title.
      await chat.ask("[[only: fake-chat]] [[delay: 20]] Which tyre fits?");
      // The line in the answer, which stands there for as long as its model waits. Until
      // the answer's message has begun, some tens of milliseconds, the line stands under
      // the question, another element, which then leaves the page; and one that has left
      // it has no pulse to hold. Taken wherever it stood, the line was the first one here,
      // and on CI that went between its being found and its being held.
      const waiting = chat.answers.getByText("Waiting for the model…");
      await expect(waiting).toBeVisible();
      await heldAt(waiting, 0);
      await holds(page, "an answer that waits, at the beginning of its pulse");
      await heldAt(waiting, 0.5);
      await holds(page, "an answer that waits, at the middle of its pulse");
      // It was the line that was read, both times: its answer hasn't come meanwhile.
      await expect(waiting).toBeVisible();
    });

    test("the checker finds nothing wrong with an answer that another model than the one asked is writing, which the line under it says", async ({
      chat,
      page,
    }) => {
      const picker = pickerOf(page);
      await chat.open();
      await picker.button.click();
      // A model whose server isn't there: the default one answers in its place.
      await picker.row("Away").click();
      await expect(picker.button).toHaveAccessibleName("Model: Away");

      // A word every two seconds, for longer than the checker reads. Kept to the model that
      // answers, as above.
      await chat.ask(
        "[[only: fake-chat]] [[pace: 2]] one two three four five six seven eight nine ten",
      );
      await expect(chat.answers).toContainText("one");
      const line = page.getByRole("list", { name: "What this answer took" });
      await expect(line.getByRole("listitem")).toHaveText([
        "answered by Fake model in place of Away, which couldn't be reached",
      ]);
      await holds(page, "an answer that another model writes, as it arrives");
      // It was read while it arrived: its last word hasn't come meanwhile.
      await expect(chat.stop).toBeVisible();
      await expect(chat.answers).not.toContainText("ten");
    });

    test("the checker finds nothing wrong with an answer of everything that markdown can hold, or with a thought, folded and opened", async ({
      chat,
      page,
    }) => {
      await chat.open();
      await converse(
        chat,
        "[[think: The reader asks about tyres.]] Which tyre fits?",
        "Which tyre fits?",
      );
      await converse(chat, MARKDOWN, "the last line");
      await coloured(chat);
      await expect(
        chat.answers.locator('[data-streamdown="mermaid"] [role=img] svg'),
      ).toBeVisible(DRAWN);
      // All of it is in sight (`HIGH`): the checker says nothing of what it can't read.
      expect(await chat.hidden()).toBe(0);
      await holds(page, "an answer of markdown, and a thought folded");

      await chat.answers.getByText("Thought before answering").click();
      await expect(
        chat.answers.getByText("The reader asks about tyres."),
      ).toBeVisible();
      await holds(page, "an answer of markdown, and a thought opened");

      // In a window of an ordinary height the conversation scrolls, which it never does
      // in one as high as these: what the checker says of a box that scrolls, it says
      // here. Of the words out of sight it decides less, and is sure of nothing wrong.
      await page.setViewportSize({ width: 1280, height: 720 });
      expect(await chat.hidden()).toBeGreaterThan(0);
      await holds(
        page,
        "an answer of markdown, in a window that it scrolls in",
      );
    });

    test("the checker finds nothing wrong with the dialog that shows a link's address, an answer with two versions that is said to be good, or a question being edited", async ({
      chat,
      page,
    }) => {
      await chat.open();
      await converse(
        chat,
        "Read [the help pages](https://velora.example/help).",
        "the help pages",
      );
      await chat.answers
        .getByRole("button", { name: "the help pages" })
        .click();
      const dialog = page.getByRole("dialog", { name: "Open this link?" });
      await expect(dialog).toBeVisible();
      await holds(page, "the dialog that shows a link's address");
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();

      await page.getByRole("button", { name: "Try again" }).click();
      await expect(
        page.getByRole("group", { name: "Versions of this answer" }),
      ).toBeVisible();
      await chat.answered();
      await page.getByRole("button", { name: "Good answer" }).click();
      await expect(
        page.getByRole("button", { name: "Good answer", pressed: true }),
      ).toBeVisible();
      await holds(page, "an answer with two versions, said to be good");

      await page.getByRole("button", { name: "Edit this question" }).click();
      await expect(page.getByText(/^Editing your question/)).toBeVisible();
      await holds(page, "a question being edited");
    });

    test("the checker finds nothing wrong with what an answer's tools did, opened, or with a turn that failed", async ({
      chat,
      page,
    }) => {
      await chat.open();
      await page.getByRole("checkbox", { name: "Use tools" }).check();
      await converse(
        chat,
        '[[call: current_time {"timezone": "Asia/Tokyo"}]] What time is it in Tokyo?',
        "in Asia/Tokyo",
      );
      await page.getByText("1 look at the time", { exact: true }).click();
      await expect(
        page.getByRole("list", { name: "What the tools did" }),
      ).toBeVisible();
      await holds(page, "what an answer's tools did, opened");
      expect(await foldedLines(page)).toEqual([24]);

      // A provider's refusal, and no server's failure, `[[fail: 503]]`: that one counts
      // against the breaker of the model that every test asks.
      await chat.newChat.click();
      await expect(chat.questions).toHaveCount(0);
      await chat.ask("[[error: tool_use_failed]] Which tyre fits?");
      await expect(
        page.getByText(/^The model tried to use a tool/),
      ).toBeVisible();
      await chat.answered();
      await expect(
        page.getByRole("button", { name: "Try again" }),
      ).toBeVisible();
      await holds(page, "a turn that failed");
    });

    test("the checker finds nothing wrong with a file in the box, or under its question, with the passages its answer's model was shown, one opened to its text", async ({
      chat,
      page,
    }) => {
      await chat.open();
      await attach(chat, "Velora Tern care.md", CARE);
      await expect(row(chat, "Velora Tern care.md")).toContainText(
        "Ready",
        READ_WITHIN,
      );
      await holds(page, "a file in the box");

      // The answer, an echo, names the first passage by its number: a button in it.
      await converse(
        chat,
        "How often must I oil my chain [1]?",
        "How often must I oil my chain [1]?",
      );
      await page
        .getByText("2 passages shown to the model, 1 named in the answer")
        .click();
      const passage = page
        .getByRole("list", { name: "Passages shown to the model" })
        .getByRole("listitem")
        .first();
      await passage.locator("summary").click();
      await expect(passage).toContainText(
        "Oil the chain of the Tern every month with a dry lubricant.",
      );
      await holds(page, "the passages under an answer, one of them opened");
      // The line, and the two passages in it.
      expect(await foldedLines(page)).toEqual([24, 24, 24]);
    });

    test("the checker finds nothing wrong with the list of conversations, a title being written in it, the question before a delete, or what a search finds and doesn't", async ({
      chat,
      page,
    }) => {
      await chat.open();
      await chat.converse("Bikes: how to fix a flat tyre?");
      await chat.converse("Bread without yeast?");
      await expect(chat.listed).toHaveCount(2);
      await holds(page, "the list with two conversations");

      const other = chat.list.getByRole("listitem").last();
      await other.hover();
      await other.getByRole("button", { name: /^Rename/ }).click();
      const title = page.getByRole("textbox", { name: "Title" });
      await expect(title).toBeFocused();
      await holds(page, "a title being written");
      await title.press("Escape");

      await other.hover();
      await other.getByRole("button", { name: /^Delete/ }).click();
      const question = chat.list.getByRole("group", { name: /^Delete/ });
      await expect(question).toBeVisible();
      await holds(page, "the question before a delete");
      await question.getByRole("button", { name: "Cancel" }).click();

      const search = chat.list.getByRole("searchbox");
      await search.fill("tyre");
      await expect(chat.list.locator("mark")).not.toHaveCount(0);
      await expect(chat.listed).toHaveCount(1);
      await holds(page, "what a search found");

      await search.fill("unicycle");
      await expect(chat.list.getByText(/^Nothing found\./)).toBeVisible();
      await expect(chat.listed).toHaveCount(0);
      await holds(page, "a search that found nothing");
    });

    test("the checker finds nothing wrong with the instructions' place, the form that signs up, as it is found and refused, or a login that is refused", async ({
      chat,
      page,
    }) => {
      await chat.open();
      await page
        .getByRole("link", { name: "Instructions", exact: true })
        .click();
      await expect(
        chat.main.getByLabel("Instructions", { exact: true }),
      ).toBeVisible();
      await holds(page, "the instructions");

      await chat.open("/signup");
      await expect(chat.email).toBeVisible();
      await expect(chat.meter("Session")).toBeVisible();
      await holds(page, "the form that signs up");
      await chat.main.getByRole("button", { name: "Sign up" }).click();
      await expect(chat.email).toHaveAccessibleDescription(
        "Enter your email address.",
      );
      await holds(page, "the form that signs up, with what is wrong in it");

      await chat.main.getByRole("link", { name: "Log in" }).click();
      await chat.email.fill(`${randomUUID()}@example.com`);
      await chat.password.fill("not the password");
      await chat.main.getByRole("button", { name: "Log in" }).click();
      await expect(
        chat.main.getByText("Wrong email address or password."),
      ).toBeVisible();
      await holds(page, "a login that is refused");
    });

    test("the checker finds nothing wrong with an account's place, a new key in it, its new chat, its inbox, or the place of a chat that isn't in it", async ({
      chat,
      page,
    }) => {
      const { email, keys } = await anAccountsKeys(chat, page);
      await expect(keys.getByLabel("Name", { exact: true })).toBeVisible();
      await holds(page, "an account's place");
      await make(keys, "Deploy script");
      await holds(page, "a new key");

      await chat.newChat.click();
      await expect(chat.box).toBeVisible();
      await expect(chat.accountLink(email)).toBeVisible();
      await holds(page, "an account's new chat");

      await page.getByRole("link", { name: "Inbox", exact: true }).click();
      await expect(
        chat.main.getByText("No chat is waiting for a person."),
      ).toBeVisible();
      await holds(page, "the inbox");

      await chat.open(`/inbox/${randomUUID()}`);
      await expect(
        chat.main.getByText(/^This chat isn’t in the inbox any more/),
      ).toBeVisible();
      await expect(
        chat.main.getByRole("link", { name: "Back to the inbox" }),
      ).toBeVisible();
      await expect(chat.accountLink(email)).toBeVisible();
      await holds(page, "a chat of the inbox that isn't there");
    });
  });
}

test.describe("in a window as narrow as a phone's", () => {
  test.use({ viewport: { width: 390, height: HIGH }, colorScheme: "light" });

  test("the checker finds nothing wrong with the list over the chat, the menu of models, or an answer whose formula, table, code and diagram as written are each wider than their box, and nothing but what is the library's with that table on the full screen", async ({
    chat,
    page,
  }) => {
    const picker = pickerOf(page);
    await chat.open();
    await expect(picker.button).toBeVisible();
    await chat.listButton.click();
    await expect(chat.list).toBeVisible();
    await expect(chat.meter("Session")).toBeVisible();
    await holds(page, "the list over the chat");
    await page.keyboard.press("Escape");
    await expect(chat.list).toBeHidden();

    await picker.button.click();
    await expect(picker.menu).toBeVisible();
    await holds(page, "the menu of models");
    await page.keyboard.press("Escape");
    await expect(picker.menu).toBeHidden();

    await converse(chat, WIDE_THINGS, "the last line");
    await coloured(chat);
    const asWritten = chat.answers.getByText(
      "This diagram can't be drawn as it was written.",
    );
    await expect(asWritten).toBeVisible(DRAWN);
    // Each of the four scrolls sideways here, and by itself: the checker says nothing of a
    // box that doesn't.
    for (const scroller of [
      chat.answers.locator(".katex-display > .katex"),
      chat.answers.locator('[data-streamdown="table"]').locator("xpath=.."),
      chat.answers.locator('[data-streamdown="code-block-body"]'),
      asWritten.locator("xpath=following-sibling::pre"),
    ]) {
      expect(
        await scroller.evaluate(
          (element) => element.scrollWidth - element.clientWidth,
        ),
      ).toBeGreaterThan(0);
    }
    await holds(
      page,
      "an answer whose formula, table, code and diagram as written are wider than their boxes",
    );

    // The table's own button: the diagram has one of the same name.
    await chat.answers
      .locator('[data-streamdown="table-wrapper"]')
      .getByRole("button", { name: "View fullscreen" })
      .click();
    await expect(
      page.locator('[data-streamdown="table-fullscreen"]'),
    ).toBeVisible();
    await holds(page, "the table on the full screen", [THE_TABLES_FULL_SCREEN]);
  });
});
