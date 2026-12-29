// What each conversation's box held when it left the page: kept for one session, for a
// bounded number of conversations, none for a box that held nothing, in one place at a
// time, and for the tab, written when the page is left or hidden, with what the box on the
// page holds then. What the page does with a draft is the component tests'
// (components/chat/draft.test.tsx).
//
// Each test loads the module anew, as a page that was just opened, and a test of the
// tab's copy loads it anew again, as the page loaded again in the same tab.
import { beforeEach, describe, expect, it, vi } from "vitest";

import type * as Drafts from "./drafts";
import type { Draft } from "./drafts";

/** What the page before this one listens for still, each as the way to end it. In a browser
 * a page that is gone hears nothing more. Here its module would hear that the page after it
 * is left, and write or remove the tab's copy before that page's own module does: a test of
 * what that one does with the copy would pass whatever it did. */
let heard: (() => void)[] = [];
let hearing: { mockRestore: () => void }[] = [];

/** The module, as a page that was just opened has it: the page before it is gone, and
 * listens for nothing. */
async function aPage(): Promise<typeof Drafts> {
  for (const end of heard) {
    end();
  }
  heard = [];
  for (const spy of hearing) {
    spy.mockRestore();
  }
  hearing = [window, document].map((target: EventTarget) => {
    const add = target.addEventListener.bind(target);
    return vi
      .spyOn(target, "addEventListener")
      .mockImplementation((type, listener, options) => {
        add(type, listener, options);
        heard.push(() => {
          target.removeEventListener(type, listener, options);
        });
      });
  });
  vi.resetModules();
  return import("./drafts");
}

/** The page is left: as it goes, it writes what it keeps for the tab. */
function leaveThePage(persisted = false): void {
  window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted }));
}

/** The page is hidden, as behind another tab, or seen again, and the browser tells of it. */
function thePageIs(seen: "visible" | "hidden"): void {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(seen);
  document.dispatchEvent(new Event("visibilitychange"));
}

/** What the tab holds, as written. */
function inTheTab(): unknown {
  const text = window.sessionStorage.getItem("actio.drafts");
  return text === null ? null : (JSON.parse(text) as unknown);
}

/** Put `drafts` into the tab, as a page of the account `account` writes them. */
function writeInTheTab(account: string, drafts: [string, Draft][]): void {
  window.sessionStorage.setItem(
    "actio.drafts",
    JSON.stringify({ account, drafts }),
  );
}

// A session's holder is its account's id and how many sessions the page had before
// it (lib/session.ts).
const ADA = "ada/0";
const BEN = "ben/0";

/** A draft that is words alone. */
function words(text: string): Draft {
  return { text, edit: null, off: null };
}

/** An edit under way, with one of its question's files taken off. */
const EDITED: Draft = {
  text: "Which tyre fits the Tern 3?",
  edit: { question: "q1", held: "And the rims " },
  off: { question: "q1", documents: ["d1"] },
};

/** A conversation that the server has, and a new chat, under an id of the page's own. */
const stored = (id: string) => ({ id, exists: true });
const fresh = (id: string) => ({ id, exists: false });

let drafts: typeof Drafts;

/** The conversation `of` is on the page, in the session `who`, with `draft` in its box, and
 * leaves it. */
function leave(
  who: string | null,
  of: Drafts.Drafted,
  draft: Draft,
  page = drafts,
): void {
  page.boxOnPage(who, () => [of, draft])();
}

beforeEach(async () => {
  drafts = await aPage();
});

