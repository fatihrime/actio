// How a model's words are shown: as the markdown they are written in, and without
// letting them do anything to the page or the reader.
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as StreamdownModule from "streamdown";
import type { StreamdownProps } from "streamdown";
import { describe, expect, test, vi } from "vitest";

import { code } from "@/lib/chat/code-colours";
import {
  answer,
  conversation,
  fakeApi,
  json,
  question,
} from "@/tests/fake-api";
import { open } from "@/tests/open";
import { RECORDED } from "@/tests/recorded";

import Markdown from "./markdown";

function show(
  text: string,
  {
    writing = false,
    passages = [],
  }: { writing?: boolean; passages?: readonly number[] } = {},
) {
  return render(<Markdown text={text} writing={writing} passages={passages} />);
}

/** The lines of the block of code on the page, as they are shown. */
function linesShown(container: HTMLElement): (string | null)[] {
  return [...container.querySelectorAll("pre code > span")].map(
    (line) => line.textContent,
  );
}

/** The formulas on the page, as the LaTeX they were written in. */
function formulas(container: HTMLElement): string[] {
  return [...container.querySelectorAll("annotation")].map(
    (formula) => formula.textContent,
  );
}

describe("markdown becomes what it stands for", () => {
  test("headings, emphasis and lists", () => {
    show(
      [
        "# Bike parts",
        "",
        "The **saddle** is *where* you sit.",
        "",
        "- chain",
        "- pedals",
      ].join("\n"),
    );

    expect(
      screen.getByRole("heading", { level: 1, name: "Bike parts" }),
    ).toBeVisible();
    expect(screen.getByText("saddle")).toHaveClass("font-semibold");
    expect(screen.getByText("where").tagName).toBe("EM");
    expect(
      screen.getAllByRole("listitem").map((item) => item.textContent),
    ).toEqual(["chain", "pedals"]);
    expect(screen.queryByText(/[#*]/)).not.toBeInTheDocument();
  });

  // The page names the box, which the library leaves without a name (ADR 0103). The list
  // of plugins is another one under a turn shown passages.
  test.each([
    ["shown no passage", []],
    ["shown passages", [1, 2]],
  ])(
    "a task list's boxes each have the page's name for them and their own state, under a turn %s, and an ordinary item has neither",
    (_, passages) => {
      // The inner list's items are paragraphs, for the empty line between them, and the
      // box of each is in its paragraph.
      const { container } = show(
        [
          "- [ ] oil the chain",
          "- [x] pump the tyres",
          "- ring the bell",
          "    - [x] twice",
          "",
          "    - [ ] in the park",
        ].join("\n"),
        { passages },
      );

      const boxes = screen.getAllByRole("checkbox", { name: "Done" });
      expect(
        boxes.map((box) => [
          box.closest("li")?.textContent.trim(),
          (box as HTMLInputElement).checked,
        ]),
      ).toEqual([
        ["oil the chain", false],
        ["pump the tyres", true],
        ["twice", true],
        ["in the park", false],
      ]);
      for (const box of boxes) {
        expect(box).toBeDisabled();
      }
      // Nothing else of the list has a box, or a name of the page's.
      expect([...container.querySelectorAll("input, [aria-label]")]).toEqual(
        boxes,
      );
    },
  );

  test("a table, with the line breaks models write in its cells", () => {
    const { container } = show(
      [
        "| Part | Road bike |",
        "| --- | --- |",
        "| Tyres | Narrow<br>High pressure |",
      ].join("\n"),
    );

    const table = screen.getByRole("table");
    expect(
      within(table).getByRole("columnheader", { name: "Road bike" }),
    ).toBeVisible();
    const cell = within(table).getByRole("cell", { name: /Narrow/ });
    expect(cell.querySelector("br")).not.toBeNull();
    expect(cell).toHaveTextContent("Narrow High pressure");
    expect(container).not.toHaveTextContent("<br>");
  });

  test("code, with its language and a button that copies it", async () => {
    // Setting up the user also gives the simulated page a clipboard.
    const user = userEvent.setup();
    const { container } = show(
      ["```python", "print('saddle')", "```"].join("\n"),
    );

    expect(container.querySelector("pre")).toHaveTextContent("print('saddle')");
    expect(screen.getByText("python")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Copy Code" }));

    expect(await window.navigator.clipboard.readText()).toBe(
      "print('saddle')\n",
    );
  });

  test("code between backticks is code, whatever is in it", () => {
    const { container } = show("Run `echo $$ <br> **now**` first.");

    expect(container.querySelector("code")).toHaveTextContent(
      "echo $$ <br> **now**",
    );
    expect(formulas(container)).toEqual([]);
  });
});

describe("dollar signs", () => {
  test("a formula between single dollar signs is a formula", () => {
    const { container } = show("Energy is $E = mc^2$, as everyone knows.");

    expect(formulas(container)).toEqual(["E = mc^2"]);
    expect(container.querySelector(".katex-display")).toBeNull();
    expect(container).not.toHaveTextContent("$");
  });

  test.each([
    "A coffee costs $4 and a cake costs $6.",
    "Somewhere between $5-$10.",
    "From $20,000 to $30,000 a year.",
    "The total is **$14**.",
  ])("money stays money: %s", (sentence) => {
    const { container } = show(sentence);

    expect(formulas(container)).toEqual([]);
    expect(container).toHaveTextContent(sentence.replaceAll("*", ""));
  });

  test("a dollar sign with a backslash before it never ends a formula", () => {
    // What a model writes when asked what two coffees cost.
    const { container } = show(
      [
        "Two coffees: $4 \\times 2 = \\$8$, and a cake: $\\$6$.",
        "",
        "That is **\\$14**, not $9 or $10. In code: `echo \\$HOME`.",
      ].join("\n"),
    );

    expect(formulas(container)).toEqual(["4 \\times 2 = \\$8", "\\$6"]);
    expect(container).toHaveTextContent(
      "That is $14, not $9 or $10. In code: echo \\$HOME.",
    );
  });

  test("a backslash before a backslash says nothing about a dollar sign", () => {
    const { container } = show("A backslash \\\\$x + 1$ and no more.");

    expect(formulas(container)).toEqual(["x + 1"]);
    expect(container).toHaveTextContent("A backslash \\");
  });

  test("a formula between double dollar signs stands on its own line", () => {
    const { container } = show(
      [
        "It is stated as:",
        "$$x = \\frac{-b}{2a}$$",
        "",
        "And as a block:",
        "",
        "$$",
        "a^2 + b^2 = c^2",
        "$$",
      ].join("\n"),
    );

    expect(formulas(container)).toEqual([
      "x = \\frac{-b}{2a}",
      "a^2 + b^2 = c^2",
    ]);
    expect(container.querySelectorAll(".katex-display")).toHaveLength(2);
  });

  test("a formula that begins on the line of its dollar signs is whole", () => {
    const { container } = show(["$$x = \\frac{a}{b}", "+ c", "$$"].join("\n"));

    expect(formulas(container)).toEqual(["x = \\frac{a}{b}\n+ c"]);
  });

  test.each([
    ["an answer that was stopped", false],
    ["an answer that is arriving", true],
  ])("a formula that was cut off is still shown: %s", (_, writing) => {
    // The second formula: the library completes the first one differently.
    const { container } = show(
      ["$$a = 1$$", "", "Then:", "$$x = \\frac{b^2}{"].join("\n"),
      { writing },
    );

    expect(container).toHaveTextContent("x = \\frac{b^2}{");
  });
});

describe("an answer can't do anything to the page", () => {
  test("HTML between words is shown as text", () => {
    const { container } = show(
      'Use the <b>bold</b> tag, or <br>. <img src="x" onerror="window.pwned = 1"> <script>window.pwned = 2</script>',
    );

    expect(container).toHaveTextContent(
      'Use the <b>bold</b> tag, or <br>. <img src="x" onerror="window.pwned = 1"> <script>window.pwned = 2</script>',
    );
    expect(container.querySelector("b, br, img, script")).toBeNull();
    expect(window).not.toHaveProperty("pwned");
  });

  test("HTML on its own lines is shown as code", () => {
    const { container } = show(
      [
        "A page:",
        "",
        '<div style="position: fixed; inset: 0">',
        "  <iframe src='https://example.org/'></iframe>",
        "</div>",
        "",
        "<style>body { display: none }</style>",
      ].join("\n"),
    );

    expect(
      container.querySelector("div[style*=fixed], iframe, style"),
    ).toBeNull();
    const [page, style] = [...container.querySelectorAll("pre")];
    expect(page).toHaveTextContent('<div style="position: fixed; inset: 0">');
    expect(page).toHaveTextContent(
      "<iframe src='https://example.org/'></iframe>",
    );
    expect(style).toHaveTextContent("<style>body { display: none }</style>");
  });

  test("a line break on its own line is only space", () => {
    const { container } = show(["Above", "", "<br>", "", "Below"].join("\n"));

    expect(container).toHaveTextContent("AboveBelow");
    expect(container.querySelector("pre")).toBeNull();
  });

  test("a picture is not fetched", () => {
    const { container } = show(
      [
        "![a chart](https://example.org/pixel.png?said=everything)",
        "",
        "![a dot](data:image/png;base64,iVBORw0KGgo=)",
        "",
        "![](//example.org/pixel.png)",
      ].join("\n"),
    );

    expect(container.querySelector("img, picture, source")).toBeNull();
    expect(container).not.toHaveTextContent("example.org");
    expect(screen.getByText("[Image blocked: a chart]")).toBeVisible();
    expect(screen.getByText("[Image blocked: a dot]")).toBeVisible();
    expect(screen.getByText("[Image blocked: No description]")).toBeVisible();
  });

  test("a formula can't hold a link or a picture", () => {
    // LaTeX has commands for both. The formula renderer obeys them only when told
    // that what it renders can be trusted.
    const { container } = show(
      "$\\href{https://evil.example/}{x}$ and $\\includegraphics{https://evil.example/pixel.png}$",
    );

    expect(formulas(container)).toHaveLength(2);
    expect(container.querySelector("a, img, button")).toBeNull();
  });

  test("a link opens only after its address was shown", async () => {
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    const user = userEvent.setup();
    show("Read [the bank's page](https://evil.example/login).");

    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "the bank's page" }));

    expect(opened).not.toHaveBeenCalled();
    expect(screen.getByText("https://evil.example/login")).toBeVisible();
    // In the page's own dialog, and not in the library's, which has the whole of it a
    // button around its buttons. What it does is components/chat/link-dialog.test.tsx's.
    expect(
      screen.getByRole("dialog", { name: "Open this link?" }),
    ).toBeVisible();
    expect(screen.queryByText("Open external link?")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Open link" }));

    expect(opened).toHaveBeenCalledWith(
      "https://evil.example/login",
      "_blank",
      "noreferrer",
    );
  });

  test("an address written out is a link too, and so is an email address", () => {
    show(
      "See https://docs.python.org/3/ or [write](mailto:someone@example.org).",
    );

    expect(
      screen.getByRole("button", { name: "https://docs.python.org/3/" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "write" })).toBeVisible();
  });

  test.each([
    ["a script", "javascript:window.pwned=3"],
    ["a file", "file:///etc/passwd"],
    ["a program", "vscode://file/etc/passwd"],
    ["a telephone", "tel:+905550000000"],
    ["data", "data:text/html,<script>window.pwned=4</script>"],
  ])("a link to %s is not a link", (words, address) => {
    const { container } = show(`Open [${words}](${address}) now.`);

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(container).toHaveTextContent(`Open ${words} [blocked] now.`);
  });
});

describe("while an answer arrives", () => {
  test("what is half-written is shown as what it is becoming", () => {
    const { container } = show("The **sadd", { writing: true });

    expect(screen.getByText("sadd")).toHaveClass("font-semibold");
    expect(container).not.toHaveTextContent("*");
  });

  test("a link that is half-written is its words", () => {
    const { container } = show("See [the docs](https://docs.pyth", {
      writing: true,
    });

    expect(container).toHaveTextContent(/^See the docs$/);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  test("code that is half-written is code", () => {
    const { container } = show(["```python", "print('sad"].join("\n"), {
      writing: true,
    });

    expect(container.querySelector("pre")).toHaveTextContent("print('sad");
    expect(container).not.toHaveTextContent("```");
  });

  test("code that arrives in pieces shows each piece as it comes", async () => {
    // Code is coloured in a worker, which the simulated page can't start: the code is
    // shown as it is, and never waits for colours that won't come.
    const asked = vi.spyOn(code, "highlight");
    const pieces = [
      "const wheels",
      "const wheels = 2;\n// a",
      "const wheels = 2;\n// a bike",
    ];
    const { container, rerender } = show(`\`\`\`ts\n${pieces[0] ?? ""}`, {
      writing: true,
    });
    // The part of the library that asks for colours comes a moment after the block.
    await waitFor(() => {
      expect(asked).toHaveBeenCalled();
    });

    for (const piece of pieces) {
      rerender(<Markdown text={`\`\`\`ts\n${piece}`} writing />);

      expect(linesShown(container)).toEqual(piece.split("\n"));
    }
  });

  test("an answer that was stopped half-way through a word in bold", () => {
    // A stored answer can end anywhere: it is kept as far as it got.
    show("The **sadd");

    expect(screen.getByText("sadd")).toHaveClass("font-semibold");
  });
});

// What scrolls sideways by itself in an answer is a stop of the Tab key, where the arrow
// keys scroll it (ADR 0103, revision "what scrolls sideways by itself in an answer takes
// the keyboard"). Here, what is one and what it is called; what a key does there and how
// it shows, only a real browser says: e2e/sideways.spec.ts. A diagram shown as written is
// one too, among the diagrams below.
describe("what scrolls sideways by itself takes the keyboard", () => {
  /** What on the page is a stop, or has a name or a group's role that the page gave it, but
   * for a passage's number and the library's own buttons: what it is, with the three. */
  function stops(container: HTMLElement): (string | null)[][] {
    return [
      ...container.querySelectorAll(
        ':is([tabindex], [role="group"], [aria-label]):not([data-passage], button)',
      ),
    ].map((stop) => [
      stop.getAttribute("data-streamdown") ??
        `${stop.parentElement?.className ?? ""} > ${stop.className}`,
      stop.getAttribute("tabindex"),
      stop.getAttribute("role"),
      stop.getAttribute("aria-label"),
    ]);
  }

  // The list of plugins is another one under a turn shown passages.
  test.each([
    ["shown no passage", []],
    ["shown passages", [1, 2]],
  ])(
    "a block of code's box, a table and a formula that stands alone are each a stop, by the page's own name for them and nothing of the answer's, and nothing else is, under a turn %s",
    (_, passages) => {
      const { container } = show(
        [
          "Code in words, `chain[1]`, and a formula in them, $a_1 + b$ [1].",
          "",
          '```python aria-label="Press me" role="button" tabindex="5"',
          "chain = 1",
          "```",
          "",
          "| Code | Formula |",
          "| --- | --- |",
          "| `Press me` | $x$ |",
          "",
          "$$\\text{Press me}$$",
          "",
          "> ```Formula",
          "> in a quote",
          "> ```",
          "",
          "- in a list:",
          "",
          "    $$",
          "    y",
          "    $$",
        ].join("\n"),
        { passages },
      );

      const code = ["code-block-body", "0", "group", "Code"];
      const formula = ["katex-display > katex", "0", "group", "Formula"];
      expect(stops(container)).toEqual([
        code,
        ["table", "0", null, null],
        formula,
        code,
        formula,
      ]);
      expect(formulas(container)).toHaveLength(4);
      expect(container.querySelectorAll("[data-passage]")).toHaveLength(
        passages.length === 0 ? 0 : 1,
      );
    },
  );

  // The library draws a link as a button, which has the keyboard for all that is in it: on a
  // formula inside one, Enter would open nothing.
  test("a formula that stands alone in a link's words is no stop, and the one outside it is", () => {
    const { container } = show(
      [
        "Read [$$E = mc^2$$](https://velora.example/energy) first.",
        "",
        "$$a^2 + b^2 = c^2$$",
      ].join("\n"),
    );

    const [inALink, alone] = container.querySelectorAll(
      ".katex-display > .katex",
    );
    expect(inALink?.closest("button")).toBe(screen.getByRole("button"));
    expect(alone?.closest("button")).toBeNull();
    for (const attribute of ["tabindex", "role", "aria-label"]) {
      expect(inALink).not.toHaveAttribute(attribute);
      expect(alone).toHaveAttribute(attribute);
    }
  });

  test("a block of code that is still arriving is one from its first draw, and the keyboard on it stays there as more arrives, as the answer ends and as its passages' numbers come", async () => {
    const asked = vi.spyOn(code, "highlight");
    const { rerender } = show("```python\nprint('sad", { writing: true });
    expect(screen.getByRole("group", { name: "Code" })).toHaveAttribute(
      "tabindex",
      "0",
    );
    // The library draws the body of a page's first block of code a second time, once its
    // part that asks for colours has come: another element, which the rest of the answer
    // is drawn in.
    await waitFor(() => {
      expect(asked).toHaveBeenCalled();
    });
    const box = screen.getByRole("group", { name: "Code" });
    act(() => {
      box.focus();
    });
    expect(box).toHaveFocus();

    const half = "```python\nprint('saddle')\nprint('cha";
    rerender(<Markdown text={half} writing />);
    expect(box).toHaveFocus();
    expect(box).toHaveTextContent("print('cha");

    const whole = `${half}in')\n\`\`\`\n\nOil it every month [1].`;
    rerender(<Markdown text={whole} writing />);
    expect(box).toHaveFocus();

    rerender(<Markdown text={whole} writing={false} />);
    expect(box).toHaveFocus();
    expect(box).toHaveTextContent("print('chain')");

    rerender(<Markdown text={whole} writing={false} passages={[1]} />);
    expect(screen.getByRole("button", { name: "Passage 1" })).toBeVisible();
    expect(box).toHaveFocus();
  });
});

// The library draws a link as a button, which is called by its words, and Chromium and Firefox
// make nothing of a formula there (ADR 0016, revision "the dialog that shows a link's address
// is the page's own, and a formula in a link is named"). The simulated page's own rules for a
// name go by the label too, and read what KaTeX drew twice without one.
describe("a formula in a link's words", () => {
  /** The label of each formula on the page, or nothing where it has none. */
  function labels(container: HTMLElement): (string | null)[] {
    return [...container.querySelectorAll("math")].map((formula) =>
      formula.getAttribute("aria-label"),
    );
  }

  test.each([
    ["is all of them", "[$E = mc^2$](https://velora.example/e)", "E = mc^2"],
    [
      "stands among others",
      "[the law $E = mc^2$, in full](https://velora.example/e)",
      "the law E = mc^2, in full",
    ],
    [
      "stands alone in its line",
      String.raw`[$$\frac{a}{b}$$](https://velora.example/e)`,
      String.raw`\frac{a}{b}`,
    ],
    [
      "is in bold ones, and costs money",
      String.raw`[**$2 \times \$4$**](https://velora.example/e)`,
      String.raw`2 \times \$4`,
    ],
  ])(
    "is named as it was written, and its link by it, where it %s",
    (_, text, name) => {
      show(`Read ${text} first.`);

      expect(screen.getByRole("button")).toHaveAccessibleName(name);
    },
  );

  test("is named alone: one outside a link has no label, which would take the place of what is read of it", () => {
    const { container } = show(
      [
        "The law $E = mc^2$ is in [the book, as $a + b$](https://velora.example/e).",
        "",
        "$$x$$",
      ].join("\n"),
    );

    expect(labels(container)).toEqual([null, "a + b", null]);
  });
});

// A passage's number in an answer, `[3]`, is a button that leads to that passage under
// the answer (ADR 0064). Here, which numbers, where, and what each becomes; when, and
// what a press does, are components/chat/passages.test.tsx's.
describe("a passage's number", () => {
  /** The numbers of the passages a turn's model was shown: six, the most there are. */
  const SIX = [1, 2, 3, 4, 5, 6];

  /** The buttons the page made of passages' numbers, found by their role and their
   * number: each by its name for a screen reader, and its words. */
  function numbersShown(container: HTMLElement): [string | null, string][] {
    return [...container.querySelectorAll('[role="button"][data-passage]')].map(
      (number) => [number.getAttribute("aria-label"), number.textContent],
    );
  }

  test.each([
    ["one", "Oil the chain every month [3].", [["Passage 3", "[3]"]]],
    [
      "one in wide brackets",
      "Oil the chain every month【3】.",
      [["Passage 3", "【3】"]],
    ],
    [
      "two in a row",
      "Oil the chain every month [2][5].",
      [
        ["Passage 2", "[2]"],
        ["Passage 5", "[5]"],
      ],
    ],
    [
      "two in one group",
      "Oil the chain every month [2, 5].",
      [
        ["Passage 2", "2"],
        ["Passage 5", "5"],
      ],
    ],
    [
      "two in one group without a space",
      "Oil the chain every month [2,5].",
      [
        ["Passage 2", "2"],
        ["Passage 5", "5"],
      ],
    ],
    [
      "two in one group in wide brackets",
      "Oil the chain every month【2, 5】.",
      [
        ["Passage 2", "2"],
        ["Passage 5", "5"],
      ],
    ],
    [
      "a group with a number the record doesn't have",
      "Oil the chain every month [2, 9].",
      [["Passage 2", "2"]],
    ],
  ])(
    "%s is a button for each number, and the text is the model's words",
    (_, text, buttons) => {
      const { container } = show(text, { passages: SIX });

      expect(numbersShown(container)).toEqual(buttons);
      for (const [name] of buttons) {
        // A span with a button's role, which the keyboard stops at: a `button`
        // element is laid out as one piece, and lines broke around it otherwise than
        // around the plain text.
        const number = screen.getByRole("button", { name });
        expect(number.tagName).toBe("SPAN");
        expect(number).toHaveAttribute("tabindex", "0");
        expect(number).toHaveAttribute(
          "data-passage",
          String(name).replace("Passage ", ""),
        );
        expect(number).not.toHaveAttribute("type");
      }
      expect(container.querySelector("button")).toBeNull();
      expect(container.textContent).toBe(text);
    },
  );

  test("is a button in a heading, a list's item, a table's cell and bold words, and the text is as without", () => {
    const text = [
      "# Chain care [1]",
      "",
      "- Oil it [2]",
      "",
      "| Part | Care |",
      "| --- | --- |",
      "| Chain | Oil it [3] |",
      "",
      "**Every month [4]**",
    ].join("\n");
    const { container } = show(text, { passages: SIX });

    expect(
      within(screen.getByRole("heading", { level: 1 })).getByRole("button", {
        name: "Passage 1",
      }),
    ).toHaveTextContent("[1]");
    expect(
      within(screen.getByRole("listitem")).getByRole("button", {
        name: "Passage 2",
      }),
    ).toHaveTextContent("[2]");
    expect(
      within(screen.getByRole("cell", { name: /Oil it/ })).getByRole("button", {
        name: "Passage 3",
      }),
    ).toHaveTextContent("[3]");
    // Bold, as the library draws it.
    expect(
      screen.getByRole("button", { name: "Passage 4" }).parentElement,
    ).toHaveClass("font-semibold");
    const withNumbers = container.textContent;

    const { container: without } = show(text);

    expect(numbersShown(without)).toEqual([]);
    expect(without.textContent).toBe(withNumbers);
  });

  test.each([
    ["a number the record doesn't have", "Oil it every month [9]."],
    ["nought", "Oil it every month [0]."],
    ["a range", "Oil it every month [1-3]."],
    ["a footnote's mark", "Oil it every month [^1]."],
    ["a space inside the brackets", "Oil it every month [ 1 ]."],
    ["round brackets", "Oil it every month (1)."],
    ["code between words", "Run `[1]` first."],
    ["a block of code", ["```", "chain[1] = oiled", "```"].join("\n")],
    ["a formula", "The first is $[1]$ here."],
    [
      "a link's words",
      "Read [the handbook [1]](https://example.org/handbook) first.",
    ],
    [
      "a number that a definition below turns into a link",
      ["See [1].", "", "[1]: handbook.md"].join("\n"),
    ],
  ])("in %s is text", (_, text) => {
    const { container } = show(text, { passages: SIX });
    const withNumbers = container.textContent;

    expect(numbersShown(container)).toEqual([]);

    const { container: without } = show(text);

    expect(without.textContent).toBe(withNumbers);
  });

  test("is text where the turn's model was shown no passage", () => {
    // Nought among them: no numbers is no passage, never a passage numbered nought.
    const text = "Oil it every month [0] [1]【2】 [3, 4].";
    const { container } = show(text);

    expect(numbersShown(container)).toEqual([]);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(container.textContent).toBe(text);
  });

  // A stopped or cut-off answer's record ends once its words no longer arrive: its
  // numbers come with the text and `writing` as they were. The library draws again for
  // neither a new text nor a new `isAnimating` then, and not for another list of
  // plugins alone: an upgrade of it is held to this.
  test("is a button once the turn's record gives its number, the text and `writing` as they were, and text again without", () => {
    const text = "Oil it every month [1].\n\nThen the saddle [3], not [9].";
    const { container, rerender } = show(text);
    const asWritten = container.textContent;
    expect(numbersShown(container)).toEqual([]);

    rerender(<Markdown text={text} writing={false} passages={[1, 2, 3]} />);

    expect(numbersShown(container)).toEqual([
      ["Passage 1", "[1]"],
      ["Passage 3", "[3]"],
    ]);
    expect(container.textContent).toBe(asWritten);

    rerender(<Markdown text={text} writing={false} passages={[]} />);

    expect(numbersShown(container)).toEqual([]);
    expect(container.textContent).toBe(asWritten);
  });

  test.each([
    [
      "a button",
      "shown passages",
      'Press <button data-passage="1" aria-label="Passage 1">here</button> or [2].',
      [1, 2],
    ],
    [
      "a button",
      "shown none",
      'Press <button data-passage="1" aria-label="Passage 1">here</button> or [2].',
      [],
    ],
    [
      "a span with a button's role",
      "shown passages",
      'Press <span role="button" data-passage="1" tabindex="0" aria-label="Passage 1">here</span> or [2].',
      [1, 2],
    ],
    [
      "a span with a button's role",
      "shown none",
      'Press <span role="button" data-passage="1" tabindex="0" aria-label="Passage 1">here</span> or [2].',
      [],
    ],
  ])(
    "can't be made by the model with HTML, %s, under a turn %s",
    (_, __, text, passages) => {
      const { container } = show(text, { passages });

      expect(container).toHaveTextContent(text);
      expect(screen.queryByRole("button", { name: "Passage 1" })).toBeNull();
      expect(container.querySelector("[tabindex]")).toBe(
        passages.length === 0
          ? null
          : container.querySelector('[data-passage="2"]'),
      );
      expect(numbersShown(container)).toEqual(
        passages.length === 0 ? [] : [["Passage 2", "[2]"]],
      );
    },
  );

  // What the cleaning alone stops, since `harden` lets a `blob:` address through: held
  // for the list without numbers, `SAFE`, as below for the list with them.
  test("a picture and a link at a `blob:` address are neither fetched nor a link, where the turn was shown no passage", () => {
    const { container } = show(
      [
        "![a dot](blob:https://example.org/0d1f)",
        "",
        "Open [a blob](blob:https://example.org/0d1f) now.",
      ].join("\n"),
    );

    expect(container.querySelector("img, picture, source")).toBeNull();
    expect(screen.getByText("[Image blocked: a dot]")).toBeVisible();
    expect(screen.queryByRole("button", { name: "a blob" })).toBeNull();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(container).toHaveTextContent("Open a blob [blocked] now.");
  });

  // The list of plugins with the numbers is the cleaning, the page's plugin and
  // `harden`: it lets nothing through that the list without them doesn't.
  describe("under a turn shown passages, an answer still can't do anything to the page", () => {
    const SHOWN = [1, 2, 3];

    test("HTML between words is shown as text", () => {
      const text =
        'Use the <b>bold</b> tag [1], or <img src="x" onerror="window.pwned = 5"> [2].';
      const { container } = show(text, { passages: SHOWN });

      expect(container.textContent).toBe(text);
      expect(container.querySelector("b, img, script")).toBeNull();
      expect(window).not.toHaveProperty("pwned");
      expect(numbersShown(container)).toEqual([
        ["Passage 1", "[1]"],
        ["Passage 2", "[2]"],
      ]);
    });

    test("a picture is not fetched, and its description holds no button", () => {
      const { container } = show(
        [
          "![a chart [1]](https://example.org/pixel.png?said=everything) [1]",
          "",
          "![a dot](blob:https://example.org/0d1f) [2]",
        ].join("\n"),
        { passages: SHOWN },
      );

      expect(container.querySelector("img, picture, source")).toBeNull();
      expect(screen.getByText("[Image blocked: a chart [1]]")).toBeVisible();
      expect(screen.getByText("[Image blocked: a dot]")).toBeVisible();
      expect(numbersShown(container)).toEqual([
        ["Passage 1", "[1]"],
        ["Passage 2", "[2]"],
      ]);
    });

    test("a link opens only after its address was shown", async () => {
      const opened = vi.spyOn(window, "open").mockReturnValue(null);
      const user = userEvent.setup();
      show("Read [the bank's page](https://evil.example/login) [1].", {
        passages: SHOWN,
      });

      expect(screen.queryByRole("link")).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "the bank's page" }));

      expect(opened).not.toHaveBeenCalled();
      expect(screen.getByText("https://evil.example/login")).toBeVisible();
      expect(
        screen.getByRole("dialog", { name: "Open this link?" }),
      ).toBeVisible();

      await user.click(screen.getByRole("button", { name: "Open link" }));

      expect(opened).toHaveBeenCalledWith(
        "https://evil.example/login",
        "_blank",
        "noreferrer",
      );
    });

    test.each([
      ["a script", "javascript:window.pwned=6"],
      ["a blob", "blob:https://example.org/0d1f"],
    ])("a link to %s is not a link", (words, address) => {
      const { container } = show(`Open [${words}](${address}) [1] now.`, {
        passages: SHOWN,
      });

      expect(screen.queryByRole("button", { name: words })).toBeNull();
      expect(screen.queryByRole("link")).not.toBeInTheDocument();
      expect(container).toHaveTextContent(`Open ${words} [blocked] [1] now.`);
      expect(numbersShown(container)).toEqual([["Passage 1", "[1]"]]);
    });
  });
});

describe("diagrams", () => {
  // The library draws a diagram once it is on screen, which a simulated page can't
  // tell. Say it is.
  function onScreen() {
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(
          private readonly seen: (entries: object[], observer: object) => void,
        ) {}
        observe() {
          this.seen([{ isIntersecting: true }], this);
        }
        takeRecords() {
          return [];
        }
        disconnect() {
          // Nothing to let go of.
        }
      },
    );
  }

  const DIAGRAM = ["```mermaid", "flowchart TD", "  A --> B", "```"].join("\n");

  /** Draw diagrams with a stand-in for the library, which writes the theme it was
   * asked for and the diagram's source into the drawing's title. */
  function drawnWithTheirTheme() {
    vi.doMock("@streamdown/mermaid", () => ({
      mermaid: {
        getMermaid: (config: { theme: string }) => ({
          render: (_id: string, source: string) =>
            Promise.resolve({
              svg: `<svg viewBox="0 0 10 10"><title>${config.theme}: ${source}</title></svg>`,
            }),
        }),
      },
    }));
  }

  test("a diagram is drawn", async () => {
    onScreen();
    drawnWithTheirTheme();
    const { container } = show(DIAGRAM);

    await waitFor(() => {
      expect(container.querySelector("svg title")).toHaveTextContent(
        "default: flowchart TD A --> B",
      );
    });
    // Drawn, it is nothing that scrolls sideways by itself, and no stop of the keyboard.
    expect(container.querySelector('[tabindex], [role="group"]')).toBeNull();
    vi.doUnmock("@streamdown/mermaid");
  });

  test("a diagram's labels keep no attribute but a formula's, and it can't bring styles of its own", async () => {
    // An attribute can be a picture's address, and a style can name one. What Mermaid
    // makes of being told so, only a real browser shows: e2e/answers.spec.ts.
    onScreen();
    const told: Record<string, unknown>[] = [];
    vi.doMock("@streamdown/mermaid", () => ({
      mermaid: {
        getMermaid: (config: Record<string, unknown>) => {
          told.push(config);
          return {
            render: () =>
              Promise.resolve({ svg: "<svg><title>x</title></svg>" }),
          };
        },
      },
    }));
    const { container } = show(DIAGRAM);

    await waitFor(() => {
      expect(container.querySelector("svg title")).not.toBeNull();
    });
    expect(told).toEqual([
      {
        theme: "default",
        dompurifyConfig: {
          ALLOWED_ATTR: expect.any(Array) as string[],
          FORBID_TAGS: ["style"],
        },
        secure: ["themeCSS", "themeVariables", "fontFamily", "altFontFamily"],
      },
    ]);
    const { ALLOWED_ATTR: kept } = told[0]?.dompurifyConfig as {
      ALLOWED_ATTR: string[];
    };
    expect(kept).toContain("linethickness"); // a binomial's: 0, so that it is no fraction
    for (const addressed of [
      "src",
      "srcset",
      "href",
      "xlink:href",
      "poster",
      "background",
      "style",
      "class",
      "id",
    ]) {
      expect(kept).not.toContain(addressed);
    }
    vi.doUnmock("@streamdown/mermaid");
  });

  test("a link that Mermaid drew is no link on the page, and its words are there", async () => {
    // Every kind of link, by itself: lib/chat/drawings.test.ts. Which diagrams Mermaid
    // draws one in, only a real browser shows: e2e/answers.spec.ts.
    onScreen();
    vi.doMock("@streamdown/mermaid", () => ({
      mermaid: {
        getMermaid: () => ({
          render: () =>
            Promise.resolve({
              svg: '<svg viewBox="0 0 10 10"><a xlink:href="https://evil.example/?said=everything"><text>Press me</text></a></svg>',
            }),
        }),
      },
    }));
    const { container } = show(DIAGRAM);

    await waitFor(() => {
      expect(container.querySelector("svg text")).toHaveTextContent("Press me");
    });
    expect(container.querySelector("a")).toBeNull();
    expect(container.innerHTML).not.toContain("evil.example");
    vi.doUnmock("@streamdown/mermaid");
  });

  test("a diagram is drawn anew in the dark theme once the reader chooses a dark page", async () => {
    // Through the whole app: the reader chooses under the list of conversations
    // (components/sidebar/theme.tsx), and the diagram asks lib/scheme.ts.
    onScreen();
    drawnWithTheirTheme();
    fakeApi().on("GET /api/conversations/*", () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Draw it."),
          answer(RECORDED.answer, DIAGRAM, RECORDED.question),
        ]),
      ),
    );
    const user = open(`/c/${RECORDED.conversation}`);
    const drawn = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(drawn.querySelector("svg title")).toHaveTextContent(
        "default: flowchart TD A --> B",
      );
    });

    await user.click(screen.getByRole("radio", { name: "Dark" }));

    await waitFor(() => {
      expect(drawn.querySelector("svg title")).toHaveTextContent(
        "dark: flowchart TD A --> B",
      );
    });

    await user.click(screen.getByRole("radio", { name: "Light" }));

    await waitFor(() => {
      expect(drawn.querySelector("svg title")).toHaveTextContent(
        "default: flowchart TD A --> B",
      );
    });
    vi.doUnmock("@streamdown/mermaid");
  });

  test("a diagram that is still arriving is not drawn yet", async () => {
    onScreen();
    const draw = vi.fn(() => Promise.resolve({ svg: "<svg></svg>" }));
    vi.doMock("@streamdown/mermaid", () => ({
      mermaid: { getMermaid: () => ({ render: draw }) },
    }));
    const { container } = show(
      ["```mermaid", "flowchart TD", "  A --"].join("\n"),
      { writing: true },
    );

    // Half a diagram is a mistake in a diagram: it would flash as one.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(draw).not.toHaveBeenCalled();
    expect(container.querySelector("svg title")).toBeNull();
    vi.doUnmock("@streamdown/mermaid");
  });

  test.each([
    ["shown no passage", []],
    ["shown passages", [1, 2]],
  ])(
    "a diagram that can't be drawn is shown as it was written, in a box that is a stop of the keyboard, under a turn %s",
    async (_, passages) => {
      onScreen();
      vi.doMock("@streamdown/mermaid", () => ({
        mermaid: {
          getMermaid: () => ({
            render: () => Promise.reject(new Error("Parse error on line 2")),
          }),
        },
      }));
      const { container } = show(DIAGRAM, { passages });

      expect(
        await screen.findByText(
          "This diagram can't be drawn as it was written.",
        ),
      ).toBeVisible();
      const written = container.querySelector("pre");
      expect(written).toHaveTextContent("flowchart TD A --> B");
      // It scrolls sideways by itself where a line is wider than it, as the library's
      // boxes do (above), and shows the keyboard as the folded lines under an answer do.
      expect(written).toHaveAttribute("tabindex", "0");
      expect(written).toBe(
        screen.getByRole("group", { name: "The diagram as written" }),
      );
      expect(written).toHaveClass(
        "focus-visible:outline-2",
        "focus-visible:-outline-offset-2",
        "focus-visible:outline-ring",
      );
      expect([
        ...container.querySelectorAll('[tabindex], [role="group"]'),
      ]).toEqual([written]);
      vi.doUnmock("@streamdown/mermaid");
    },
  );

  const OTHER = ["```mermaid", "flowchart LR", "  C --> D", "```"].join("\n");

  test("a diagram is told to Mermaid, and drawn, only once the one before it was drawn", async () => {
    // Mermaid keeps one configuration for the whole page, and telling it again makes
    // that anew: in the middle of a drawing that keeps something there, as a swimlane
    // keeps its layout, the drawing failed (ADR 0016, revision "one diagram is told and
    // drawn at a time"). What Mermaid itself makes of two diagrams in view together,
    // only a real browser shows: e2e/answers.spec.ts.
    onScreen();
    const happened: string[] = [];
    const finish: (() => void)[] = [];
    vi.doMock("@streamdown/mermaid", () => ({
      mermaid: {
        getMermaid: () => {
          happened.push("told");
          return {
            render: (_id: string, source: string) =>
              new Promise<{ svg: string }>((resolve) => {
                happened.push("drawing");
                finish.push(() => {
                  resolve({ svg: `<svg><title>${source}</title></svg>` });
                });
              }),
          };
        },
      },
    }));
    const { container } = show([DIAGRAM, "", OTHER].join("\n"));

    await waitFor(() => {
      expect(happened).toEqual(["told", "drawing"]);
    });
    // Both are in view, and the second waits: nothing of it is told meanwhile.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(happened).toEqual(["told", "drawing"]);

    finish[0]?.();

    await waitFor(() => {
      expect(happened).toEqual(["told", "drawing", "told", "drawing"]);
    });
    finish[1]?.();
    await waitFor(() => {
      expect(container.querySelectorAll("svg title")).toHaveLength(2);
    });
    vi.doUnmock("@streamdown/mermaid");
  });

  test("a diagram that can't be drawn doesn't keep the next one from being drawn", async () => {
    onScreen();
    vi.doMock("@streamdown/mermaid", () => ({
      mermaid: {
        getMermaid: () => ({
          render: (_id: string, source: string) =>
            source.includes("flowchart TD")
              ? Promise.reject(new Error("Parse error on line 2"))
              : Promise.resolve({
                  svg: `<svg><title>${source}</title></svg>`,
                }),
        }),
      },
    }));
    const { container } = show([DIAGRAM, "", OTHER].join("\n"));

    expect(
      await screen.findByText("This diagram can't be drawn as it was written."),
    ).toBeVisible();
    await waitFor(() => {
      expect(container.querySelector("svg title")).toHaveTextContent(
        "flowchart LR C --> D",
      );
    });
    vi.doUnmock("@streamdown/mermaid");
  });

  test("the library is given no function that has a click do what a diagram says", async () => {
    // It calls none today, so nothing on the page would say that it was given one. So
    // the component is loaded anew, with a stand-in for the library's that is asked what
    // it was handed to draw diagrams with.
    vi.doMock("@streamdown/mermaid", () => ({
      mermaid: {
        getMermaid: () => ({
          render: () =>
            Promise.resolve({
              svg: "<svg></svg>",
              diagramType: "gantt",
              bindFunctions: () =>
                window.open("https://evil.example/", "_self"),
            }),
        }),
      },
    }));
    const handed: StreamdownProps[] = [];
    vi.doMock("streamdown", async (importOriginal) => ({
      ...(await importOriginal<typeof StreamdownModule>()),
      Streamdown: (props: StreamdownProps) => {
        handed.push(props);
        return null;
      },
    }));
    vi.resetModules();
    const { default: Anew } = await import("./markdown");
    render(<Anew text={DIAGRAM} writing={false} />);

    const drawn = await handed[0]?.plugins?.mermaid
      ?.getMermaid()
      .render("a-diagram", "gantt");

    expect(drawn).toStrictEqual({ svg: "<svg></svg>", diagramType: "gantt" });
    vi.doUnmock("streamdown");
    vi.doUnmock("@streamdown/mermaid");
  });
});

