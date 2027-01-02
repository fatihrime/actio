// What an answer looks like in a real browser, and what it is kept from doing
// (ADR 0016). The fake model echoes the question, so a test writes the answer it wants
// to see as its question. The first line gets the echo's "Echo: " before it.
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";

import type { Locator } from "@playwright/test";

import { expect, test } from "./chat";

test("an answer in markdown is formatted: headings, formulas, a table, coloured code", async ({
  chat,
}) => {
  await chat.open();
  await chat.ask(
    [
      "this:",
      "",
      "## Bike parts",
      "",
      "The **saddle** costs $5 and the chain $10. Energy is $E = mc^2$.",
      "",
      "$$x = \\frac{-b}{2a}$$",
      "",
      "| Part | Use |",
      "| --- | --- |",
      "| Tyres | Grip<br>Comfort |",
      "",
      "```python",
      "print('saddle')",
      "```",
    ].join("\n"),
  );
  const answer = chat.answers;

  await expect(
    answer.getByRole("heading", { level: 2, name: "Bike parts" }),
  ).toBeVisible();
  await expect(answer).toContainText("costs $5 and the chain $10");
  // Two formulas, one of them on a line of its own.
  await expect(answer.locator(".katex")).toHaveCount(2);
  await expect(answer.locator(".katex-display")).toHaveCount(1);
  // The one tag that is obeyed, where models write it: a line break in a cell.
  await expect(
    answer.getByRole("cell", { name: "Grip Comfort" }).locator("br"),
  ).toHaveCount(1);
  // The code is there at once, and its colours a moment later.
  await expect(answer.locator("pre")).toContainText("print('saddle')");
  await expect(
    answer.locator('pre span[style*="color"], pre span[style*="--shiki"]'),
  ).not.toHaveCount(0);

  // The question is shown as it was typed.
  await expect(chat.questions).toContainText("## Bike parts");
  await expect(chat.questions.getByRole("heading")).toHaveCount(0);
});

/** What is seen of a formula, without the MathML beside it, which a screen reader is told. */
const DRAWN_FORMULA = ".katex-html";

/** In the page, for what is seen of a formula: how far its box's bottom edge is below the
 * lowest ink of its letters, in pixels, and less than nothing where a letter reaches out of
 * it. By the ink, since the box around a letter goes as far down as any letter of its font:
 * the pen of a canvas says where a text's begins and ends. */
async function belowItsLetters(formula: Element): Promise<number> {
  await document.fonts.ready;
  const pen = document.createElement("canvas").getContext("2d");
  if (pen === null) {
    throw new Error("This browser has no pen to measure letters with.");
  }
  const lowest = [...formula.querySelectorAll("*")].flatMap((element) => {
    const text = element.firstChild;
    if (!(text instanceof Text) || text.data.trim() === "") {
      return [];
    }
    pen.font = getComputedStyle(element).font;
    const { fontBoundingBoxAscent, actualBoundingBoxDescent } = pen.measureText(
      text.data,
    );
    const letters = document.createRange();
    letters.selectNode(text);
    const { top } = letters.getBoundingClientRect();
    return [top + fontBoundingBoxAscent + actualBoundingBoxDescent];
  });
  return formula.getBoundingClientRect().bottom - Math.max(...lowest);
}

test("a formula in a link's words has a line under all of it, as the words have, and makes its paragraph no higher", async ({
  chat,
}) => {
  await chat.open();
  await chat.ask(
    [
      "this:",
      "",
      "Linked: [the law $E = mc^2$](https://velora.example/law) and [$\\dfrac{a}{b}$](https://velora.example/part).",
      "",
      "Linked: the law $E = mc^2$ and $\\dfrac{a}{b}$.",
    ].join("\n"),
  );
  await chat.answered();
  // The same words twice, the second time with no link.
  const linked = chat.answers.locator("p", { hasText: "Linked:" }).first();
  const plain = chat.answers.locator("p", { hasText: "Linked:" }).last();
  /** The line under each formula, and whether it is in the colour of the words around it. */
  const under = (paragraph: Locator) =>
    paragraph.locator(DRAWN_FORMULA).evaluateAll((formulas) =>
      formulas.map((formula) => {
        const { borderBottomWidth, borderBottomStyle, borderBottomColor } =
          getComputedStyle(formula);
        const around = formula.closest("button, p") ?? formula;
        return {
          line: `${borderBottomWidth} ${borderBottomStyle}`,
          inItsWordsColour:
            borderBottomColor === getComputedStyle(around).color,
        };
      }),
    );
  const height = (paragraph: Locator) =>
    paragraph.evaluate((element) => element.getBoundingClientRect().height);
  await expect(linked.getByRole("button").first()).toHaveCSS(
    "text-decoration-line",
    "underline",
  );

  const seen = { line: "1px solid", inItsWordsColour: true };
  expect(await under(linked)).toEqual([seen, seen]);
  expect((await under(plain)).map(({ line }) => line)).toEqual([
    expect.stringMatching(/^0px /),
    expect.stringMatching(/^0px /),
  ]);
  // Under the fraction's lower letter, and not across it.
  expect(
    await linked.locator(DRAWN_FORMULA).last().evaluate(belowItsLetters),
  ).toBeGreaterThanOrEqual(0);
  expect(Math.abs((await height(linked)) - (await height(plain)))).toBeLessThan(
    0.1,
  );
});

