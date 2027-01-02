// A model whose room for one request is smaller than a question is passed over for it,
// and the model that stands in for it answers (ADR 0029). Its room is the smaller of
// its window and the tokens its server takes in a minute, which the stack's "narrow"
// states (deploy/e2e/config/models.toml). What only the whole stack shows: the stack's
// models file read by the real API, Actio's guess at a real question, the room said
// as the list's window, a real stand-in asked through the real walk, the turn's record
// that names it, and the page's two lines, under the answer and under the box. The
// rule's variants are the API's tests (apps/api/tests/test_turns_stand_ins_api.py,
// test_catalog.py), and the page's the component tests' (lib/chat/figures.test.ts,
// lib/chat/context.test.ts, components/chat/answered-by.test.tsx).
import { expect, test } from "./chat";
import { figuresOf, pickerOf } from "./models";
import { lastTurn } from "./turns";
import type { Turn } from "./turns";

/** The short question: 102 to 105 tokens by Actio's guess with the instructions, by the
 * date in them, well inside Narrow's room of 5,000 (deploy/e2e/config/models.toml). */
const SHORT = "Name a bike part.";

/** 640 numbers of ten digits, none twice. */
const NUMBERS = Array.from({ length: 640 }, (_, at) =>
  String(1_000_000_007 + at * 7_919),
);

/** The long question: a digit is a token to Actio's guess, so this is about 6,500 tokens
 * in 7,083 characters, over Narrow's room and inside the 8,192 of the model that stands
 * in for it. The fake counts a word a token, so its echo, 649 of them, isn't cut. */
const LONG = `Which of these frame numbers is here twice? ${NUMBERS.join(" ")}`;

/** What the meter says of a turn's figure of Narrow's room, its share in the words that
 * `share` matches, as the page words both. */
function filled(turn: Turn, share: string): RegExp {
  if (turn.context_tokens === null) {
    throw new Error("the turn has no figure");
  }
  const tokens = new Intl.NumberFormat("en").format(turn.context_tokens);
  return new RegExp(`^${share} full: ${tokens} of 5,000 tokens$`);
}

test("a question larger than a model's room is answered by the model that stands in for it, and a short one by the model itself, and how full is said of the chosen model's room after both", async ({
  chat,
  page,
}) => {
  const picker = pickerOf(page);
  const meter = page.getByRole("meter", { name: "Context" });
  await chat.open();
  await picker.button.click();
  await picker.row("Narrow").click();
  await expect(picker.button).toHaveAccessibleName("Model: Narrow");

  // The long question, first: too large for Narrow's room by the guess, and the model
  // that stands in for it has room. First, because Narrow's tokens a minute are its
  // budget too, and a request larger than a whole budget fits it only while it is full:
  // in the half second after the short question below, the count would say that Narrow
  // has no budget left for this one, and a stack whose rule of the room was broken would
  // ask it after the stand-in for that, and pass. Asked while the budget is full, as it
  // is unless another run of this test asked its short question in the last half second,
  // such a stack asks Narrow, which answers under its own name.
  await chat.ask(LONG);

  // Seven thousand characters there and back, and drawn: they may take longer than the 5
  // s Playwright's own look waits, when the stack is busy with the other tests.
  await expect(chat.answers).toHaveText(`Echo: ${LONG}`, { timeout: 20_000 });
  await chat.answered();
  const long = await lastTurn(page);
  // The turn is the model asked's, and its record names the one that wrote the answer.
  expect([long.model, long.answered_by]).toEqual(["narrow", "standard"]);
  // And says why the one asked didn't: for its room, and not for its budget.
  expect(long.passed_over).toBe("room");
  await expect(figuresOf(page).last()).toHaveText(
    "answered by Fake model in place of Narrow, which had no room for this conversation",
  );
  // The figure the model that answered counted, of the room of the one that was chosen,
  // and not of that model's own window: an estimate, which "about" says.
  await expect(meter).toHaveAttribute(
    "aria-valuetext",
    filled(long, "about \\d+%"),
  );

  // The control, in a new chat: the short question fits, and the model chosen answers it
  // itself. The same server answers under either name, so the long question's record
  // above shows that Narrow wasn't asked for it: asked, it would have answered, under its
  // own name, as it does here.
  await chat.newChat.click();
  await expect(chat.questions).toHaveCount(0);
  await chat.ask(SHORT);

  await expect(chat.answers).toHaveText(`Echo: ${SHORT}`);
  await chat.answered();
  const short = await lastTurn(page);
  expect([short.model, short.answered_by]).toEqual(["narrow", "narrow"]);
  await expect(figuresOf(page).last()).toHaveText("answered by Narrow");
  // Of its room, which the list of models says as its window: not the 8,192 its
  // server holds.
  await expect(meter).toHaveAttribute(
    "aria-valuetext",
    filled(short, "(under 1%|\\d+%)"),
  );
});
