// Under an answer that has ended, one quiet line says what it took (ADR 0015, revision
// "an answer says what it took"), and, where more than one model is on offer, as on this
// stack, which model wrote it (ADR 0032, revision "an answer says which model wrote it,
// where there is a choice"). What only the whole stack shows: the server's own clock and
// counts behind the line, a page that keeps it in view, the same words once the
// conversation is read again, and the line laid out by the real styles in a narrow window,
// where its items take several rows (ADR 0032, revision "an answer's line has no dot where
// a row begins"). The rules and their words are the component tests'
// (lib/chat/figures.test.ts, components/chat/figures.test.tsx,
// components/chat/answered-by.test.tsx).
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { pickerOf } from "./models";

// A screen small enough that the conversation runs past its end.
test.use({ viewport: { width: 1000, height: 600 } });

/** Thirty short paragraphs, which the fake model echoes a word at a time, over about a
 * second: its server says nothing of how long it took to write them, so the page counts
 * the rate by the server's clock. Short, since the first question's directives hold
 * the worker's title job as long. */
const QUESTION = `[[pace: 0.035]] ${Array.from({ length: 30 }, (_, index) => `line${String(index)}`).join("\n\n")}`;

test("an answer that has ended says how fast, how soon, what it cost and which model wrote it, in view, and the same once read again", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask(QUESTION);
  const took = page.getByRole("list", { name: "What this answer took" });
  const figures = took.getByRole("listitem");

  await expect(chat.answers).toContainText("line29");
  await chat.answered();

  await expect(figures).toHaveText([
    /^(\d\.\d|\d[\d,]*) tokens a second$/,
    /^first word after (\d+ ms|\d\.\d s|\d+ s)$/,
    /^\d[\d,]* credits?$/,
    // The default model, which nobody chose: the stack offers six more.
    "answered by Fake model",
  ]);
  // The conversation is longer than the screen, and the page followed its end: the line,
  // one row here, is in view to its last item. Not asked of the line itself, which is
  // never whole in view to a browser: it cuts off the dot its first item begins with.
  expect(await chat.hidden()).toBeGreaterThan(0);
  await expect(figures.last()).toBeInViewport({ ratio: 1 });
  const before = await figures.allTextContents();

  await page.reload();

  await expect(chat.answers).toContainText("line29");
  await expect(figures).toHaveText(before);
});