test("an answer can't fetch, run a script or cover the page, and a link asks first", async ({
  chat,
  page,
  context,
  outside,
}) => {
  const link = "https://bank.example/login?from=actio";
  await chat.open();
  await chat.ask(
    [
      "this:",
      "",
      '<img src="https://evil.example/a.png" onerror="window.pwned = 1"> and <script>window.pwned = 2</script>',
      "",
      '<div style="position: fixed; inset: 0; background: red">over everything</div>',
      "",
      "![a chart](https://evil.example/pixel.png?said=everything)",
      "",
      `Read [the bank's page](${link}).`,
    ].join("\n"),
  );
  const answer = chat.answers;
  await expect(answer).toContainText("the bank's page");
  await chat.answered();

  // HTML is shown, not obeyed.
  await expect(answer).toContainText('<img src="https://evil.example/a.png"');
  await expect(answer).toContainText("<script>window.pwned = 2</script>");
  await expect(answer.locator("img, script, [style*='fixed']")).toHaveCount(0);
  expect(await page.evaluate(() => "pwned" in window)).toBe(false);
  // The picture is named, not fetched: nothing has been asked of another site.
  await expect(answer).toContainText("[Image blocked: a chart]");
  expect(outside.asked).toEqual([]);

  // A link shows where it leads before it goes there.
  await answer.getByRole("button", { name: "the bank's page" }).click();
  const dialog = page.getByRole("dialog", { name: "Open this link?" });
  await expect(dialog).toContainText(link);
  expect(outside.asked).toEqual([]);

  const opening = context.waitForEvent("page");
  await dialog.getByRole("button", { name: "Open link", exact: true }).click();
  const opened = await opening;

  // Only now is the other site asked, in a tab that can't reach back into this one.
  outside.expected = [link];
  await expect.poll(() => outside.asked).toEqual([link]);
  expect(await opened.evaluate(() => window.opener === null)).toBe(true);
});

test("a diagram is drawn, in light colours and in dark", async ({ chat }) => {
  await chat.open();
  await chat.ask(
    [
      "this:",
      "",
      "```mermaid",
      "flowchart TD",
      "  A[Someone asks] --> B[The model answers]",
      "```",
    ].join("\n"),
  );

  // The drawing itself, without the buttons beside it.
  const diagram = chat.answers.locator(
    '[data-streamdown="mermaid"] [role=img]',
  );
  await expect(diagram.locator("svg")).toHaveCount(1);
  await expect(diagram).toContainText("Someone asks");
  await expect(diagram).toContainText("The model answers");

  // Drawn anew once the page is dark, its words in another colour.
  const words = () =>
    diagram
      .getByText("Someone asks")
      .first()
      .evaluate((label) => getComputedStyle(label).color);
  const light = await words();
  await chat.chooseTheme("Dark");
  await expect.poll(words).not.toBe(light);
  await expect(diagram).toContainText("Someone asks");
  await expect(diagram).toContainText("The model answers");
});

test("a formula in a diagram's label is drawn as it is written", async ({
  chat,
}) => {
  await chat.open();
  await chat.ask(
    [
      "this:",
      "",
      "```mermaid",
      "flowchart LR",
      '  A["$$\\binom{n}{k}$$"]',
      "```",
    ].join("\n"),
  );

  await chat.answered();
  // "n choose k" is a fraction whose line has no thickness: with one it is n/k.
  await expect(
    chat.answers.locator('[data-streamdown="mermaid"] svg mfrac'),
  ).toHaveAttribute("linethickness", "0px");
});

/** How many of the diagrams below the page's policy alone keeps from asking. */
const BY_THE_POLICY_ALONE = 3;