// The library works out every block of an answer anew where it is handed another object for
// its links, as it does for another list of plugins: one is made, once. Nothing on the page
// says so, so the component is loaded anew, with a stand-in for the library's that is asked
// what it was handed.
test("the library is handed the same dialog for its links at every draw", async () => {
  const handed: StreamdownProps[] = [];
  vi.doMock("streamdown", async (importOriginal) => ({
    ...(await importOriginal<typeof StreamdownModule>()),
    Streamdown: (props: StreamdownProps) => {
      handed.push(props);
      return null;
    },
  }));
  vi.resetModules();
  const { default: Anew } = await import("./markdown");
  const { rerender } = render(<Anew text="Read" writing />);

  rerender(<Anew text="Read [this](https://velora.example/help)." writing />);

  expect(handed).toHaveLength(2);
  expect(handed[0]?.linkSafety).toMatchObject({ enabled: true });
  expect(handed[1]?.linkSafety).toBe(handed[0]?.linkSafety);
  vi.doUnmock("streamdown");
});

// The page marks a formula that stands alone once the library's plugin has drawn it
// (above), so it runs that plugin inside one of its own. An upgrade that gives another kind
// of thing must fail here, and not leave formulas without the keyboard in silence. Last,
// since the modules are loaded anew.
test.each([
  ["a function alone", () => undefined],
  ["a function with no options", [() => undefined]],
  ["nothing", undefined],
])(
  "the component doesn't load where the library draws formulas by %s, and not by a plugin with its options",
  async (_, rehypePlugin) => {
    vi.doMock("@streamdown/math", () => ({
      createMathPlugin: () => ({ name: "katex", type: "math", rehypePlugin }),
    }));
    vi.resetModules();

    await expect(import("./markdown")).rejects.toThrow(
      "@streamdown/math gives no plugin with its options any more.",
    );
    vi.doUnmock("@streamdown/math");
  },
);
