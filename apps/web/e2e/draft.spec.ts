// What the box of a conversation holds when the conversation leaves the page is in it again
// when the conversation is next there (ADR 0095), through the whole stack: what only a real
// browser shows. That it is there once the page was loaded again, which the browser's own
// storage and its own word that the page is left bring about; and that the box, which takes
// its height from the window, is as high as its draft makes it before the conversation is
// put at its reader's place. And of the files attached in it (ADR 0096), what only the whole
// stack shows: that the server has them still when they are in the box again, and that the
// page that is left for good has deleted them. Which draft is whose, and when one is let go,
// is the component tests' (components/chat/draft.test.tsx, lib/chat/drafts.test.ts).
import type { Locator, Page } from "@playwright/test";

import { expect, test } from "./chat";
import type { Chat } from "./chat";
import { attach, brought, CARE, kept, READ_WITHIN, row } from "./files";

/** What the box says while a question is being edited. */
function editing(page: Page): Locator {
  return page.getByText(
    "Editing your question. The earlier one is kept, with what followed it.",
  );
}

test("words typed in a new chat, and in a stored conversation, are each there again after the other was on the page, by “New chat”, from the list and by Back, and once the page was loaded again", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask("Flat tyres");
  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await chat.answered();
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await expect(chat.box).toHaveValue("");
  await chat.box.fill("Which tyre fits?");

  await chat.listed.first().click();

  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await expect(chat.box).toHaveValue("");
  await expect(chat.send).toBeDisabled();
  await chat.box.fill("And which tube?");

  await chat.newChat.click();

  await expect(chat.questions).toHaveCount(0);
  await expect(chat.box).toHaveValue("Which tyre fits?");
  await expect(chat.send).toBeEnabled();

  await page.goBack();

  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await expect(chat.box).toHaveValue("And which tube?");
  await expect(chat.send).toBeEnabled();

  // Loaded again with that one on the page, and then with the new chat.
  await page.reload();

  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await expect(chat.box).toHaveValue("And which tube?");

  await page.goBack();

  await expect(chat.questions).toHaveCount(0);
  await expect(chat.box).toHaveValue("Which tyre fits?");

  await page.reload();

  await expect(chat.box).toHaveValue("Which tyre fits?");
  await expect(chat.send).toBeEnabled();
  await chat.listed.first().click();
  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await expect(chat.box).toHaveValue("And which tube?");
});

/** How many exchanges the long conversation has: several windows of them, more than the
 * page draws at once. */
const EXCHANGES = 20;

/** Make a conversation of `EXCHANGES` exchanges through the API, from the page's own
 * session, with what the page posts for a question (lib/chat/turns.ts). Of the model that
 * costs nothing: the whole conversation is sent with each question, and counted. */
async function aLongConversation(chat: Chat): Promise<void> {
  await chat.open();
  await expect(chat.box).toBeVisible(); // the page has its session
  await chat.page.evaluate(async (count) => {
    const conversation = crypto.randomUUID();
    let parent: string | null = null;
    for (let index = 1; index <= count; index++) {
      const response: Response = await fetch(
        `/api/conversations/${conversation}/turns`,
        {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            message: {
              id: crypto.randomUUID(),
              parts: [{ type: "text", text: `Part ${String(index)}?` }],
            },
            parent_id: parent,
            thinking: false,
            model: "local",
          }),
        },
      );
      // Read to its end: the turn is over then. The answer's id is in its first event.
      const stream: string = await response.text();
      const answer: string | undefined =
        /"type":"start","messageId":"([^"]+)"/.exec(stream)?.[1];
      if (!response.ok || answer === undefined) {
        throw new Error(
          `A turn was refused (${String(response.status)}): ${stream}`,
        );
      }
      parent = answer;
    }
  }, EXCHANGES);
}

/** Wait until every message of it is on the page. */
async function allIn(chat: Chat): Promise<void> {
  await expect(chat.questions).toHaveCount(EXCHANGES);
  await expect(chat.answers).toHaveCount(EXCHANGES);
}

/** A question of more lines than the box shows at once: it is as high as it gets. */
const DRAFT = Array.from(
  { length: 12 },
  (_, line) => `Line ${String(line + 1)} of a question.`,
).join("\n");

/** How far from the conversation's end its reader leaves it, in pixels: not at the end, and
 * less than the box grows by its draft. So with a box of two rows, the window is higher
 * than what is left below the reader's place, and the place can't be reached. */
const FROM_THE_END = 100;

/** A place in the conversation: the message at the window's top, the first whose bottom
 * edge is below the top edge of what scrolls, and how far that edge is below the message's
 * top edge, in pixels. */
interface Place {
  message: string;
  offset: number;
}

/** What the page was like at the start of one frame. */
interface Frame {
  /** What its box held. */
  words: string;
  /** How far the top edge of what scrolls was below the top edge of the place's message:
   * nothing while that one wasn't shown. */
  offset: number | null;
}

/** In the page: from now on, note at the start of each frame what the box holds and where
 * the message `message` stands, from the first frame that shows a message. */
