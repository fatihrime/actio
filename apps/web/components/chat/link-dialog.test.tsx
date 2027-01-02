// The dialog that shows where a link in an answer leads, before anything is opened (ADR 0016,
// revision "the dialog that shows a link's address is the page's own, and a formula in a link
// is named"). Here, what is on the page and when, its words, what each of its buttons does,
// and where the keyboard is after it. The simulated page has no dialog of its own, but for
// two stand-ins (tests/setup.ts), and gives the keyboard back to nothing when one is closed,
// as Safari's engine does after a press of the pointer: so what is held here is the page's own
// doing. What only a browser does is e2e/link-dialog.spec.ts's: the keyboard kept inside, what
// is behind out of reach, Escape, a press beside it, and its size.
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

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

const ADDRESS = "https://velora.example/help?from=actio#chain";
const TEXT = `Read [the help pages](${ADDRESS}) first.`;

/** What the page opened, in tabs of their own: each address, once. */
let opened: string[] = [];

beforeEach(() => {
  opened = [];
  vi.spyOn(window, "open").mockImplementation((address) => {
    opened.push(String(address));
    return null;
  });
});

function link(name = "the help pages"): HTMLElement {
  return screen.getByRole("button", { name });
}

function dialog(): HTMLElement {
  return screen.getByRole("dialog");
}

function buttonOf(name: string): HTMLElement {
  return within(dialog()).getByRole("button", { name });
}

describe("the dialog that shows a link's address", () => {
  it("is called by its question, described by the address, whole and no link itself, and has three buttons by their words", async () => {
    const user = userEvent.setup();
    const long = `https://velora.example/help?said=${"a".repeat(700)}`;
    render(<Markdown text={`Read [this](${long}).`} writing={false} />);

    await user.click(link("this"));

    expect(dialog()).toHaveAccessibleName("Open this link?");
    expect(dialog()).toHaveAccessibleDescription(long);
    expect(within(dialog()).getByText("This is where it leads:")).toBeVisible();
    expect(within(dialog()).getByText(long)).toBeVisible();
    expect(within(dialog()).queryByRole("link")).toBeNull();
    expect(
      within(dialog())
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Open link", "Copy link", "Cancel"]);
  });

  it("shows an email address as it does one of the web", async () => {
    const user = userEvent.setup();
    render(
      <Markdown
        text="Or [write to us](mailto:help@velora.example)."
        writing={false}
      />,
    );

    await user.click(link("write to us"));

    expect(dialog()).toHaveAccessibleDescription("mailto:help@velora.example");
    await user.click(buttonOf("Open link"));
    expect(opened).toEqual(["mailto:help@velora.example"]);
  });

  it("has the keyboard on itself as it opens, so that Enter pressed again opens nothing", async () => {
    const user = userEvent.setup();
    render(<Markdown text={TEXT} writing={false} />);
    act(() => {
      link().focus();
    });

    await user.keyboard("{Enter}{Enter}");

    expect(dialog()).toHaveFocus();
    expect(opened).toEqual([]);
  });

  it("opens again at a press on its link that comes in the very task in which it was closed", async () => {
    const user = userEvent.setup();
    render(<Markdown text={TEXT} writing={false} />);
    await user.click(link());
    const first = dialog() as HTMLDialogElement;

    // As a browser closes it at Escape, with Enter held down on the link behind it: the
    // press comes before the page has drawn anything.
    act(() => {
      first.close();
      fireEvent.click(link());
    });

    expect(dialog()).not.toBe(first);
    expect(dialog()).toHaveAccessibleDescription(ADDRESS);
    expect(dialog()).toHaveFocus();
    expect(opened).toEqual([]);
  });

  it("stays as it is while more of its answer arrives", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Markdown text={TEXT} writing />);
    await user.click(link());
    const shown = dialog();
    act(() => {
      buttonOf("Copy link").focus();
    });

    rerender(<Markdown text={`${TEXT} Then oil the chain.`} writing />);
    rerender(<Markdown text={`${TEXT} Then oil the chain.`} writing={false} />);

    expect(screen.getByText(/Then oil the chain\./)).toBeVisible();
    expect(dialog()).toBe(shown);
    expect(buttonOf("Copy link")).toHaveFocus();
  });
});

// However it was opened: a press of the pointer puts the keyboard on no button in Safari's
// engine, as `fireEvent.click` does here, and on the button in the others.
describe.each([
  [
    "by a press that puts the keyboard on the link",
    async () => {
      await userEvent.click(link());
    },
  ],
  [
    "by one that leaves the keyboard on nothing",
    () => {
      fireEvent.click(link());
      return Promise.resolve();
    },
  ],
])("the dialog opened %s", (_, press) => {
  it.each([
    ["Open link", [ADDRESS]],
    ["Cancel", []],
  ])(
    "is gone after “%s”, and leaves the keyboard on its link",
    async (name, addresses) => {
      // With another link after it: the keyboard is on the one that was pressed.
      render(
        <Markdown
          text={`${TEXT}\n\nAnd [the other pages](https://velora.example/other).`}
          writing={false}
        />,
      );
      await press();
      expect(opened).toEqual([]);

      await userEvent.click(buttonOf(name));

      expect(opened).toEqual(addresses);
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(link()).toHaveFocus();
      // It can be opened again.
      await press();
      expect(dialog()).toHaveAccessibleDescription(ADDRESS);
    },
  );
});

