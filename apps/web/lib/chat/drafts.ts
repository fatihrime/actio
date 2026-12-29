// What the box of each conversation held when the conversation left the page, so that it
// is in the box again when the conversation is next there (ADR 0095).
//
// A draft is the box's words, the edit of a question that was under way in it, and what had
// been taken off an earlier question's files. A conversation the server has is told by its
// id. The new chat, the one it doesn't have yet, gets another id every time it comes onto
// the page, so its draft has a name of its own. A draft is in one place at a time: put into
// the box, it is kept no longer, until its conversation leaves the page again. And it is
// kept for one session (`Session.holder`): a new one finds none of the last one's.
//
// The drafts are kept in the page's memory, which is the truth while the page lives, and
// for the tab, in its `sessionStorage`, as the places are (./places.ts): for the same
// account, read once, and again when the page comes back from the browser's back/forward
// cache. They are written there when the page is left (`pagehide`) and when it is hidden,
// since a browser that ends a tab in the background tells it of nothing later, and never at
// a key. What the box on the page holds then is written with them: the box is asked
// (`boxOnPage`). What is stored is a question's words, and nothing of it is believed
// without looking: what isn't as this module writes it is as if there were none, and so is
// storage the browser refuses.
import { accountOf } from "@/lib/session";

import type { TakenOff } from "./attached";

/** The edit of a question on the page, in the box. */
export interface Edit {
  /** The question that is being edited, by its id. */
  question: string;
  /** What "Cancel" puts back into the box: what it held when the edit began, its words
   * alone. Or, where that was nothing, the words of a question that didn't arrive while
   * the edit held the box (`resync` in components/chat/chat.tsx). */
  held: string;
}

/** What a conversation's box holds, but for the files of its own (./attached.ts). */
export interface Draft {
  /** Its words, as its element holds them. */
  text: string;
  /** The edit that is under way in it, if one is. */
  edit: Edit | null;
  /** What was taken off an earlier question's documents. */
  off: TakenOff | null;
}

/** The conversation whose box it is. */
export interface Drafted {
  /** Its id, which for a new chat is the page's own, another one each time. */
  id: string;
  /** Whether the server has it, as far as the page knows: it is the new chat until then. */
  exists: boolean;
}

/** How many conversations' drafts are kept at the most: those most recently left. */
export const DRAFTS_KEPT = 100;

/** The name the new chat's draft is kept under, which is no id. */
export const NEW_CHAT = "new";

/** Where the tab keeps the drafts: `{ account, drafts }`, the account whose they are, and
 * the drafts as pairs of a conversation's id, or `NEW_CHAT`, and its draft, the one left
 * longest ago first. */
export const DRAFTS_STORED = "actio.drafts";

/** Whose drafts are kept, and the drafts, by conversation, the one left longest ago
 * first. */
let holder: string | null = null;
const drafts = new Map<string, Draft>();
/** Whether the tab's copy has been read, which is once. */
let read = false;
/** The conversations this page deleted in this session, whose boxes are kept no longer: one
 * leaves the page only after its delete was answered. */
const deleted = new Set<string>();
/** The conversation on the page, whose session it is shown in, and what its box holds at
 * the moment it is asked. */
let onPage: { who: string | null; box: () => [Drafted, Draft] } | null = null;
/** Whether the browser refused this page's last write of the tab's copy: the tab has nothing
 * of this page's then, and what the page keeps is all there is of it. */
let unwritten = false;

/** Whether the drafts are those of the session `who`, as `Session.holder` says it.
 *
 * The first time there is someone, the drafts become theirs: the tab's copy, when it is
 * their account's, and the copy is let go otherwise. After that, whose they are is
 * `holdDraftsFor`'s to change alone: whoever asks for another session, one before or one
 * that the page hasn't said yet, finds nothing, and changes nothing. */
function areOf(who: string | null): boolean {
  if (!read && who !== null) {
    read = true;
    holder = who;
    const stored = fromTab();
    if (stored !== null && stored.account === accountOf(who)) {
      takeFrom(stored);
    } else if (stored !== null) {
      forgetInTab();
    }
    window.addEventListener("pagehide", keepInTab);
    window.addEventListener("pageshow", backFromTheCache);
    document.addEventListener("visibilitychange", keepIfHidden);
  }
  return who !== null && who === holder;
}