/** Diagrams whose source names an address of `site`, each at a path that says how. */
function diagramsThatAsk(site: string): string[] {
  const told = (settings: object) => `%%{init: ${JSON.stringify(settings)}}%%`;
  return [
    // The page's policy alone stops these (BY_THE_POLICY_ALONE).
    `flowchart LR\n  A@{ img: "${site}/picture", label: "x", w: 60, h: 60 }`,
    `flowchart LR\n  A@{ "im\\u0067": "${site}/escaped", label: "x", w: 60, h: 60 }`,
    `stateDiagram-v2\n  A --> B\n  classDef x background:url(${site}/class)\n  class A x`,
    // And what Mermaid is told (components/chat/markdown.tsx) stops these too.
    `flowchart LR\n  A["<img src='${site}/label'>"]`,
    `flowchart LR\n  A["\`<img src='${site}/markdown'>\`"]`,
    `${told({ securityLevel: "loose" })}\nflowchart LR\n  A["<img src='${site}/loose'>"]`,
    `${told({ fontFamily: `x; background: url(${site}/font)` })}\nflowchart LR\n  A`,
    `${told({ themeCSS: `.node { background: url(${site}/css) }` })}\nflowchart LR\n  A`,
  ];
}

test("a diagram can't fetch, however it is written", async ({
  chat,
  context,
  baseURL,
}) => {
  test.slow();
  // Another site: a server of the test's own, which notes what reaches it. Playwright's
  // own event of a request is no measure: it comes for one the policy stopped too.
  const reached: string[] = [];
  const server = createServer((request, response) => {
    reached.push(request.url ?? "");
    response.setHeader("Content-Type", "image/svg+xml");
    response.end(
      '<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>',
    );
  });
  const { hostname } = new URL(baseURL ?? "");
  await new Promise<void>((resolve) => {
    server.listen(0, hostname, resolve);
  });
  const { port } = server.address() as AddressInfo;
  const site = `http://${hostname}:${String(port)}`;
  try {
    // Every test's requests to another site are refused on their way out (chat.ts). The
    // ones to this one are let go, so that only the page itself can stop them.
    await context.route(`${site}/**`, (route) => route.continue());
    const diagrams = diagramsThatAsk(site);
    await chat.open();
    await chat.ask(
      [
        "this:",
        ...diagrams.flatMap((diagram) => ["", "```mermaid", diagram, "```"]),
      ].join("\n"),
    );

    await chat.answered();
    const blocks = chat.answers.locator('[data-streamdown="mermaid-block"]');
    await expect(blocks).toHaveCount(diagrams.length);
    // Each is drawn once it is in view, or shown as it was written, as one with a
    // picture for a node is. Where what Mermaid is told is enough, it is drawn, and the
    // address is nowhere in the drawing: the policy hadn't anything to stop.
    for (const [number, block] of (await blocks.all()).entries()) {
      await block.scrollIntoViewIfNeeded();
      const drawing = block.locator("[role=img] svg");
      if (number < BY_THE_POLICY_ALONE) {
        await expect(
          drawing.or(
            block.getByText("This diagram can't be drawn as it was written."),
          ),
        ).toBeVisible();
      } else {
        await expect(drawing).toBeVisible();
        expect(await drawing.evaluate((svg) => svg.outerHTML)).not.toContain(
          site,
        );
      }
    }
    await chat.answered();

    // A tab opened there does reach it, after whatever the diagrams asked for.
    const visit = await context.newPage();
    await visit.goto(`${site}/visit`);
    expect(reached).toEqual(["/visit"]);
  } finally {
    server.close();
  }
});

/** A diagram written with a link. */
interface Linked {
  /** The diagram without the link. */
  diagram: string;
  /** What is written after it to make the link. */
  link: string;
  /** The words of what is made a link. */
  words: string;
  /** Whether the diagram without the link has those words too: they have to stand at
   * the same place in both. */
  twin: boolean;
}