describe("a draft", () => {
  it("is kept for each conversation as its box held it", () => {
    leave(ADA, stored("c1"), EDITED);
    leave(ADA, stored("c2"), words("  And the saddle?\n"));

    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
    expect(drafts.draftLeft(ADA, stored("c2"))).toEqual(
      words("  And the saddle?\n"),
    );
    expect(drafts.draftLeft(ADA, stored("c3"))).toBeNull();
  });

  it("is what the box held when the conversation left last", () => {
    leave(ADA, stored("c1"), EDITED);

    leave(ADA, stored("c1"), words("And the saddle?"));

    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(
      words("And the saddle?"),
    );
  });

  it.each<{ holds: string; draft: Draft }>([
    { holds: "nothing", draft: words("") },
    { holds: "blank space alone", draft: words(" \n\t ") },
    {
      holds: "nothing, of a question of whose files none was taken off",
      draft: { text: "", edit: null, off: { question: "q1", documents: [] } },
    },
  ])(
    "is none where the box holds $holds, and the one before is let go",
    ({ draft }) => {
      leave(ADA, stored("c1"), EDITED);

      leave(ADA, stored("c1"), draft);

      expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    },
  );

  it.each<{ what: string; draft: Draft }>([
    {
      what: "an edit whose words were taken out",
      draft: { text: "", edit: { question: "q1", held: "" }, off: null },
    },
    {
      what: "a file taken off",
      draft: {
        text: " ",
        edit: null,
        off: { question: "q1", documents: ["d1"] },
      },
    },
  ])("is kept without a word for $what", ({ draft }) => {
    leave(ADA, stored("c1"), draft);

    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(draft);
  });

  it("of the new chat is one, whatever id the page gave that chat, and none of a stored conversation's", () => {
    leave(ADA, fresh("n1"), words("Which tyre fits?"));

    expect(drafts.draftLeft(ADA, fresh("n2"))).toEqual(
      words("Which tyre fits?"),
    );
    expect(drafts.draftLeft(ADA, stored("n1"))).toBeNull();

    leave(ADA, fresh("n2"), words("And the saddle?"));

    expect(drafts.draftLeft(ADA, fresh("n3"))).toEqual(
      words("And the saddle?"),
    );
  });

  it("is in one place at a time: read, it is kept still, and put into the box, no longer, until its conversation leaves again", () => {
    leave(ADA, stored("c1"), EDITED);
    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);

    expect(drafts.takeDraft(ADA, stored("c1"))).toEqual(EDITED);

    expect(drafts.takeDraft(ADA, stored("c1"))).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    leave(ADA, stored("c1"), EDITED);
    expect(drafts.takeDraft(ADA, stored("c1"))).toEqual(EDITED);
  });

  it("is what the box holds now, while its conversation is on the page still: the next new chat is drawn before the one before it has left", () => {
    let held = "";
    const leaves = drafts.boxOnPage(ADA, () => [fresh("n1"), words(held)]);
    expect(drafts.draftLeft(ADA, fresh("n2"))).toBeNull();

    held = "Which tyre fits?";

    expect(drafts.draftLeft(ADA, fresh("n2"))).toEqual(
      words("Which tyre fits?"),
    );
    // Not another conversation's.
    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    // Nothing was kept by asking.
    expect(drafts.takeDraft(ADA, fresh("n2"))).toBeNull();
    leaves();
    expect(drafts.takeDraft(ADA, fresh("n2"))).toEqual(
      words("Which tyre fits?"),
    );
  });

  it("is kept for the conversations most recently left, and the oldest is forgotten first", () => {
    expect(drafts.DRAFTS_KEPT).toBe(100);
    for (let left = 0; left < drafts.DRAFTS_KEPT; left++) {
      leave(ADA, stored(`c${String(left)}`), words(String(left)));
    }
    // Left again, the first is the most recent now.
    leave(ADA, stored("c0"), EDITED);

    leave(ADA, stored("one more"), words("One more"));

    expect(drafts.draftLeft(ADA, stored("c0"))).toEqual(EDITED);
    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c2"))).toEqual(words("2"));
    expect(
      drafts.draftLeft(ADA, stored(`c${String(drafts.DRAFTS_KEPT - 1)}`)),
    ).toEqual(words(String(drafts.DRAFTS_KEPT - 1)));
    expect(drafts.draftLeft(ADA, stored("one more"))).toEqual(
      words("One more"),
    );
  });
});