/** Whose drafts to hold: the page says so whenever the session changes hands, so that the
 * last session's are let go at once, from the tab's copy too. */
export function holdDraftsFor(who: string | null): void {
  if (!areOf(who) && read && who !== holder) {
    holder = who;
    drafts.clear();
    deleted.clear();
    forgetInTab();
  }
}

/** What the reader of session `who` left in the box of the conversation `of`, or nothing.
 * Changes nothing: what is drawn with it may be drawn twice, or not at all.
 *
 * Where that conversation's box is still on the page, that is what it holds now: "New chat"
 * pressed in a new chat has the next one drawn before the one that is there has left. */
export function draftLeft(who: string | null, of: Drafted): Draft | null {
  return areOf(who) ? (asOfNow().get(nameOf(of)) ?? null) : null;
}

/** The same, once that conversation is on the page, for its box: the draft is there from
 * now on, and no longer kept. */
export function takeDraft(who: string | null, of: Drafted): Draft | null {
  if (!areOf(who)) {
    return null;
  }
  const draft = drafts.get(nameOf(of)) ?? null;
  drafts.delete(nameOf(of));
  return draft;
}

/** A conversation is on the page, in the session `who`: `box` says which one it is and what
 * its box holds, whenever it is asked. Hands back what to call as it leaves the page, while
 * its box is still there: what that holds then is kept. */
export function boxOnPage(
  who: string | null,
  box: () => [Drafted, Draft],
): () => void {
  const its = { who, box };
  onPage = its;
  return () => {
    if (onPage === its) {
      onPage = null;
    }
    if (areOf(who)) {
      keepIn(drafts, ...box());
    }
  };
}

/** The reader of session `who` deleted the conversation `id`: its draft is let go, and what
 * its box holds, where it is on the page still, isn't kept. */
export function letDraftGo(who: string | null, id: string): void {
  if (areOf(who)) {
    drafts.delete(id);
    deleted.add(id);
  }
}

/** What a conversation's draft is kept under. */
function nameOf({ id, exists }: Drafted): string {
  return exists ? id : NEW_CHAT;
}

/** Whether a draft holds nothing that is worth keeping: blank space at the most, no edit,
 * and nothing taken off. */
function isNothing({ text, edit, off }: Draft): boolean {
  return (
    text.trim() === "" &&
    edit === null &&
    (off === null || off.documents.length === 0)
  );
}

/** Put the draft of the conversation `of` into `kept`, where it is the last to be let go, in
 * the place of the one kept for it before: none where there is nothing to keep, and none of
 * a conversation that was deleted. */
function keepIn(kept: Map<string, Draft>, of: Drafted, draft: Draft): void {
  if (deleted.has(of.id)) {
    return;
  }
  kept.delete(nameOf(of));
  if (isNothing(draft)) {
    return;
  }
  kept.set(nameOf(of), draft);
  for (const oldest of kept.keys()) {
    if (kept.size <= DRAFTS_KEPT) {
      break;
    }
    kept.delete(oldest);
  }
}

/** The drafts as they are at this moment: those kept, and after them what the box on the
 * page holds, as if its conversation left now. */
function asOfNow(): Map<string, Draft> {
  const now = new Map(drafts);
  if (onPage !== null && onPage.who === holder) {
    keepIn(now, ...onPage.box());
  }
  return now;
}

/** The page is shown again. When it comes back from the browser's back/forward cache, a
 * newer page of the same tab may have written the tab's copy meanwhile: the drafts become
 * that copy, as far as it is this session's account's, and none otherwise, so that this
 * page's older ones aren't written over it. But for the draft of the conversation on the
 * page: its box holds its words, as it did when the page was left. The copy itself stays as
 * it is.
 *
 * Not where the browser refused this page's last write, as when its storage is full: no copy
 * is this page's then, and the drafts it keeps would be lost for one that isn't there. */