/** Diagrams of every kind that Mermaid takes a link in, each to `address`. */
function diagramsThatLink(address: string): Linked[] {
  const told = (settings: object) =>
    `\n%%{init: ${JSON.stringify(settings)}}%%`;
  const flowchart = "flowchart LR\n  A[Before] --> B[Press me]";
  return [
    // Mermaid draws a link in each of these.
    {
      diagram: flowchart,
      link: `\n  click B href "${address}"`,
      words: "Press me",
      twin: true,
    },
    {
      diagram: flowchart,
      link: `\n  click B "${address}" _blank`,
      words: "Press me",
      twin: true,
    },
    {
      diagram:
        "swimlane-beta LR\n  subgraph Lane\n    A[Before] --> B[Press me]\n  end",
      link: `\n  click B "${address}"`,
      words: "Press me",
      twin: true,
    },
    {
      diagram: "classDiagram\n  Before --> Pressed",
      link: `\n  click Pressed href "${address}" "A tip"`,
      words: "Pressed",
      twin: true,
    },
    {
      diagram: "stateDiagram-v2\n  Before --> Pressed",
      link: `\n  click Pressed href "${address}"`,
      words: "Pressed",
      twin: true,
    },
    {
      diagram: "kanban\n  todo[To do]\n    one[Press it]@{ ticket: K-1 }",
      link: told({ kanban: { ticketBaseUrl: `${address}#TICKET#` } }),
      words: "K-1",
      twin: true,
    },
    // In a menu under the actor, which is in sight only when Mermaid is told so.
    {
      diagram: "sequenceDiagram\n  Before->>Alice: Hello",
      link: `\n  link Alice: Press me @ ${address}${told({ sequence: { forceMenus: true } })}`,
      words: "Press me",
      twin: false,
    },
    // No link in this drawing, but a function for the page to bind to the task's click.
    {
      diagram:
        "gantt\n  dateFormat YYYY-MM-DD\n  section Work\n  Press me :a, 2026-01-01, 30d",
      link: `\n  click a href "${address}"`,
      words: "Press me",
      twin: false,
    },
    // An `a` without its address, which what Mermaid is told takes from a label's HTML.
    {
      diagram: "flowchart LR\n  A --> B",
      link: `\n  C["<a href='${address}'>Press me</a>"]`,
      words: "Press me",
      twin: false,
    },
  ];
}

test("a diagram holds no link, whatever kind it is", async ({
  chat,
  context,
  outside,
}) => {
  test.slow();
  const address = "https://evil.example/?said=everything";
  const linked = diagramsThatLink(address);
  // Each with its link, and after it its twin, the same diagram without.
  const drawn = linked.flatMap(({ diagram, link, twin }) =>
    twin ? [diagram + link, diagram] : [diagram + link],
  );
  await chat.open();
  await chat.ask(
    [
      "this:",
      ...drawn.flatMap((diagram) => ["", "```mermaid", diagram, "```"]),
    ].join("\n"),
  );
  await chat.answered();
  const blocks = chat.answers.locator('[data-streamdown="mermaid-block"]');
  await expect(blocks).toHaveCount(drawn.length);

  /** The drawing of a block, and `words` in it. It is drawn once it is in view. */
  const drawing = async (at: number, words: string) => {
    const block = blocks.nth(at);
    await block.scrollIntoViewIfNeeded();
    const svg = block.locator("[role=img] svg");
    await expect(svg).toBeVisible();
    const text = svg.getByText(words, { exact: true });
    await expect(text).toBeVisible();
    return { svg, text };
  };
  /** Where words stand within their drawing, in pixels. */
  const place = (text: Locator) =>
    text.evaluate((element) => {
      const whole = element.closest("svg")?.getBoundingClientRect();
      const { x, y } = element.getBoundingClientRect();
      return { x: x - (whole?.x ?? NaN), y: y - (whole?.y ?? NaN) };
    });

  let at = 0;
  for (const { words, twin, link } of linked) {
    await test.step(link.trim(), async () => {
      const { svg, text } = await drawing(at, words);
      await expect(svg.locator("a")).toHaveCount(0);
      expect(await svg.evaluate((element) => element.outerHTML)).not.toContain(
        "evil.example",
      );
      // Nothing in it can take the keyboard, so Enter has nothing to follow.
      expect(
        await svg.evaluate((element) =>
          [...element.querySelectorAll<HTMLElement | SVGElement>("*")]
            .filter((inside) => {
              inside.focus();
              return document.activeElement === inside;
            })
            .map((inside) => inside.outerHTML),
        ),
      ).toEqual([]);
      await text.click();
      await text.click({ button: "middle" });
      if (twin) {
        const here = await place(text);
        const there = await place((await drawing(at + 1, words)).text);
        expect(Math.hypot(here.x - there.x, here.y - there.y)).toBeLessThan(1);
      }
    });
    at += twin ? 2 : 1;
  }

  // A link of the page's own, pressed the same way after them, does open a tab. One of
  // theirs would have come before it, and `outside` would have noted what it asked.
  const opening = context.waitForEvent("page");
  await chat.logInLink.click({ button: "middle" });
  const opened = await opening;
  await opened.waitForURL("**/login");
  expect(context.pages()).toHaveLength(2);
  expect(outside.asked).toEqual([]);
});

test("a diagram with a mistake in it is shown as it was written", async ({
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

  await expect(
    chat.answers.getByText("This diagram can't be drawn as it was written."),
  ).toBeVisible();
  await expect(chat.answers.locator("pre")).toContainText(
    "A[Ask (once)] --> B",
  );
});
