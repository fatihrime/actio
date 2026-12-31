// Where the keyboard is, and whose a key is.
import { pointerIsCoarse } from "./media";

/** Whether the keyboard is on nothing, as when the element that had it left the page:
 * that says nothing of it, and leaves the keyboard to the page's body. */
export function keyboardLost(): boolean {
  const on = document.activeElement;
  return on === null || on === document.body;
}

/** Whether a keydown is an input method's own, which composes characters (Japanese,
 * Chinese, Korean): its Enter takes what was composed, and is no Enter of the box's.
 *
 * Browsers say so by `isComposing`, but for one keydown: Safari ends the composition
 * before it sends the keydown of the Enter that ended it, which then says that nothing is
 * being composed. It has the key code of every key an input method took, 229. */
export function isInputMethods(event: KeyboardEvent): boolean {
  // eslint-disable-next-line @typescript-eslint/no-deprecated -- no other member tells Safari's keydown
  return event.isComposing || event.keyCode === 229;
}

/** Whether an Enter in a box of several lines, where a question is written or an answer in
 * the inbox, sends what the box holds. Otherwise the key is the browser's, which starts a
 * new line.
 *
 * With Shift it never does. Without, it does, but where the main pointer is a finger: the
 * keyboard on a phone's screen has no Shift+Enter, and a text of two lines could not be
 * written. There the button sends, and Enter with Ctrl or Cmd held, as on the keyboard of
 * a tablet. Asked at the press, and never at a draw: nothing drawn depends on it. */
export function enterSends(event: KeyboardEvent): boolean {
  return (
    !event.shiftKey && (event.ctrlKey || event.metaKey || !pointerIsCoarse())
  );
}

/** What takes away the `tabindex` that `keyboardTo` gave an element, while it is still
 * listened for. */
const givenBack = new WeakMap<HTMLElement, () => void>();

/** Put the keyboard on `element`, which can't take it otherwise, as a page's `main`, and
 * let it take the keyboard only while it has it from here: it is given `tabindex="-1"`,
 * which is taken away again at the first of two things, the keyboard leaving it (`blur`)
 * or a press of the pointer inside it, heard before the press has its effect (in the
 * capture phase). Both listeners go when either has fired, and a second call while
 * they are there leaves them as they are: one pair.
 *
 * An element that can always take the keyboard takes it at every press on what is in it
 * that can't: the keys that scroll then scroll nothing inside it, in Chromium, Firefox
 * and WebKit, and WebKit puts the keyboard on it at a press on a button, which it puts on
 * no button. The attribute is no component's: React leaves it as this left it. */
export function keyboardTo(element: HTMLElement): void {
  if (!givenBack.has(element)) {
    const giveBack = () => {
      element.removeAttribute("tabindex");
      element.removeEventListener("blur", giveBack);
      element.removeEventListener("pointerdown", giveBack, true);
      givenBack.delete(element);
    };
    element.addEventListener("blur", giveBack);
    element.addEventListener("pointerdown", giveBack, true);
    givenBack.set(element, giveBack);
  }
  element.setAttribute("tabindex", "-1");
  element.focus();
}
