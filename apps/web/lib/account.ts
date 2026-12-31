// What the API asks of an account's email address and password, of the name of an API
// key, and of an account's instructions, so a form can say it before anything is sent.
// The API has the last word: these only save a round trip. A test holds the numbers to
// the API's own (tests/contract/limits.test.ts).
import { WHOLE } from "@/lib/chat/figures";

/** The longest email address the API takes. */
export const EMAIL_MAX = 254;
/** A new password's length, in characters (ADR 0010): no other rule. */
export const PASSWORD_MIN = 10;
export const PASSWORD_MAX = 256;
/** An API key's name's length, in characters, without the spaces around it (ADR 0033):
 * no other rule. */
export const KEY_NAME_MIN = 1;
export const KEY_NAME_MAX = 64;
/** The longest instructions the API takes, in characters, the white space at their ends
 * among them (ADR 0098): no other rule. */
export const INSTRUCTIONS_MAX = 2000;

/** What is wrong with an email address, in words for its owner. Nothing if it has the
 * form of one. Whether it is anyone's, only the API can say. */
export function emailProblem(email: string): string | null {
  if (email === "") {
    return "Enter your email address.";
  }
  if (!/^[^@\s]+@[^@\s]+$/.test(email) || email.length > EMAIL_MAX) {
    return "This doesn’t look like an email address.";
  }
  return null;
}

/** What is wrong with a password that is being chosen. Nothing if the API will take
 * it. */
export function newPasswordProblem(password: string): string | null {
  // Counted as the API counts, by code point: "é" is one character here, and so is a
  // plain emoji, which JavaScript's `length` would count as two.
  const length = Array.from(password).length;
  if (length < PASSWORD_MIN) {
    return `Use at least ${String(PASSWORD_MIN)} characters.`;
  }
  if (length > PASSWORD_MAX) {
    return `Use at most ${String(PASSWORD_MAX)} characters.`;
  }
  return null;
}

/** What is wrong with a name for an API key, as it is sent: without the spaces around
 * it. Nothing if the API will take it. */
export function keyNameProblem(name: string): string | null {
  // By code point, as the API counts, and as a new password is counted above.
  const length = Array.from(name).length;
  if (length < KEY_NAME_MIN) {
    return "Give the key a name.";
  }
  if (length > KEY_NAME_MAX) {
    return `Use ${String(KEY_NAME_MIN)} to ${String(KEY_NAME_MAX)} characters.`;
  }
  return null;
}

/** Said of instructions that are too long, by the page's count or by the API's. */
export const INSTRUCTIONS_TOO_LONG = `Use at most ${WHOLE.format(INSTRUCTIONS_MAX)} characters.`;

/** How many more characters instructions may have, as they are sent: less than none, by
 * how many they are too long. */
export function instructionsLeft(text: string): number {
  // By code point, as the API counts, and as a new password is counted above.
  return INSTRUCTIONS_MAX - Array.from(text).length;
}

/** What is wrong with instructions, as they are sent: with the white space at their ends,
 * which the API counts before it takes it off. Nothing if the API will take them: also
 * where there are none, which takes away the ones that were kept. */
export function instructionsProblem(text: string): string | null {
  return instructionsLeft(text) < 0 ? INSTRUCTIONS_TOO_LONG : null;
}