function watchThePlace(message: string): void {
  const seen: Frame[] = [];
  Reflect.set(window, "framesSeen", seen);
  const look = () => {
    const scroller = document.querySelector('[role="log"]')?.parentElement;
    const box = document.querySelector<HTMLTextAreaElement>(
      'textarea[aria-label="Message"]',
    );
    if (
      scroller !== null &&
      scroller !== undefined &&
      box !== null &&
      scroller.querySelector("article") !== null
    ) {
      const placed = scroller.querySelector(`[data-message-id="${message}"]`);
      seen.push({
        words: box.value,
        offset:
          placed === null || placed.closest("[hidden]") !== null
            ? null
            : scroller.getBoundingClientRect().top -
              placed.getBoundingClientRect().top,
      });
    }
    requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
}

test("a long conversation left away from its end with a draft of many lines opens at the same place, with its draft in the box, at every frame", async ({
  chat,
  page,
}) => {
  await aLongConversation(chat);
  await page.reload(); // the list is read again, with the conversation in it
  const row = chat.listed.first();
  await expect(row).toBeVisible();
  await row.click();
  await allIn(chat);
  const height = async () => (await chat.box.boundingBox())?.height ?? NaN;
  const empty = await height();
  await chat.box.fill(DRAFT);
  // The control: the place below can't be reached with the box as it was.
  expect((await height()) - empty).toBeGreaterThan(FROM_THE_END);
  await expect.poll(() => chat.below()).toBeLessThanOrEqual(1);

  // The reader goes up a little, and leaves.
  const place = await chat.scroller.evaluate((scroller, up): Place => {
    scroller.scrollTop -= up;
    const top = scroller.getBoundingClientRect().top;
    const first = [
      ...scroller.querySelectorAll<HTMLElement>("[data-message-id]"),
    ].find((message) => message.getBoundingClientRect().bottom > top);
    if (first === undefined) {
      throw new Error("The page shows no message.");
    }
    return {
      message: first.dataset.messageId ?? "",
      offset: top - first.getBoundingClientRect().top,
    };
  }, FROM_THE_END);
  // The page took it for the reader's scroll.
  await expect(
    page.getByRole("button", { name: "Go to the newest message" }),
  ).toBeVisible();
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await expect(chat.box).toHaveValue("");
  await page.evaluate(watchThePlace, place.message);

  await row.click();

  await allIn(chat);
  await expect(chat.box).toHaveValue(DRAFT);
  const frames = await page.evaluate(
    () => Reflect.get(window, "framesSeen") as Frame[],
  );
  expect(frames.length).toBeGreaterThan(0);
  expect(
    frames.filter(
      ({ words, offset }) =>
        words !== DRAFT ||
        offset === null ||
        Math.abs(offset - place.offset) > 2,
    ),
  ).toEqual([]);
});

test("an edit under way is there once the page was loaded again, with its line and its words, and “Cancel” gives the box back what it held before", async ({
  chat,
  page,
}) => {
  await chat.open();
  await chat.ask("Which tyre fits?");
  await expect(chat.answers).toHaveText("Echo: Which tyre fits?");
  await chat.answered();
  await chat.box.fill("And the rims?");
  const edit = page.getByRole("button", { name: "Edit this question" });
  await edit.click();
  await expect(chat.box).toHaveValue("Which tyre fits?");
  await chat.box.fill("Which tyre fits the Tern 3?");

  await page.reload();

  await expect(chat.answers).toHaveText("Echo: Which tyre fits?");
  await expect(chat.box).toHaveValue("Which tyre fits the Tern 3?");
  await expect(editing(page)).toBeVisible();
  await expect(edit).toHaveAttribute("aria-pressed", "true");
  await expect(chat.send).toBeEnabled();

  await page.getByRole("button", { name: "Cancel the edit" }).click();

  await expect(chat.box).toHaveValue("And the rims?");
  await expect(editing(page)).toBeHidden();
  await expect(edit).toHaveAttribute("aria-pressed", "false");
});

test("a file attached in a new chat is ready in its box again after a stored conversation was on the page, and its question is answered from it", async ({
  chat,
}) => {
  await chat.open();
  await chat.ask("Flat tyres");
  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await chat.answered();
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await attach(chat, "Velora Tern care.md", CARE);
  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "Ready",
    READ_WITHIN,
  );
  await chat.box.fill("How often must I oil my chain?");

  await chat.listed.first().click();

  await expect(chat.answers).toHaveText("Echo: Flat tyres");
  await expect(row(chat, "")).toHaveCount(0);

  await chat.newChat.click();

  await expect(chat.questions).toHaveCount(0);
  await expect(row(chat, "Velora Tern care.md")).toContainText("Ready");
  await expect(chat.box).toHaveValue("How often must I oil my chain?");
  expect(await kept(chat)).toBe(1);
  await chat.send.click();

  // The fake model echoes the passage it was shown, and then the question.
  await expect(chat.answers).toContainText(
    "Oil the chain of the Tern every month with a dry lubricant.",
  );
  await expect(chat.answers).toContainText("How often must I oil my chain?");
  await chat.answered();
  await expect(brought(chat)).toHaveText(["Velora Tern care.md"]);
  await expect(row(chat, "")).toHaveCount(0);
});

test("a file attached is no longer attached once the page was loaded again, and its row says so: the server has it no more, and once it is taken off the question can be sent", async ({
  chat,
  page,
}) => {
  await chat.open();
  await attach(chat, "Velora Tern care.md", CARE);
  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "Ready",
    READ_WITHIN,
  );
  await chat.box.fill("How often must I oil my chain?");
  expect(await kept(chat)).toBe(1);

  await page.reload();

  await expect(row(chat, "Velora Tern care.md")).toContainText(
    "No longer attached: files aren’t kept when the page is loaded again. Attach it again.",
  );
  await expect(chat.box).toHaveValue("How often must I oil my chain?");
  await expect(chat.send).toBeDisabled();
  await expect(chat.send).toHaveAttribute(
    "title",
    "Take off the file that can’t be sent.",
  );
  // The page that was left asked for its delete as it went.
  await expect.poll(() => kept(chat)).toBe(0);

  await page
    .getByRole("button", { name: "Remove Velora Tern care.md" })
    .click();

  await expect(row(chat, "")).toHaveCount(0);
  await chat.send.click();
  await expect(chat.answers).toHaveText("Echo: How often must I oil my chain?");
  await chat.answered();
  await expect(brought(chat)).toHaveCount(0);
});
