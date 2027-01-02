// Code is coloured in a worker, off the page's thread (ADR 0016, revision "code is
// coloured in a worker"): on the page's own thread, a first block of TypeScript kept
// the page still for as long as 1.5 s. What only a real browser shows: that the worker
// starts with the first block of code, that there is one, and that what it answers is
// drawn. How long anything takes is not asserted: no test may depend on how fast a
// machine is.
//
// And a block of code has its real height from the first layout, also far from the
// window (app/globals.css): the markdown library would draw it as a smaller
// placeholder until it had been near the window. So a conversation left with a line of
// code at the top of the window opens again at that line. In a window of another width it
// opens at the same share of the block that was there, which for plain words is about the
// same line.
//
// A diagram is drawn only once it has been near the window, and can't have its own height
// before: its block keeps its placeholder's height until then, and what stands under it
// stays where its reader has it, or the diagram's own top for a reader whom the page has
// just put there (app/globals.css).
//
// The fake model echoes the question, so a question that holds blocks of code after an
// empty line is answered with those blocks.
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";

/** A block of code, with its language's name above it. */
const CODE_BLOCK = '[data-streamdown="code-block"]';

/** A question whose echo holds these blocks of code, each in its language. */
function withCode(...blocks: [language: string, code: string][]): string {
  return [
    "this:",
    ...blocks.flatMap(([language, code]) => [
      "",
      `\`\`\`${language}`,
      code,
      "```",
    ]),
  ].join("\n");
}

/** Wait until a block of code (`CODE_BLOCK`) is shown in colours. A token with colours
 * carries the dark theme's too; code that has none yet is plain, in the colour around
 * it. */
async function coloured(block: Locator): Promise<void> {
  await expect(
    block.locator('pre span[style*="--shiki-dark"]'),
  ).not.toHaveCount(0);
}

test("code is coloured by a worker, which starts with the first block of code", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask("Which saddle fits a road bike?");
  await expect(chat.answers).toHaveText("Echo: Which saddle fits a road bike?");
  await chat.answered();
  // A page that has shown no code has started no worker.
  expect(page.workers()).toEqual([]);

  await chat.ask(
    withCode(["ts", "const wheels: number = 2; // a road bike's, at least"]),
  );
  const typescript = chat.answers.nth(1).locator(CODE_BLOCK);
  await expect(typescript.locator("pre")).toContainText(
    "const wheels: number = 2;",
  );
  // A keyword, in the light theme's colour for it.
  await expect(
    typescript.locator("pre span", { hasText: /^const$/ }),
  ).toHaveAttribute("style", /--sdm-c: ?#[0-9a-f]{6}/i);
  await coloured(typescript);
  await expect.poll(() => page.workers().length).toBe(1);
  await chat.answered();

  await chat.ask(withCode(["css", ".saddle { margin: 0 auto; color: #333; }"]));
  const css = chat.answers.nth(2).locator(CODE_BLOCK);
  await expect(css.locator("pre")).toContainText(".saddle");
  await coloured(css);
  expect(page.workers()).toHaveLength(1);
});

test("a stored conversation with code in several languages is coloured after a reload", async ({
  chat,
  page,
}) => {
  // The first three are the languages that kept the page still the longest.
  await chat.open();
  await chat.ask(
    withCode(
      [
        "ts",
        [
          "/* Velora Cycles: the parts of a bike. */",
          'const parts: string[] = ["saddle", "chain"];',
        ].join("\n"),
      ],
      ["css", ".saddle {\n  margin: 0 auto;\n}"],
      [
        "cpp",
        "#include <vector>\n\nint main() {\n  std::vector<int> spokes(32);\n  return 0;\n}",
      ],
      ["python", "def total(prices):\n    return sum(prices)"],
    ),
  );
  const blocks = chat.answers.locator(CODE_BLOCK);
  await expect(blocks).toHaveCount(4);
  await chat.answered();

  await page.reload();

  await expect(blocks).toHaveCount(4);
  for (const language of ["ts", "css", "cpp", "python"]) {
    await coloured(
      chat.answers.locator(`${CODE_BLOCK}[data-language="${language}"]`),
    );
  }
  // The page before the reload took its worker with it.
  await expect.poll(() => page.workers().length).toBe(1);
});

/** A block of code of `count` lines, each its own: `const spoke1 = 1;` and on. */
function spokes(count: number): string {
  return Array.from(
    { length: count },
    (_, index) => `const spoke${String(index + 1)} = ${String(index + 1)};`,
  ).join("\n");
}

/** A question of `count` lines of plain words, whose echo is as long: what puts the
 * conversation's earlier messages far above the window. */