// In the frame in which an answer ends, the page draws all of its words once more. The
// line is drawn in a later one: together they took Safari's engine past what a frame
// may take at the end of a long answer (ADR 0015, revision "what an answer took comes
// a frame after its last words"). Which frame draws what, only a real browser says.
test("the line is drawn in a later frame than the answer's last words", async ({
  chat,
  page,
}) => {
  await chat.open();
  // At every frame, before it is drawn: is an answer being written, and is the line
  // on the page?
  await page.evaluate(() => {
    const seen: { writing: boolean; line: boolean }[] = [];
    (window as unknown as { seen: typeof seen }).seen = seen;
    const look = () => {
      seen.push({
        writing:
          document.querySelector('[role="log"]')?.getAttribute("aria-busy") ===
          "true",
        line:
          document.querySelector('ul[aria-label="What this answer took"]') !==
          null,
      });
      requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  });

  await chat.ask("[[pace: 0.02]] one two three four five six seven eight");
  await chat.answered();
  await expect(
    page.getByRole("list", { name: "What this answer took" }),
  ).toBeVisible();

  const seen = await page.evaluate(
    () =>
      (window as unknown as { seen: { writing: boolean; line: boolean }[] })
        .seen,
  );
  // The first frame that finds the answer over finds no line yet. That it came, the
  // page has shown above: whether a frame has noted it by now is a matter of when
  // this is read.
  const ended = seen.findIndex(
    (frame, index) => !frame.writing && seen[index - 1]?.writing === true,
  );
  expect(ended).toBeGreaterThan(0);
  expect(seen[ended]?.line).toBe(false);
});

/** One item of the line under an answer, as it is drawn, in pixels of the window. */
interface Item {
  top: number;
  bottom: number;
  /** How many rows its words take. */
  rows: number;
  /** Where its words begin, and where they end. */
  from: number;
  to: number;
  /** Its dot's edges, and how far the dot's middle is from the middle of the item's
   * height. */
  dot: { left: number; right: number; off: number };
  /** Whether the dot's left end, its middle and its right end are seen, as the browser
   * says which element is there: nothing that the line cuts off is. By whole pixels of
   * the screen: of a dot that begins within one, an end may be told as what is beside
   * it, and the middle never is. */
  seen: { left: boolean; middle: boolean; right: boolean };
}

/** How the line `list` is drawn. */
function drawn(list: Locator): Promise<Item[]> {
  return list.getByRole("listitem").evaluateAll((items) =>
    items.map((item) => {
      const dot = item.querySelector("span[aria-hidden]");
      if (dot === null || item.lastChild === null) {
        throw new Error("An item of the line has no dot, or no words.");
      }
      const range = document.createRange();
      range.selectNode(item.lastChild);
      const words = range.getBoundingClientRect();
      const box = item.getBoundingClientRect();
      const row = Number.parseFloat(getComputedStyle(item).lineHeight);
      const at = dot.getBoundingClientRect();
      const middle = at.top + at.height / 2;
      const isSeen = (along: number) =>
        document.elementFromPoint(at.left + along, middle) === dot;
      return {
        top: box.top,
        bottom: box.bottom,
        rows: Math.round(box.height / row),
        from: words.left,
        to: words.right,
        dot: {
          left: at.left,
          right: at.right,
          off: Math.abs(middle - (box.top + box.height / 2)),
        },
        seen: {
          left: isSeen(0.25),
          middle: isSeen(at.width / 2),
          right: isSeen(at.width - 0.25),
        },
      };
    }),
  );
}

/** In a window 320 px wide, where the line under an answer takes several rows, ask the
 * default model, which answers itself, and then the model called `title`, in whose place
 * the default one answers, and hold what each line is held to there. What the second
 * line's last item says is `last`, and its rows are `rows` at the least. */
async function beginsEachRowWithWords(
  chat: Chat,
  page: Page,
  title: string,
  last: string,
  rows: number,
): Promise<void> {
  await page.setViewportSize({ width: 320, height: 640 });
  const picker = pickerOf(page);
  const lines = page.getByRole("list", { name: "What this answer took" });
  await chat.open();
  await expect(picker.button).toBeVisible();
  await chat.ask("Name a bike part.");
  await expect(chat.answers).toHaveText("Echo: Name a bike part.");
  await chat.answered();

  // When the first word came and the credits share a row, with a dot between them.
  const own = await heldByItsRows(chat, page, lines);
  expect(own.beside).toBeGreaterThan(0);

  await picker.button.click();
  await picker.row(title).click();
  await expect(picker.button).toHaveAccessibleName(`Model: ${title}`);
  await chat.ask("Name another.");
  await expect(chat.answers.last()).toHaveText("Echo: Name another.");
  await chat.answered();
  await expect(lines).toHaveCount(2);
  await expect(lines.last().getByRole("listitem").last()).toHaveText(last);

  // The credits say whose price they were, and the last item begins a row after them and
  // folds.
  const { items } = await heldByItsRows(chat, page, lines.last());
  expect(items.at(-1)?.top).toBeGreaterThan(items[0]?.top ?? Infinity);
  expect(items.at(-1)?.rows).toBeGreaterThanOrEqual(rows);
}

/** Hold that each row of the line `list`, under the last answer, begins with words, at the
 * edge of the conversation's column, that a dot stands between two items of one row alone,
 * what the line cuts off, and that nothing scrolls sideways. Returns the items as they are
 * drawn, and how many of them stand beside the one before.
 *
 * On a machine so slow that the answer took a quarter of a second to write there is a rate
 * before the other items, and maybe a row more: so each item is held to its own place, by
 * whether it stands beside the one before it or under it. */
async function heldByItsRows(
  chat: Chat,
  page: Page,
  list: Locator,
): Promise<{ items: Item[]; beside: number }> {
  const items = await drawn(list);
  // The conversation's column, whose left edge the answer begins at.
  const edge = (await chat.answers.last().boundingBox())?.x ?? NaN;
  let beside = 0;
  for (const [index, item] of items.entries()) {
    const before = items[index - 1];
    if (before !== undefined && item.top === before.top) {
      beside += 1;
      // Between two items of a row stands the second one's dot, 8 px from each, at the
      // middle of the row: both items have one row. One that folds is wider than a row,
      // so it begins one, and its dot is among those that aren't seen.
      expect(item.seen.middle).toBe(true);
      expect(item.dot.left - before.to).toBeCloseTo(8, 0);
      expect(item.from - item.dot.right).toBeCloseTo(8, 0);
      expect([before.rows, item.rows]).toEqual([1, 1]);
      expect(item.dot.off).toBeLessThanOrEqual(1);
    } else {
      // What begins a row, the first or a later one, begins with its words, at that edge,
      // and nothing is seen of its dot.
      expect(item.top).toBeGreaterThanOrEqual(before?.bottom ?? 0);
      expect(Math.abs(item.from - edge)).toBeLessThan(0.5);
      expect(item.seen).toEqual({ left: false, middle: false, right: false });
    }
  }
  // The list cuts off what it draws left of the column's edge, and nothing else: at its
  // three other edges the cut lies a line's height outside it. At the list's own edge it
  // took the tail of a letter under the last row, in two engines (ADR 0032, the
  // revision's "Measured").
  const cut = await list.evaluate((line) => {
    const styled = getComputedStyle(line);
    const sides =
      /^inset\((-?[\d.]+)px (-?[\d.]+)px (-?[\d.]+)px (-?[\d.]+)px\)$/.exec(
        styled.clipPath,
      );
    return {
      sides: sides === null ? [] : sides.slice(1).map(Number),
      row: Number.parseFloat(styled.lineHeight),
      from: line.getBoundingClientRect().left,
    };
  });
  expect(cut.sides).toHaveLength(4);
  const [top = NaN, right = NaN, bottom = NaN, left = NaN] = cut.sides;
  expect(Math.abs(cut.from + left - edge)).toBeLessThan(0.5);
  expect(Math.max(top, right, bottom)).toBeLessThanOrEqual(-cut.row);
  // No part of the line is left of the window, nor does anything scroll sideways.
  const box = await list.boundingBox();
  expect(box?.x).toBeGreaterThanOrEqual(0);
  expect(
    await page.evaluate(() => {
      const { scrollWidth, clientWidth } = document.documentElement;
      return scrollWidth - clientWidth;
    }),
  ).toBe(0);
  expect(
    await chat.scroller.evaluate(
      (scroller) => scroller.scrollWidth - scroller.clientWidth,
    ),
  ).toBe(0);
  return { items, beside };
}

test("in a narrow window each row of the line begins with words, and a dot stands between two items of one row alone", async ({
  chat,
  page,
}) => {
  await beginsEachRowWithWords(
    chat,
    page,
    "Away",
    "answered by Fake model in place of Away, which couldn't be reached",
    2,
  );
});

test("so it is under the longest titles there can be, each one word, which fold over several rows", async ({
  chat,
  page,
}) => {
  // 80 characters, the longest that a models file takes, in one word: no title of the
  // stack's is that long, so two are given to the page on their way to it.
  const asked = "away".repeat(20);
  const answering = "fake".repeat(20);
  const titles = new Map([
    ["away", asked],
    ["standard", answering],
  ]);
  await page.route("**/api/models", async (route) => {
    const response = await route.fetch();
    const listed = (await response.json()) as {
      models: { id: string; title: string }[];
    };
    const models = listed.models.map((model) => ({
      ...model,
      title: titles.get(model.id) ?? model.title,
    }));
    await route.fulfill({ response, json: { ...listed, models } });
  });

  await beginsEachRowWithWords(
    chat,
    page,
    asked,
    `answered by ${answering} in place of ${asked}, which couldn't be reached`,
    3,
  );
});