describe("a conversation that was deleted", () => {
  it("has no draft any longer, and the others keep theirs", () => {
    leave(ADA, stored("c1"), EDITED);
    leave(ADA, stored("c2"), words("And the saddle?"));

    drafts.letDraftGo(ADA, "c1");

    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    leaveThePage();
    expect(inTheTab()).toEqual({
      account: "ada",
      drafts: [["c2", words("And the saddle?")]],
    });
  });

  it.each([
    { how: "", of: stored("c1") },
    // Its first question still waits for its answer: the list has it by then.
    { how: ", which the page doesn't know the server has", of: fresh("c1") },
  ])(
    "leaves none as it leaves the page after its delete$how, nor in the tab before that",
    ({ of }) => {
      const leaves = drafts.boxOnPage(ADA, () => [of, EDITED]);

      drafts.letDraftGo(ADA, "c1");

      leaveThePage();
      expect(inTheTab()).toBeNull();
      expect(drafts.draftLeft(ADA, fresh("n1"))).toBeNull();
      leaves();
      expect(drafts.draftLeft(ADA, of)).toBeNull();
      leaveThePage();
      expect(inTheTab()).toBeNull();
    },
  );
});

describe("the session", () => {
  it("that comes after another has none of its drafts, and nothing kept late for that one, or asked for it, is shown or changes anything", () => {
    leave(ADA, stored("c1"), EDITED);
    // Drawn before the page has said whose the drafts are now.
    expect(drafts.draftLeft("ada/1", stored("c1"))).toBeNull();
    expect(drafts.takeDraft("ada/1", stored("c1"))).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);

    // The same account, in the page's next session.
    drafts.holdDraftsFor("ada/1");

    expect(drafts.draftLeft("ada/1", stored("c1"))).toBeNull();
    leave("ada/1", stored("c2"), words("And the saddle?"));
    leave(ADA, stored("c1"), EDITED);
    leave(ADA, stored("c2"), EDITED);
    drafts.letDraftGo(ADA, "c2");
    expect(drafts.draftLeft("ada/1", stored("c1"))).toBeNull();
    expect(drafts.draftLeft("ada/1", stored("c2"))).toEqual(
      words("And the saddle?"),
    );
    // Not kept beside the later session's, for a time it comes back: a session that
    // ended doesn't.
    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
  });

  it("of nobody keeps nothing", () => {
    leave(null, stored("c1"), EDITED);

    expect(drafts.draftLeft(null, stored("c1"))).toBeNull();
    expect(drafts.takeDraft(null, stored("c1"))).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
  });

  it("said again as it is changes nothing", () => {
    leave(ADA, stored("c1"), EDITED);

    drafts.holdDraftsFor(ADA);

    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
  });

  it.each([
    { how: "to another account", to: BEN },
    { how: "to nobody, as the session ends", to: null },
  ])(
    "takes the tab's drafts with it as soon as the page says that it changed hands $how, before any draft is asked for",
    ({ to }) => {
      leave(ADA, stored("c1"), EDITED);
      leaveThePage();
      expect(inTheTab()).not.toBeNull();

      drafts.holdDraftsFor(to);

      expect(inTheTab()).toBeNull();
      expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    },
  );
});