function aLongQuestion(count: number): string {
  return Array.from(
    { length: count },
    (_, index) => `Rim ${String(index + 1)}`,
  ).join("\n");
}

/** Ask for an answer with a block of code of `lines` lines, and then a long question
 * below it, and wait for both answers. */
async function codeAndThenMore(chat: Chat, lines: number): Promise<void> {
  await andThenMore(chat, withCode(["ts", spokes(lines)]));
  await expect(chat.answers.locator(CODE_BLOCK)).toHaveCount(1);
}

/** Ask `question`, and then a long one below it, and wait for both answers. */
async function andThenMore(chat: Chat, question: string): Promise<void> {
  // Room for both of the waits below: a test has 30 s by itself.
  test.setTimeout(60_000);
  await chat.open();
  await chat.ask(question);
  await expect(chat.answers).toHaveCount(1);
  // Each answer is long: on a busy machine one of them took 5.04 s, past the 5 s a look
  // waits by itself, which is all `chat.answered()` gives it.
  await expect(chat.send).toBeVisible({ timeout: 20_000 });
  await chat.answered();
  await chat.ask(aLongQuestion(100));
  await expect(chat.answers).toHaveCount(2);
  await expect(chat.send).toBeVisible({ timeout: 20_000 });
  await chat.answered();
}

/** Wait for `frames` frames of the page. */
async function frames(page: Page, frames: number): Promise<void> {
  await page.evaluate(
    (left) =>
      new Promise<void>((resolve) => {
        const next = (count: number) => {
          requestAnimationFrame(() => {
            if (count > 1) {
              next(count - 1);
            } else {
              resolve();
            }
          });
        };
        next(left);
      }),
    frames,
  );
}

/** How high a block is, and how far above the window's top its bottom is, in windows. */
function heightAndPlace(
  block: Locator,
): Promise<{ height: number; above: number }> {
  return block.evaluate((element) => {
    const scroller = element.closest('[role="log"]')?.parentElement;
    const box = element.getBoundingClientRect();
    return {
      height: box.height,
      above:
        scroller === null || scroller === undefined
          ? 0
          : (scroller.getBoundingClientRect().top - box.bottom) /
            scroller.clientHeight,
    };
  });
}

test("a block of code far above the window is as high before it has been in view as after", async ({
  chat,
  page,
}) => {
  await codeAndThenMore(chat, 40);
  // Its elements drawn anew, with the conversation at its end, far below the block: a
  // browser remembers a block's height only for as long as its element lives.
  await page.reload();
  await expect(chat.answers).toHaveCount(2);
  await frames(page, 3);
  const block = chat.answers.first().locator(CODE_BLOCK);

  const before = await heightAndPlace(block);
  await block.evaluate((element) => {
    element.scrollIntoView();
  });
  await frames(page, 3);
  const after = await block.evaluate(
    (element) => element.getBoundingClientRect().height,
  );

  // The controls: it was more than a window above, and its 40 lines are far taller
  // than the library's placeholder of 200 pixels and its frame.
  expect(before.above).toBeGreaterThan(1);
  expect(after).toBeGreaterThan(500);
  expect(Math.abs(before.height - after)).toBeLessThanOrEqual(1);
});

/** A diagram's block, with its language's name above it: drawn, not drawn yet, or shown
 * as it was written. */
const DIAGRAM_BLOCK = '[data-streamdown="mermaid-block"]';

/** The drawing in it, once it is drawn. */
const DRAWING = '[role="img"] > svg';

/** How long to wait for a diagram to be drawn after the page was loaded: the first one
 * fetches a large library, while the rest of the suite runs beside it. */
const DRAWN = { timeout: 20_000 };

/** A question whose echo has a diagram in it that is far higher than its placeholder once it
 * is drawn, and a paragraph, `under`, right under it. */
function withADiagram(under: string): string {
  return [
    "this:",
    "",
    "A wheel is built in six steps.",
    "",
    "```mermaid",
    "flowchart TD",
    "  A[Lace the spokes] --> B[Tighten them]",
    "  B --> C[Centre the rim]",
    "  C --> D[True it]",
    "  D --> E[Stress the spokes]",
    "  E --> F[True it again]",
    "```",
    "",
    under,
  ].join("\n");
}

/** How high a diagram's block is, how much of that is room that nothing in it takes, and
 * the least it may be by the page's styles, in pixels, with the page's letters as large as
 * `letters`. */