describe("“Open link”", () => {
  it("does nothing at the second press of two in a row, which a double click on a link may land on it, and opens the address at a press of its own", async () => {
    const user = userEvent.setup();
    render(<Markdown text={TEXT} writing={false} />);
    await user.click(link());

    // As a browser counts the second press of a double click, wherever its first was.
    fireEvent.click(buttonOf("Open link"), { detail: 2 });

    expect(opened).toEqual([]);
    expect(dialog()).toBeVisible();

    // A key's press counts as none, and a pointer's own as one.
    fireEvent.click(buttonOf("Open link"), { detail: 0 });
    expect(opened).toEqual([ADDRESS]);
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(link());
    fireEvent.click(buttonOf("Open link"), { detail: 1 });
    expect(opened).toEqual([ADDRESS, ADDRESS]);
  });
});

describe("a link that was folded away while its dialog was open", () => {
  it("leaves the keyboard on the line that opens what it is in, the outermost that is folded", async () => {
    const user = userEvent.setup();
    render(
      <details open>
        <summary>Thought before answering</summary>
        <details open>
          <summary>A line inside it</summary>
          <Markdown text={TEXT} writing={false} />
        </details>
      </details>,
    );
    await user.click(link());
    const [outer, inner] = screen.getAllByRole("group");
    if (
      !(outer instanceof HTMLDetailsElement) ||
      !(inner instanceof HTMLDetailsElement)
    ) {
      throw new Error("The two folded lines aren't on the page.");
    }
    // As a thought is folded once its answer begins. A browser puts the keyboard on nothing
    // that a folded line holds; the simulated page would, so its link is turned off here,
    // which it honours. The real thing is e2e/link-dialog.spec.ts's.
    const pressed = outer.querySelector("button");
    if (pressed === null) {
      throw new Error("The link isn't on the page.");
    }
    outer.open = false;
    inner.open = false;
    pressed.disabled = true;

    fireEvent.click(buttonOf("Cancel"));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("Thought before answering")).toHaveFocus();
  });
});

describe("“Copy link”", () => {
  it("puts the address on the clipboard, says so once the line was painted empty, and leaves the keyboard on the button and the dialog open", async () => {
    // Setting up the user also gives the simulated page a clipboard.
    const user = userEvent.setup();
    render(<Markdown text={TEXT} writing={false} />);
    await user.click(link());
    const line = within(dialog()).getByRole("status");
    expect(line).toBeEmptyDOMElement();

    // As WebKit clicks a button: the keyboard stays where it was.
    fireEvent.click(buttonOf("Copy link"));

    await waitFor(() => {
      expect(line).toHaveTextContent(/^Copied\.$/);
    });
    expect(await navigator.clipboard.readText()).toBe(ADDRESS);
    expect(buttonOf("Copy link")).toHaveFocus();
    expect(opened).toEqual([]);

    // Said anew at a second press: the line is empty in between.
    fireEvent.click(buttonOf("Copy link"));
    expect(line).toBeEmptyDOMElement();
    await waitFor(() => {
      expect(line).toHaveTextContent(/^Copied\.$/);
    });
  });

  it("selects the address for the keyboard to copy where the clipboard refuses, and says so", async () => {
    const user = userEvent.setup();
    render(<Markdown text={TEXT} writing={false} />);
    await user.click(link());
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(
      new DOMException("Write permission denied.", "NotAllowedError"),
    );

    await user.click(buttonOf("Copy link"));

    await waitFor(() => {
      expect(within(dialog()).getByRole("status")).toHaveTextContent(
        "It couldn’t be copied for you. It is selected: copy it with your keyboard.",
      );
    });
    expect(window.getSelection()?.toString()).toBe(ADDRESS);
  });
});

describe("a stored conversation's links", () => {
  function stored(text: string): void {
    fakeApi().on("GET /api/conversations/*", () =>
      json(
        200,
        conversation(RECORDED.conversation, [
          question(RECORDED.question, "Where do I read on?"),
          answer(RECORDED.answer, text, RECORDED.question),
        ]),
      ),
    );
  }

  it("open a dialog that is no part of the answer or of the log, whose words are as they were", async () => {
    stored(TEXT);
    const user = open(`/c/${RECORDED.conversation}`);
    const words = await screen.findByRole("article", { name: "Actio" });
    const log = screen.getByRole("log");
    await waitFor(() => {
      expect(words.textContent).toBe("Read the help pages first.");
    });
    const before = log.textContent;

    await user.click(link());

    expect(dialog()).toBeVisible();
    expect(words.textContent).toBe("Read the help pages first.");
    expect(log.textContent).toBe(before);
    expect(log).not.toContainElement(dialog());
    // What stands beside the link for it meanwhile, no reader meets, and it goes with it.
    const beside = link().nextElementSibling;
    expect(beside).toHaveAttribute("hidden");
    expect(beside).toBeEmptyDOMElement();

    await user.click(buttonOf("Cancel"));

    expect(link().nextElementSibling).toBeNull();
  });

  it("have no dialog on the page until one of them is pressed, and then one", async () => {
    stored(
      Array.from(
        { length: 100 },
        (_, at) =>
          `- [page ${String(at)}](https://velora.example/${String(at)})`,
      ).join("\n"),
    );
    const user = open(`/c/${RECORDED.conversation}`);
    const words = await screen.findByRole("article", { name: "Actio" });
    await waitFor(() => {
      expect(within(words).getAllByRole("button")).toHaveLength(100);
    });
    expect(document.querySelectorAll("dialog")).toHaveLength(0);

    await user.click(link("page 99"));

    expect(document.querySelectorAll("dialog")).toHaveLength(1);
    expect(dialog()).toHaveAccessibleDescription("https://velora.example/99");
  });
});