describe("the tab's copy", () => {
  it.each([
    {
      when: "the page is left",
      writes: () => {
        leaveThePage();
      },
    },
    {
      when: "the page goes into the browser's cache",
      writes: () => {
        leaveThePage(true);
      },
    },
    {
      when: "the page is hidden",
      writes: () => {
        thePageIs("hidden");
      },
    },
  ])("is written when $when, and not before", ({ writes }) => {
    leave(ADA, stored("c1"), EDITED);
    leave(ADA, fresh("n1"), words("Which tyre fits?"));
    thePageIs("visible");
    expect(inTheTab()).toBeNull();

    writes();

    // Whose they are, and the drafts, the one left longest ago first.
    expect(inTheTab()).toEqual({
      account: "ada",
      drafts: [
        ["c1", EDITED],
        ["new", words("Which tyre fits?")],
      ],
    });
  });

  it("holds the box on the page as it is at that moment, last, in the place of the one kept for it, and the page itself keeps nothing for that", () => {
    leave(ADA, stored("c1"), words("Which tyre fits?"));
    leave(ADA, stored("c2"), words("And the saddle?"));
    let held = words("");
    const leaves = drafts.boxOnPage(ADA, () => [stored("c1"), held]);

    held = EDITED;
    thePageIs("hidden");

    expect(inTheTab()).toEqual({
      account: "ada",
      drafts: [
        ["c2", words("And the saddle?")],
        ["c1", EDITED],
      ],
    });

    // Emptied meanwhile, as at a send.
    held = words("");
    leaveThePage();

    expect(inTheTab()).toEqual({
      account: "ada",
      drafts: [["c2", words("And the saddle?")]],
    });
    leaves();
    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
  });

  it("holds the box on the page of the session it is written for alone", () => {
    leave(ADA, stored("c1"), EDITED);
    drafts.boxOnPage("ada/1", () => [stored("c2"), words("And the saddle?")]);

    leaveThePage();

    expect(inTheTab()).toEqual({ account: "ada", drafts: [["c1", EDITED]] });
  });

  it("holds no more drafts than are kept, the box on the page among them", async () => {
    for (let left = 0; left < drafts.DRAFTS_KEPT; left++) {
      leave(ADA, stored(`c${String(left)}`), words(String(left)));
    }
    drafts.boxOnPage(ADA, () => [fresh("n1"), words("Which tyre fits?")]);

    leaveThePage();

    const again = await aPage();
    expect(again.draftLeft(ADA, fresh("n2"))).toEqual(
      words("Which tyre fits?"),
    );
    expect(again.draftLeft(ADA, stored("c0"))).toBeNull();
    expect(again.draftLeft(ADA, stored("c1"))).toEqual(words("1"));
  });

  it("is removed where there is no draft to write", () => {
    leave(ADA, stored("c1"), EDITED);
    leaveThePage();
    expect(inTheTab()).not.toBeNull();
    drafts.takeDraft(ADA, stored("c1"));

    leaveThePage();

    expect(inTheTab()).toBeNull();
  });

  it.each([
    { how: "", before: ADA },
    // The page counted its sessions from 0 again when it was loaded again.
    { how: ", whichever of that page's sessions it was", before: "ada/3" },
  ])(
    "gives the drafts back when the page is loaded again in the same tab, for the same account$how",
    async ({ before }) => {
      leave(before, stored("c1"), EDITED);
      leave(before, stored("c2"), words("And the saddle?"));
      leave(before, stored("c2"), words("")); // left with an empty box
      leave(before, fresh("n1"), words("Which tyre fits?"));
      leaveThePage();

      const again = await aPage();

      expect(again.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
      expect(again.draftLeft(ADA, stored("c2"))).toBeNull();
      expect(again.draftLeft(ADA, fresh("n9"))).toEqual(
        words("Which tyre fits?"),
      );
    },
  );

  it("gives none to another account when the page is loaded again, and is let go", async () => {
    leave(ADA, stored("c1"), EDITED);
    leaveThePage();

    const again = await aPage();

    expect(again.draftLeft(BEN, stored("c1"))).toBeNull();
    expect(inTheTab()).toBeNull();
    // And not for the first account after that, either.
    const later = await aPage();
    expect(later.draftLeft(ADA, stored("c1"))).toBeNull();
  });

  it("stays while nobody has a session yet, for the account that comes", async () => {
    leave(ADA, stored("c1"), EDITED);
    leaveThePage();
    const again = await aPage();

    // The page doesn't know whose session it has yet.
    again.holdDraftsFor(null);
    expect(again.draftLeft(null, stored("c1"))).toBeNull();
    leave(null, stored("c2"), words("And the saddle?"), again);

    expect(inTheTab()).toEqual({ account: "ada", drafts: [["c1", EDITED]] });
    again.holdDraftsFor(ADA);
    expect(again.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
    expect(again.draftLeft(ADA, stored("c2"))).toBeNull();
  });

  it("is what the page has when it comes back from the browser's cache, but for the box on the page, which has its own words", () => {
    leave(ADA, stored("c1"), EDITED);
    const leaves = drafts.boxOnPage(ADA, () => [
      fresh("n1"),
      words("Which tyre fits?"),
    ]);
    leaveThePage(true);
    // A newer page of the same tab, which the browser left this one for, wrote its own.
    writeInTheTab("ada", [
      ["c2", words("And the saddle?")],
      ["new", words("Which tyre fits?")],
    ]);

    window.dispatchEvent(
      new PageTransitionEvent("pageshow", { persisted: true }),
    );

    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c2"))).toEqual(
      words("And the saddle?"),
    );
    // In the box, and kept beside it no longer.
    expect(drafts.takeDraft(ADA, fresh("n1"))).toBeNull();
    leaves();
    leaveThePage();
    expect(inTheTab()).toEqual({
      account: "ada",
      drafts: [
        ["c2", words("And the saddle?")],
        ["new", words("Which tyre fits?")],
      ],
    });
  });

  it("of another account gives none when the page comes back from the browser's cache, and is left alone", () => {
    leave(ADA, stored("c1"), EDITED);
    leaveThePage(true);
    writeInTheTab("ben", [["c2", words("And the saddle?")]]);
    const newer = inTheTab();

    window.dispatchEvent(
      new PageTransitionEvent("pageshow", { persisted: true }),
    );

    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c2"))).toBeNull();
    expect(inTheTab()).toEqual(newer);
  });

  it("isn't read again when the page is shown, not from the browser's cache", () => {
    leave(ADA, stored("c1"), EDITED);
    leaveThePage();
    writeInTheTab("ada", [["c2", words("And the saddle?")]]);

    window.dispatchEvent(
      new PageTransitionEvent("pageshow", { persisted: false }),
    );

    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
    expect(drafts.draftLeft(ADA, stored("c2"))).toBeNull();
  });

  /** The tab's copy with `draft` as the draft of "c1". */
  const holding = (draft: unknown) =>
    JSON.stringify({ account: "ada", drafts: [["c1", draft]] });

  it("is believed as the tests below write it, when it is as the module does", async () => {
    window.sessionStorage.setItem("actio.drafts", holding(EDITED));

    const again = await aPage();

    expect(again.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
  });

  it.each<{ what: string; copy: string }>([
    { what: "isn't JSON", copy: "{drafts" },
    { what: "is nothing", copy: "null" },
    {
      what: "holds no list of drafts",
      copy: JSON.stringify({ account: "ada", drafts: { c1: EDITED } }),
    },
    {
      what: "has a member too many",
      copy: JSON.stringify({
        account: "ada",
        drafts: [["c1", EDITED]],
        version: 1,
      }),
    },
    {
      what: "holds an entry that is no pair",
      copy: JSON.stringify({ account: "ada", drafts: [["c1", EDITED, 1]] }),
    },
    {
      what: "names a conversation by something other than text",
      copy: JSON.stringify({
        account: "ada",
        drafts: [
          ["c1", EDITED],
          [1, EDITED],
        ],
      }),
    },
    {
      what: "names a conversation twice",
      copy: JSON.stringify({
        account: "ada",
        drafts: [
          ["c1", EDITED],
          ["c1", EDITED],
        ],
      }),
    },
    {
      what: "holds more drafts than are kept",
      copy: JSON.stringify({
        account: "ada",
        drafts: Array.from({ length: 101 }, (_, index) => [
          `c${String(index)}`,
          EDITED,
        ]),
      }),
    },
    { what: "has a draft that is text", copy: holding("And the saddle?") },
    {
      what: "has a draft without a member",
      copy: holding({ text: "And the saddle?", edit: null }),
    },
    {
      what: "has a draft with a member too many",
      copy: holding({ ...EDITED, files: [] }),
    },
    {
      what: "has words that aren't text",
      copy: holding({ ...EDITED, text: 7 }),
    },
    {
      what: "has a draft of nothing",
      copy: holding(words(" ")),
    },
    {
      what: "has an edit that is a list",
      copy: holding({ ...EDITED, edit: ["q1", ""] }),
    },
    {
      what: "has an edit of no question",
      copy: holding({ ...EDITED, edit: { held: "" } }),
    },
    {
      what: "names the edited question by something other than text",
      copy: holding({ ...EDITED, edit: { question: 7, held: "" } }),
    },
    {
      what: "has an edit that kept something other than text",
      copy: holding({ ...EDITED, edit: { question: "q1", held: null } }),
    },
    {
      what: "has an edit with a member too many",
      copy: holding({
        ...EDITED,
        edit: { question: "q1", held: "", at: 0 },
      }),
    },
    {
      what: "has what was taken off as text",
      copy: holding({ ...EDITED, off: "d1" }),
    },
    {
      what: "names the question something was taken off by something other than text",
      copy: holding({ ...EDITED, off: { question: null, documents: [] } }),
    },
    {
      what: "has no list of what was taken off",
      copy: holding({ ...EDITED, off: { question: "q1", documents: "d1" } }),
    },
    {
      what: "names a document by something other than text",
      copy: holding({
        ...EDITED,
        off: { question: "q1", documents: ["d1", 2] },
      }),
    },
    {
      what: "has what was taken off with a member too many",
      copy: holding({
        ...EDITED,
        off: { question: "q1", documents: ["d1"], names: [] },
      }),
    },
  ])("is taken for none when it $what", async ({ copy }) => {
    window.sessionStorage.setItem("actio.drafts", copy);

    const again = await aPage();

    expect(again.draftLeft(ADA, stored("c1"))).toBeNull();
    // And keeps on as ever.
    leave(ADA, stored("c2"), words("And the saddle?"), again);
    expect(again.draftLeft(ADA, stored("c2"))).toEqual(
      words("And the saddle?"),
    );
  });

  it("of before goes where the browser refuses the write, as when its storage is full, and the page keeps its drafts", () => {
    leave(ADA, stored("c1"), EDITED);
    leaveThePage();
    expect(inTheTab()).not.toBeNull();
    leave(ADA, stored("c1"), words("And the saddle?"));
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Full", "QuotaExceededError");
    });

    leaveThePage();

    expect(inTheTab()).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(
      words("And the saddle?"),
    );
  });

  it("isn't asked when the page comes back from the browser's cache after a write that the browser refused, so the page keeps its drafts, and is asked again once a write went through", () => {
    leave(ADA, stored("c1"), EDITED);
    const refused = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new DOMException("Full", "QuotaExceededError");
      });
    leaveThePage(true);
    expect(inTheTab()).toBeNull();

    window.dispatchEvent(
      new PageTransitionEvent("pageshow", { persisted: true }),
    );

    // No copy is this page's: what it keeps is all there is.
    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);

    // The storage takes a write again, and a newer page of the tab wrote its own since.
    refused.mockRestore();
    leaveThePage(true);
    writeInTheTab("ada", [["c2", words("And the saddle?")]]);
    window.dispatchEvent(
      new PageTransitionEvent("pageshow", { persisted: true }),
    );

    expect(drafts.draftLeft(ADA, stored("c1"))).toBeNull();
    expect(drafts.draftLeft(ADA, stored("c2"))).toEqual(
      words("And the saddle?"),
    );
  });

  it("is none where the browser refuses its storage, and the page keeps its drafts", () => {
    const refuse = () => {
      throw new DOMException("Refused", "SecurityError");
    };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(refuse);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(refuse);
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(refuse);

    leave(ADA, stored("c1"), EDITED);
    leaveThePage();

    expect(drafts.draftLeft(ADA, stored("c1"))).toEqual(EDITED);
  });
});