function roomIn(
  block: Locator,
  letters: number,
): Promise<{ height: number; spare: number; least: number }> {
  return block.evaluate((element, size) => {
    const root = document.documentElement;
    root.style.fontSize = `${String(size)}px`;
    const { paddingBottom, borderBottomWidth, minHeight } =
      getComputedStyle(element);
    const box = element.getBoundingClientRect();
    const last = element.lastElementChild?.getBoundingClientRect().bottom;
    const seen = {
      height: box.height,
      spare:
        box.bottom -
        parseFloat(borderBottomWidth) -
        parseFloat(paddingBottom) -
        (last ?? NaN),
      least: parseFloat(minHeight),
    };
    root.style.fontSize = "";
    return seen;
  }, letters);
}

/** What a diagram's block was like at the start of one frame, in pixels: how high it was,
 * and where the top of the first thing under it stood in the window. */
interface DiagramFrame {
  height: number;
  under: number;
}

/** In the page, for a diagram's block: put the reader where the block crosses the top edge
 * of the part that scrolls, with its last 150 pixels and the paragraph under it, `text`, in
 * the window; and from then on note at the start of each frame how high the block is and
 * where that paragraph stands. By the place of the scroller alone, no wheel: whatever moves
 * after that is the page's doing, or the browser's. */
function comeUpToTheDiagram(block: Element, text: string): void {
  const scroller = block.closest('[role="log"]')?.parentElement;
  const under = [...document.querySelectorAll('[role="log"] article p')].find(
    (each) => each.textContent === text,
  );
  if (scroller === null || scroller === undefined || under === undefined) {
    throw new Error("The diagram, or what is under it, isn't on the page.");
  }
  const seen: DiagramFrame[] = [];
  Reflect.set(window, "diagramFrames", seen);
  scroller.scrollTop +=
    block.getBoundingClientRect().bottom -
    scroller.getBoundingClientRect().top -
    150;
  function look(paragraph: Element) {
    seen.push({
      height: block.getBoundingClientRect().height,
      under: paragraph.getBoundingClientRect().top,
    });
    requestAnimationFrame(() => {
      look(paragraph);
    });
  }
  look(under);
}

test("a diagram that is drawn as its reader comes up to it gets no lower on the way, and moves nothing under it", async ({
  chat,
  page,
}) => {
  const under = "A wheel built so stays true for years.";
  await andThenMore(chat, withADiagram(under));
  // Drawn anew, with the conversation at its end: the diagram was in view as it arrived.
  await page.reload();
  await expect(chat.answers).toHaveCount(2);
  const block = chat.answers.first().locator(DIAGRAM_BLOCK);
  const drawing = block.locator(DRAWING);
  await expect(block).toHaveCount(1);
  await frames(page, 3);

  // The controls: it is far above the window, and not drawn.
  expect((await heightAndPlace(block)).above).toBeGreaterThan(2);
  await expect(drawing).toHaveCount(0);
  // Its least height is its placeholder's, no more and no less, with large letters too.
  for (const letters of [16, 32]) {
    const { height, spare, least } = await roomIn(block, letters);
    expect(Math.abs(spare)).toBeLessThanOrEqual(0.1);
    expect(Math.abs(height - least)).toBeLessThanOrEqual(0.1);
  }

  await block.evaluate(comeUpToTheDiagram, under);
  await expect(drawing).toHaveCount(1, DRAWN);
  await frames(page, 3);
  const seen = await page.evaluate(
    () => Reflect.get(window, "diagramFrames") as DiagramFrame[],
  );

  const first = seen[0];
  const last = seen.at(-1);
  if (first === undefined || last === undefined) {
    throw new Error("No frame was seen.");
  }
  // The controls: these frames saw it change its height, above the window's top edge.
  expect(last.height).toBeGreaterThan(first.height + 50);
  expect(seen.filter(({ height }) => height < first.height - 1)).toEqual([]);
  expect(
    seen.filter(({ under: top }) => Math.abs(top - first.under) > 1),
  ).toEqual([]);
});

/** Where the top edge of the part that scrolls was at the start of one frame, in pixels
 * below the top of a diagram's block, less than nothing above it; and how high the block
 * was. */
interface EdgeInDiagram {
  edge: number;
  height: number;
}

/** In the page: from now on, note that of each frame, from the first that shows a diagram's
 * block. */
function watchTheEdge(): void {
  const seen: EdgeInDiagram[] = [];
  Reflect.set(window, "edgeInDiagram", seen);
  function look() {
    const block = document.querySelector('[data-streamdown="mermaid-block"]');
    const scroller = block?.closest('[role="log"]')?.parentElement;
    if (block !== null && scroller !== null && scroller !== undefined) {
      const { top, height } = block.getBoundingClientRect();
      seen.push({ edge: scroller.getBoundingClientRect().top - top, height });
    }
    requestAnimationFrame(look);
  }
  requestAnimationFrame(look);
}