function backFromTheCache(event: PageTransitionEvent): void {
  if (!event.persisted || unwritten) {
    return;
  }
  drafts.clear();
  const stored = fromTab();
  if (
    stored !== null &&
    holder !== null &&
    stored.account === accountOf(holder)
  ) {
    takeFrom(stored);
  }
  if (onPage !== null) {
    const [of] = onPage.box();
    drafts.delete(nameOf(of));
  }
}

/** The page is seen again, or hidden from now on, as behind another tab: then the drafts are
 * written, since the browser may end the tab there, and tells it of nothing. */
function keepIfHidden(): void {
  if (document.visibilityState === "hidden") {
    keepInTab();
  }
}

/** Write the drafts to the tab's copy, with what the box on the page holds. Where there is
 * none, or the browser refuses to write them, as when its storage is full, the copy that
 * was there goes: an older draft must not come back in the place of a newer one. */
function keepInTab(): void {
  const now = asOfNow();
  unwritten = false;
  if (holder === null || now.size === 0) {
    forgetInTab();
    return;
  }
  const copy: Copy = { account: accountOf(holder), drafts: [...now] };
  try {
    window.sessionStorage.setItem(DRAFTS_STORED, JSON.stringify(copy));
  } catch {
    unwritten = true;
    forgetInTab();
  }
}

function forgetInTab(): void {
  try {
    window.sessionStorage.removeItem(DRAFTS_STORED);
  } catch {
    // Refused: nothing could have been written there either.
  }
}

/** The tab's copy, as `keepInTab` writes it. */
interface Copy {
  account: string;
  drafts: [string, Draft][];
}

/** Have the drafts of the tab's copy, in its order. */
function takeFrom(stored: Copy): void {
  for (const [name, draft] of stored.drafts) {
    drafts.set(name, draft);
  }
}

/** The tab's copy, when there is one and it is as `keepInTab` writes it: nothing
 * otherwise. */
function fromTab(): Copy | null {
  let value: unknown;
  try {
    const text = window.sessionStorage.getItem(DRAFTS_STORED);
    if (text === null) {
      return null;
    }
    value = JSON.parse(text);
  } catch {
    return null;
  }
  return isCopy(value) ? value : null;
}

/** Whether `value` is a record with these members, and no other. */
function hasOnly<Name extends string>(
  value: unknown,
  ...names: Name[]
): value is Record<Name, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    Object.keys(value).length === names.length &&
    names.every((name) => Object.hasOwn(value, name))
  );
}

function isCopy(value: unknown): value is Copy {
  if (
    !hasOnly(value, "account", "drafts") ||
    typeof value.account !== "string" ||
    !Array.isArray(value.drafts) ||
    value.drafts.length > DRAFTS_KEPT
  ) {
    return false;
  }
  const names = new Set<unknown>();
  for (const entry of value.drafts as unknown[]) {
    if (!Array.isArray(entry) || entry.length !== 2) {
      return false;
    }
    const [name, draft] = entry as unknown[];
    if (typeof name !== "string" || names.has(name) || !isDraft(draft)) {
      return false;
    }
    names.add(name);
  }
  return true;
}

/** Whether `value` is a draft that is kept: words, an edit or none, what was taken off or
 * nothing, and something among them that is worth keeping. */
function isDraft(value: unknown): value is Draft {
  return (
    hasOnly(value, "text", "edit", "off") &&
    typeof value.text === "string" &&
    (value.edit === null || isEdit(value.edit)) &&
    (value.off === null || isTakenOff(value.off)) &&
    !isNothing({ text: value.text, edit: value.edit, off: value.off })
  );
}

function isEdit(value: unknown): value is Edit {
  return (
    hasOnly(value, "question", "held") &&
    typeof value.question === "string" &&
    typeof value.held === "string"
  );
}

function isTakenOff(value: unknown): value is TakenOff {
  return (
    hasOnly(value, "question", "documents") &&
    typeof value.question === "string" &&
    Array.isArray(value.documents) &&
    (value.documents as unknown[]).every(
      (document) => typeof document === "string",
    )
  );
}