for (const { where, by } of [
  { where: "in a diagram", by: 100 },
  { where: "right over a diagram", by: -8 },
]) {
  test(`a conversation left ${where} opens there again, and stays there as the diagram is drawn anew`, async ({
    chat,
    page,
  }) => {
    await andThenMore(
      chat,
      withADiagram("A wheel built so stays true for years."),
    );
    const block = chat.answers.first().locator(DIAGRAM_BLOCK);
    const drawing = block.locator(DRAWING);
    // The reader goes to it, and to where they leave it once it is drawn.
    const goTo = (into: number) =>
      block.evaluate((element, below) => {
        const scroller = element.closest('[role="log"]')?.parentElement;
        if (scroller === null || scroller === undefined) {
          throw new Error("The diagram is in nothing that scrolls.");
        }
        const edge = () =>
          scroller.getBoundingClientRect().top -
          element.getBoundingClientRect().top;
        scroller.scrollTop += below - edge();
        return edge();
      }, into);
    await goTo(0);
    await expect(drawing).toHaveCount(1, DRAWN);
    const left = await goTo(by);
    await expect(
      page.getByRole("button", { name: "Go to the newest message" }),
    ).toBeVisible();
    await chat.newChat.click();
    await expect(chat.questions).toHaveCount(0);
    await page.evaluate(watchTheEdge);

    await chat.listed.first().click();

    await expect(chat.answers).toHaveCount(2);
    await expect(drawing).toHaveCount(1, DRAWN);
    await frames(page, 3);
    const seen = await page.evaluate(
      () => Reflect.get(window, "edgeInDiagram") as EdgeInDiagram[],
    );
    const first = seen[0];
    const last = seen.at(-1);
    if (first === undefined || last === undefined) {
      throw new Error("No frame was seen.");
    }
    // The controls: the reader left it where the test says, and these frames saw it drawn.
    expect(Math.abs(left - by)).toBeLessThanOrEqual(1);
    expect(last.height).toBeGreaterThan(first.height + 50);
    // Where they left it, to within a line: what a diagram's block holds stands 16 pixels
    // lower while that is its placeholder.
    expect(Math.abs(first.edge - left)).toBeLessThan(24);
    expect(seen.filter(({ edge }) => Math.abs(edge - first.edge) > 1)).toEqual(
      [],
    );
  });
}

test("a diagram that can't be drawn is as high as what it holds, with no room kept for a drawing", async ({
  chat,
}) => {
  await chat.open();
  await chat.ask(
    [
      "this:",
      "",
      "```mermaid",
      "flowchart TD",
      "  A[Ask (once)] --> B",
      "```",
    ].join("\n"),
  );
  await chat.answered();
  await expect(
    chat.answers.getByText("This diagram can't be drawn as it was written."),
  ).toBeVisible();

  const { height, spare } = await roomIn(
    chat.answers.locator(DIAGRAM_BLOCK),
    16,
  );

  expect(Math.abs(spare)).toBeLessThanOrEqual(0.1);
  // The placeholder alone, without what stands around it, is 200.
  expect(height).toBeLessThan(200);
});

/** In the page: from now on, at the start of each frame, note how far below the top of
 * the line of code that holds `text` the top of the part that scrolls is, in pixels,
 * from the first frame that shows that line. */
function watchLine(text: string): void {
  const offsets: number[] = [];
  Reflect.set(window, "lineOffsets", offsets);
  function look() {
    const scroller = document.querySelector('[role="log"]')?.parentElement;
    const line = [
      ...document.querySelectorAll('[role="log"] article pre code > span'),
    ].find((each) => each.textContent.includes(text));
    if (scroller !== null && scroller !== undefined && line !== undefined) {
      offsets.push(
        scroller.getBoundingClientRect().top - line.getBoundingClientRect().top,
      );
    }
    requestAnimationFrame(look);
  }
  requestAnimationFrame(look);
}

test("a conversation left with a line of code at the top of the window opens again at that line, from its first frame", async ({
  chat,
  page,
}) => {
  await codeAndThenMore(chat, 60);
  // The reader goes up to the 30th line of the answer's code, a few pixels into it.
  const left = await chat.answers
    .first()
    .locator(CODE_BLOCK)
    .evaluate((block) => {
      const scroller = block.closest('[role="log"]')?.parentElement;
      const line = [...block.querySelectorAll("pre code > span")].find((each) =>
        each.textContent.includes("spoke30 "),
      );
      if (scroller === null || scroller === undefined || line === undefined) {
        throw new Error("The line to go to isn't on the page.");
      }
      const top = () => scroller.getBoundingClientRect().top;
      scroller.scrollTop += line.getBoundingClientRect().top - top() + 6;
      return top() - line.getBoundingClientRect().top;
    });
  await expect(
    page.getByRole("button", { name: "Go to the newest message" }),
  ).toBeVisible();
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await page.evaluate(watchLine, "spoke30 ");

  await chat.listed.first().click();

  await expect(chat.answers).toHaveCount(2);
  await expect
    .poll(() =>
      page.evaluate(
        () => (Reflect.get(window, "lineOffsets") as number[]).length,
      ),
    )
    .toBeGreaterThan(20);
  const offsets = await page.evaluate(
    () => Reflect.get(window, "lineOffsets") as number[],
  );
  // The control: the reader was a few pixels into that line.
  expect(Math.abs(left - 6)).toBeLessThanOrEqual(1);
  expect(offsets.filter((offset) => Math.abs(offset - left) > 2)).toEqual([]);
});

/** One paragraph of 200 short sentences, each with its number: "Spoke 101 is true.", up to
 * 300. By its number the same words are found again, wherever a window folds them, and with
 * three figures each they are all as long as each other: a share of the paragraph's height
 * is the same share of its words at any width. Of "Spoke 230" a word is in bold, and of
 * "Spoke 250" one is code. */
function sentences(): string {
  const words = new Map([
    [230, "**true**"],
    [250, "`true`"],
  ]);
  return Array.from({ length: 200 }, (_, index) => {
    const number = index + 101;
    return `Spoke ${String(number)} is ${words.get(number) ?? "true"}.`;
  }).join(" ");
}

/** In the page, for that paragraph: where the words "Spoke `number`" stand, one before the
 * word in bold, how far below the top edge of the part that scrolls the line they are on
 * begins, and how high a line is, in pixels. Read from the browser's own box around those
 * letters of the text. */
function whereIsSpoke(
  paragraph: Element,
  number: number,
): { below: number; line: number } {
  const scroller = paragraph.closest('[role="log"]')?.parentElement;
  const text = paragraph.firstChild;
  const words = `Spoke ${String(number)} `;
  const at = paragraph.textContent.indexOf(words);
  if (
    scroller === null ||
    scroller === undefined ||
    !(text instanceof Text) ||
    at === -1
  ) {
    throw new Error("The words to look for aren't on the page.");
  }
  const letters = document.createRange();
  letters.setStart(text, at);
  letters.setEnd(text, at + "Spoke".length);
  return {
    below:
      letters.getBoundingClientRect().top -
      scroller.getBoundingClientRect().top,
    line: parseFloat(getComputedStyle(paragraph).lineHeight),
  };
}

test("a conversation left in the middle of a long paragraph opens at the same words in a window as narrow as a phone's", async ({
  chat,
  page,
}) => {
  await andThenMore(chat, ["this:", "", sentences()].join("\n"));
  const paragraph = chat.answers.first().locator("p").nth(1);
  // The control: the two words set apart are there, further down than the reader goes.
  await expect(paragraph.locator(":scope > *")).toHaveText(["true", "true"]);
  // The reader goes to the middle of it, a few pixels into the line.
  const from = await paragraph.evaluate(whereIsSpoke, 200);
  await chat.scroller.evaluate((scroller, by) => {
    scroller.scrollTop += by;
  }, from.below + 4);
  await expect(
    page.getByRole("button", { name: "Go to the newest message" }),
  ).toBeVisible();
  const sizeOf = (block: Locator) =>
    block.evaluate((element) => {
      const { width, height } = element.getBoundingClientRect();
      return { width, height };
    });
  const wide = await sizeOf(paragraph);
  const left = await paragraph.evaluate(whereIsSpoke, 200);
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);

  await page.setViewportSize({ width: 390, height: 720 });
  await page.goBack();

  await expect(chat.answers).toHaveCount(2);
  // The controls: those words were at the top edge, and the paragraph is half as wide now
  // and far higher. As many pixels below its top as they were, or above the word in bold, the
  // reader would be at words a long way from them.
  expect(Math.abs(left.below)).toBeLessThan(left.line);
  const narrow = await sizeOf(paragraph);
  expect(narrow.width).toBeLessThan(wide.width / 2);
  expect(narrow.height).toBeGreaterThan(wide.height * 1.5);
  const now = await paragraph.evaluate(whereIsSpoke, 200);
  expect(Math.abs(now.below - left.below)).toBeLessThan(1.5 * now.line);
});
