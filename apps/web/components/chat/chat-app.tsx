"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { ReactElement } from "react";
import useSWR from "swr";

import { Instructions } from "@/components/account/instructions";
import { SessionPlace } from "@/components/account/session-place";
import { PanelIcon, PersonIcon, PlusIcon } from "@/components/icons";
import { InAppLink } from "@/components/in-app-link";
import { Inbox } from "@/components/inbox/inbox";
import { Notice, NoticeButton } from "@/components/notice";
import { SessionStatus } from "@/components/session-status";
import { Sidebar } from "@/components/sidebar/sidebar";
import { afterPaint } from "@/lib/after-paint";
import {
  ApiProblem,
  getConversation,
  listModels,
  showBranch,
} from "@/lib/api/client";
import type { Conversation, Me, Model, ModelList } from "@/lib/api/client";
import { answering, forgetUnlessOffered, useChosen } from "@/lib/chat/chosen";
import { holdDraftsFor, letDraftGo } from "@/lib/chat/drafts";
import { useConversations } from "@/lib/chat/list";
import { explain } from "@/lib/chat/outcomes";
import { holdPlacesFor } from "@/lib/chat/places";
import { useSearch } from "@/lib/chat/search";
import { warmUp } from "@/lib/chat/warm-up";
import { useDocuments } from "@/lib/documents";
import type { Documents } from "@/lib/documents";
import { LIST_HIDDEN_KEY, markListAway } from "@/lib/frame";
import { newId } from "@/lib/ids";
import { keyboardTo, repeatsAPress } from "@/lib/keyboard";
import {
  ACCOUNT,
  conversationPath,
  go,
  LOGIN,
  placeIn,
  SIGNUP,
  usePath,
} from "@/lib/location";
import type { Place } from "@/lib/location";
import { useMedia, WIDE } from "@/lib/media";
import { followChoicesMadeElsewhere } from "@/lib/scheme";
import { useSession } from "@/lib/session";
import { useStoredSwitch } from "@/lib/stored-switch";
import { limitBlocks, useUsage } from "@/lib/usage";
import type { UsageLimits } from "@/lib/usage";

import { Chat } from "./chat";
import { fetchRenderer, useWaitsForRenderer } from "./message";
import { ModelPicker } from "./model-picker";

// How long a conversation that has been read waits for the code that shows its answers
// as markdown, at the most: the page's one wait for that code, which its answers share
// (message.tsx, ADR 0016, revision "an answer that arrives waits for the renderer
// too"). It was this file's own until then, and is named here too.
export { RENDERER_WAIT_MS } from "./message";

/** How often to ask again while the model can't answer, to notice when it can. */
const UNREADY_POLL_MS = 5000;

const HEADER_BUTTON =
  "flex items-center gap-1.5 rounded-lg border border-input px-2.5 py-1.5 text-sm font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

/** The width, edge and colour of the list of conversations beside the chat, which its
 * place has too while nobody has a session yet: one changes with the other. */
const LIST_PLACE = "w-72 shrink-0 border-r border-border bg-sidebar";

/** What the browser's tab says at each place. */
const TITLES: Record<Place["kind"], string> = {
  chat: "Actio",
  login: "Log in · Actio",
  signup: "Sign up · Actio",
  account: "Your account · Actio",
  instructions: "Your instructions · Actio",
  inbox: "Inbox · Actio",
};

/** Whether a place is one of the three for the session: logging in, signing up, the
 * account. */
function isForSession({ kind }: Place): boolean {
  return kind === "login" || kind === "signup" || kind === "account";
}

/** What a press on a found row leads to. */
interface Sought {
  /** The conversation that was found, by its id. */
  conversation: string;
  /** The message of it that was found, by its id. */
  message: string;
  /** The press, by an id of its own: each one opens the conversation anew, also the second
   * on the same row. */
  press: string;
}

/** The app's one screen: the list of conversations, and beside it what the address
 * names.
 *
 * - At "/" that is a new conversation, under an id made here. Nothing is stored until
 *   its first question is sent; then the address becomes "/c/<id>".
 * - At "/c/<id>" the conversation is loaded from the API, unless this page started it
 *   and has shown it ever since. A press on a row of what a search found loads it anew,
 *   whatever the page shows by then, and opens it at the message that was found (ADR 0018,
 *   revision "a press on what was found leads to its message").
 * - At "/login", "/signup" and "/account" it is the form for that (ADR 0019).
 * - At "/instructions" it is what whoever has the session, a guest too, wrote for every
 *   answer to go by, to read, write and save (ADR 0098).
 * - At "/inbox" it is the chats on the installation's channels that asked for a person,
 *   and at "/inbox/<id>" one of them (ADR 0088).
 *
 * Every page of the app shows this one component, so moving between them never loads
 * a page.
 */
export function ChatApp() {
  const path = usePath();
  const place = placeIn(path);
  const inAddress = place.kind === "chat" ? place.conversation : null;
  // The id the next new conversation gets.
  const [fresh, setFresh] = useState(newId);
  // A conversation that began here is on the page for as long as the page shows it.
  // Once the address has named anything else, another conversation or a form, what
  // was held of it is gone, and coming back means reading it from the server like
  // any other. So from then on a new conversation gets another id.
  const showsItsOwn =
    place.kind === "chat" && (inAddress === null || inAddress === fresh);
  const [lastPath, setLastPath] = useState(path);
  // Where the page was left for one of the places for the session, the chat, the
  // instructions or the inbox: where to go back to after logging in.
  const [leftAt, setLeftAt] = useState<string | null>(null);
  if (lastPath !== path) {
    setLastPath(path);
    if (!showsItsOwn) {
      setFresh(newId());
    }
    if (isForSession(place) && !isForSession(placeIn(lastPath))) {
      setLeftAt(lastPath);
    }
  }
  // The message that a found row was pressed for, for as long as its conversation stays on
  // the page as that press opened it. Let go as soon as the address names another
  // conversation, or none: come back to by its row of the list, or by Back, that
  // conversation opens where its reader left it, with no message set apart.
  const [sought, setSought] = useState<Sought | null>(null);
  if (sought !== null && sought.conversation !== inAddress) {
    setSought(null);
  } else if (sought?.conversation === fresh) {
    // One that began on this page, which has shown it without reading it, is read from the
    // server from now on, as any other: the next new conversation gets another id.
    setFresh(newId());
  }
  const id = inAddress ?? fresh;

  const session = useSession();
  const { me } = session;
  // Whether the page knows whose session it has. What arrives with the session fills
  // places that the page's frame held for it until then (ADR 0015, revision of
  // 2026-11-21).
  const known = me !== undefined;
  const list = useConversations(session.holder);
  // Held here and not by the list, which is put away and brought back: its words and what
  // they found are there again then.
  const search = useSearch(session.holder);
  const usage = useUsage(session.holder);

  // What changes the list may change what was found too: a new question, a new title. One
  // function for as long as the session lasts, since the conversation's effects call it.
  const { refresh: readList } = list;
  const { refresh: readFound } = search;
  const onActivity = useCallback(() => {
    readList();
    readFound();
  }, [readList, readFound]);

  useEffect(() => {
    document.title = TITLES[place.kind];
  }, [place.kind]);

  // The code that shows answers as markdown is fetched ahead, so that an answer finds it
  // here: until it is, an answer's words wait for it, and are never shown first as the
  // marks they were written in (message.tsx). Not before the page knows whose
  // session it has, nor before the list of conversations has been read, or couldn't
  // be, and the frame that shows it has been painted: the first paint, the request for
  // the session and the list's rows don't wait behind it. Its code is run as it
  // arrives, one task of some 115 ms at a quarter of the CPU's speed, which came
  // before the list's rows were painted (ADR 0016, revision of 2026-11-22). Whatever
  // needs it sooner asks for it at once itself: a question being written (chat.tsx),
  // an answer or a stored conversation on the page (`useRenderer`).
  const listRead = list.items !== null || list.error !== null;
  useEffect(() => {
    if (!known || !listRead) {
      return;
    }
    return afterPaint(fetchRenderer);
  }, [known, listRead]);

  // In a wide window the list stands beside the chat, unless it was put away. In a
  // narrow one it lies over the chat while it is wanted, and is away otherwise. Whether it
  // was put away is about the room in one window: a press in another tab, whose window may
  // be another, doesn't take the list from this one.
  const wide = useMedia(WIDE, true);
  const [putAway, setPutAway] = useStoredSwitch(LIST_HIDDEN_KEY, {
    followed: false,
  });
  const [over, setOver] = useState(false);
  const listShown = wide ? !putAway : over;
  const listButton = useRef<HTMLButtonElement>(null);
  // What the list stands in, while one is on the page: asked by a delete that is done only
  // now, as `onPage` is, below. The list it was pressed in may have been put away since, and
  // another one brought back.
  const listPlace = useRef<HTMLElement>(null);

  // Escape puts away the list that lies over the chat, wherever the keyboard is, on nothing
  // too, as after a press on words in the list. So the key is heard on the window: one that
  // is pressed with the keyboard on nothing goes to the page's body and up, past no element
  // of the page's own. Whatever has a use of its own for the key keeps it to itself by
  // stopping it: a title being typed, a question before deleting, a menu. React hears every
  // key on the document, in a browser, so that what is stopped there never comes here; on
  // the document itself it would.
  const overChat = over && !wide;
  useEffect(() => {
    if (!overChat) {
      return;
    }
    const putAwayByKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOver(false);
        listButton.current?.focus();
      }
    };
    window.addEventListener("keydown", putAwayByKey);
    return () => {
      window.removeEventListener("keydown", putAwayByKey);
    };
  }, [overChat]);

  // The mark on the page's root element says what the switch says, from the page's
  // start on: the script at the start of the body set it before the first paint
  // (lib/frame.ts), and the list's place, decided by it, is shown again after a
  // log-out, with no page loaded in between.
  //
  // Before the browser paints, here and below: when React can't take the page over as
  // the server sent it, it draws the page anew and takes every attribute off the
  // root, both marks with them. Put back only after the paint, a frame showed the
  // list's place to someone who had put it away, and the system's scheme to someone
  // who had chosen the other (ADR 0015, revision "the reader chooses light or dark").
  useLayoutEffect(() => {
    markListAway(putAway);
  }, [putAway]);

  // Light or dark, as chosen in another window of this browser, or while the browser
  // kept this page away: followed for as long as the app is on the page, whatever is
  // on it, also with the list and its choice put away (lib/scheme.ts). The mark of the
  // scheme isn't kept like the list's above: it changes only where the choice does,
  // and once here, where it has come apart from what the browser remembers.
  useLayoutEffect(() => followChoicesMadeElsewhere(), []);

  // Where the reader left each conversation is kept for whoever has the session, in the
  // tab too, and so is what its box held: when the session changes hands, the last one's
  // places and drafts go at once, and not when a conversation next asks for one
  // (lib/chat/places.ts, lib/chat/drafts.ts).
  const { holder } = session;
  useEffect(() => {
    holdPlacesFor(holder);
    holdDraftsFor(holder);
  }, [holder]);

  const onExists = useCallback(() => {
    go(conversationPath(id), { replace: true });
  }, [id]);

  // A press on a found row leads to `message` of `conversation`. The press has changed the
  // address by now, unless that named the conversation already, and the page draws both
  // changes at once: so the conversation is read once for a press.
  const onSought = useCallback((conversation: string, message: string) => {
    setSought({ conversation, message, press: newId() });
  }, []);

  // Where the keyboard goes after a button of a notice that stands in the place of
  // what the page shows, and goes with it, and after a link in there that leads to another
  // place: what stands there is replaced whole, by a status, by the notice again, or by
  // the page, and `main` is the one element that is there through all of it. Put there at
  // the press, not left to the button's going.
  // `main` can take the keyboard only while it has it from here (`keyboardTo`): one
  // that always could would take it at every press on what is in it.
  const main = useRef<HTMLElement>(null);
  const keyboardToMain = useCallback(() => {
    if (main.current !== null) {
      keyboardTo(main.current);
    }
  }, []);

  // Moves no keyboard: "New chat", which keeps it, and a conversation deleted from the
  // list call it too, and the list puts the keyboard on a row right after, or on `main`
  // where the list went with it.
  function startNew({ replace = false } = {}) {
    setFresh(newId());
    setOver(false);
    go("/", { replace });
  }

  // The conversation that is on the page, as it was last drawn, for a delete that is done
  // only now: its reader may have gone to another one since "Delete" was pressed, and the
  // list may have been put away since, which then knows nothing of that.
  const onPage = useRef<string | null>(null);
  // And the place that is on the page, for a sign-up or a login that is answered only now.
  const placeNow = useRef(place.kind);
  useLayoutEffect(() => {
    onPage.current = place.kind === "chat" ? id : null;
    placeNow.current = place.kind;
  });

  // A session that has ended can't be had back: a guest's is gone with the guest, and
  // an account's needs its password again. A new session starts as a guest, with a
  // new conversation, and nothing of the one before. Whatever ends the session goes
  // with what stood on the page.
  function startOver() {
    session.startOver();
    startNew({ replace: true });
    keyboardToMain();
  }

  // After signing up or logging in: back to where the page was left. A guest's
  // conversations went with them, so the one that was on the page is still theirs; and
  // whoever came to the inbox with a session that had run out is where they were going. The
  // form goes, and what the keyboard was on with it: where the form is still on the page.
  // Whoever left it while the server was asked, and writes elsewhere by now, keeps the
  // keyboard there.
  function enter(as: Me) {
    const atForm =
      placeNow.current === "login" || placeNow.current === "signup";
    session.become(as);
    go(leftAt ?? "/", { replace: true });
    if (atForm) {
      keyboardToMain();
    }
  }

  return (
    <div
      className="flex h-dvh flex-col"
      onKeyDownCapture={(event) => {
        // The repeat of an Enter that is held down presses nothing, anywhere on the page:
        // heard here before whatever it came to, it is not carried out by the browser,
        // so that no press comes of it. Held down on Send, its repeats stopped the answer
        // it had just asked for; on the button for older conversations they followed the
        // row the keyboard was put on. It travels on all the same: what does something of
        // its own at a key, as a passage's number in an answer, hears each repeat still.
        if (repeatsAPress(event.nativeEvent)) {
          event.preventDefault();
        }
      }}
    >
      {/* The header's two buttons are there from the first paint, so that nothing
          moves when the session arrives. Until then they keep their places, unseen
          and out of reach, and carry nothing that depends on what only the browser
          knows. The remembered switch is read at the browser's first render, and
          React doesn't repair an attribute that differs from what the server sent;
          the window's width is read right after, and would change them in front of
          the reader. One row, which folds where the window has no room for it, as at
          320 px with large letters: the group at the right then stands under the
          others, at the right still, and the page never scrolls sideways for it. */}
      <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-3 py-2">
        <button
          ref={listButton}
          type="button"
          disabled={!known}
          aria-hidden={known ? undefined : true}
          onClick={() => {
            if (wide) {
              setPutAway(!putAway);
            } else {
              setOver(!over);
            }
          }}
          aria-expanded={known ? listShown : undefined}
          aria-label="Conversations"
          title={
            known
              ? listShown
                ? "Hide the conversations"
                : "Show the conversations"
              : undefined
          }
          className={`${HEADER_BUTTON} ${known ? "" : "invisible"}`}
        >
          <PanelIcon />
        </button>
        <h1 className="text-lg font-semibold tracking-tight">Actio</h1>
        <div className="ml-auto flex items-center gap-2">
          <Who
            me={me}
            // Someone whose guest session couldn't be started may have an account.
            canLogIn={session.error !== null}
            at={place.kind}
            onFollow={() => {
              setOver(false);
            }}
            keyboardToMain={keyboardToMain}
          />
          <button
            type="button"
            disabled={!known}
            aria-hidden={known ? undefined : true}
            onClick={() => {
              startNew();
            }}
            className={`${HEADER_BUTTON} ${known ? "" : "invisible"}`}
          >
            <PlusIcon />
            New chat
          </button>
        </div>
      </header>
      <div className="relative flex min-h-0 flex-1">
        {me === undefined ? (
          // The list's place, for as long as nobody has a session: in a wide window,
          // unless the list was put away. CSS decides both, and the mark on the
          // page's root element (lib/frame.ts): the server can't know either. Not an
          // `aside`, which would be announced with nothing in it.
          <div
            aria-hidden
            className={`hidden md:block list-away:hidden ${LIST_PLACE}`}
          />
        ) : (
          <>
            {listShown && !wide && (
              // Over a narrow window's chat, the rest of the screen closes the list.
              // It lies over all of the chat, the menu of models included, which may
              // be open while the keyboard is in it, and a menu of the markdown
              // library's: whatever layer they are on is `main`'s own (`isolate`,
              // below), and none of them ties with this one or with the list.
              <button
                type="button"
                aria-label="Close the conversations"
                tabIndex={-1}
                onClick={() => {
                  setOver(false);
                }}
                className="absolute inset-0 z-20 cursor-default bg-black/40"
              />
            )}
            {listShown && (
              <aside
                ref={listPlace}
                className={`flex flex-col ${LIST_PLACE} ${
                  wide
                    ? ""
                    : "absolute inset-y-0 left-0 z-30 max-w-[85%] shadow-xl"
                }`}
              >
                <Sidebar
                  list={list}
                  search={search}
                  usage={usage}
                  current={inAddress}
                  at={place.kind}
                  // Over the chat it was just asked for: the keyboard goes there.
                  takesFocus={!wide}
                  guest={me.is_guest}
                  onChosen={() => {
                    setOver(false);
                    if (!wide) {
                      // The list goes, and the link the keyboard is on with it. Beside
                      // the chat the link stays, and keeps it.
                      keyboardToMain();
                    }
                  }}
                  onSought={onSought}
                  onDeleted={(conversation) => {
                    // What its box held goes with it: said before it leaves the page, if
                    // it is the one there, so that what its box holds then isn't kept.
                    letDraftGo(holder, conversation);
                    if (conversation === onPage.current) {
                      // Nothing is left to show, or to go back to.
                      startNew({ replace: true });
                    }
                  }}
                  onKeyboardLost={() => {
                    // On `main` only where no list is on the page. One that was brought back
                    // while the server was asked lies over a narrow window's chat, and the
                    // keyboard would go on under it.
                    if (listPlace.current === null) {
                      keyboardToMain();
                    }
                  }}
                />
              </aside>
            )}
          </>
        )}
        {/* It takes the keyboard only while the page has put it there, and has no
            `tabindex` of its own: `keyboardTo` gives it one and takes it away again,
            and React, which owns no such attribute here, leaves it as that left it.
            Its outline, inside its edge, which what is around it would cut off, shows
            where the browser says that the keyboard is to be shown.

            A stacking context of its own (`isolate`): the layers inside it, those of a
            library's menus among them, are told apart in here alone. The menu of a
            table in an answer is on the shade's own layer, and later in the document,
            so it stood over the shade that the list lays over a narrow window's chat. */}
        <main
          ref={main}
          className="isolate flex min-w-0 flex-1 flex-col focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
        >
          {place.kind === "inbox" ? (
            <Inbox
              session={session}
              chat={place.chat}
              onStartOver={startOver}
              keyboardToMain={keyboardToMain}
            />
          ) : place.kind !== "chat" && place.kind !== "instructions" ? (
            <SessionPlace
              place={place.kind}
              session={session}
              hasConversations={(list.items?.length ?? 0) > 0}
              onEntered={enter}
              onLoggedOut={startOver}
              keyboardToMain={keyboardToMain}
            />
          ) : me === undefined ? (
            <SessionStatus session={session} keyboardToMain={keyboardToMain} />
          ) : place.kind === "instructions" ? (
            // One session's: nothing typed in it outlives the session.
            <Instructions
              key={session.holder}
              holder={session.holder}
              guest={me.is_guest}
              onSessionEnded={startOver}
              keyboardToMain={keyboardToMain}
            />
          ) : (
            <Current
              id={id}
              // A conversation this page started, and still shows, is already on it:
              // nothing to load.
              load={inAddress !== null && inAddress !== fresh}
              sought={sought}
              holder={session.holder}
              usage={usage}
              onExists={onExists}
              onActivity={onActivity}
              onStartNew={startNew}
              onStartOver={startOver}
              keyboardToMain={keyboardToMain}
            />
          )}
        </main>
      </div>
    </div>
  );
}

/** Whose session it is, in the header: where a guest logs in or signs up, and where
 * an account sees to itself. */
function Who({
  me,
  canLogIn,
  at,
  onFollow,
  keyboardToMain,
}: {
  me: Me | undefined;
  /** Whether to offer logging in although nobody has a session. */
  canLogIn: boolean;
  /** The place on the page: no link leads to where one already is. */
  at: Place["kind"];
  /** Called when a link has taken the page somewhere else. */
  onFollow: () => void;
  /** Put the keyboard on the page's `main`: where it goes from a link to a form, which goes
   * with its own press. An account's link stays, and keeps it. */
  keyboardToMain: () => void;
}) {
  function toForm() {
    onFollow();
    keyboardToMain();
  }
  if (me === undefined) {
    return canLogIn && at !== "login" ? (
      <InAppLink href={LOGIN} onFollow={toForm} className={HEADER_BUTTON}>
        Log in
      </InAppLink>
    ) : null;
  }
  if (me.is_guest) {
    return (
      <>
        {at !== "signup" && (
          <InAppLink
            href={SIGNUP}
            onFollow={toForm}
            // In a narrow window it gives way: the list and the login form lead to it.
            className={`max-sm:hidden ${HEADER_BUTTON}`}
          >
            Sign up
          </InAppLink>
        )}
        {at !== "login" && (
          <InAppLink href={LOGIN} onFollow={toForm} className={HEADER_BUTTON}>
            Log in
          </InAppLink>
        )}
      </>
    );
  }
  return (
    <InAppLink
      href={ACCOUNT}
      onFollow={onFollow}
      aria-label={`Account: ${me.email ?? ""}`}
      title="Your account"
      className={HEADER_BUTTON}
    >
      <PersonIcon />
      <span className="max-w-48 truncate max-sm:hidden">{me.email}</span>
    </InAppLink>
  );
}

/** The conversation that is shown, once there is a session to ask the API with. */
function Current({
  id,
  load,
  sought,
  holder,
  usage,
  onExists,
  onActivity,
  onStartNew,
  onStartOver,
  keyboardToMain,
}: {
  id: string;
  load: boolean;
  /** What a press on a found row opened it for, if one did: then it is one to load. */
  sought: Sought | null;
  /** What the session's data is held under (`Session.holder`). */
  holder: string | null;
  usage: UsageLimits;
  onExists: () => void;
  onActivity: () => void;
  onStartNew: () => void;
  onStartOver: () => void;
  /** Put the keyboard on the page's `main`. */
  keyboardToMain: () => void;
}) {
  // The reader's choice of the model that answers: this browser's, one for every
  // conversation, and so held here, above each (ADR 0032).
  const [chosen, choose] = useChosen();
  const { list: models, readAgain } = useModels(holder, usage.standIn, chosen);
  const { model: answers, named } = answering(models, usage.standIn, chosen);
  // The documents, read once with the session, here above every conversation, as the
  // models are: what a file attached to a question is held to, and looked at again by.
  const documents = useDocuments(holder);
  // The model that answers is loaded at its server ahead of the first question, once
  // the page knows it and it is ready: also when it becomes ready, and when another
  // model answers. Nothing on the page waits for it, or says so (ADR 0026). By its id
  // and its status, and not by the list's object for it: a read of the list brings a
  // new one whenever anything in the list changed, as the wait of a model at its
  // provider's limit does at every read, and none of that is a reason to ask again. Nor
  // while a usage limit keeps a question to it from being sent, and again once none does:
  // by whether one does, and not by the limit's own object.
  const answersId = answers?.id ?? null;
  const answersStatus = answers?.status ?? null;
  const atLimit = limitBlocks(usage.reached, answersId);
  useEffect(() => {
    warmUp(
      holder,
      answersId === null || answersStatus === null
        ? null
        : { id: answersId, status: answersStatus },
      atLimit,
    );
  }, [holder, answersId, answersStatus, atLimit]);
  // Made here, whole, and placed by the conversation: what the picker does on its own
  // never draws the conversation again, and the conversation's renders, one for each
  // piece of an answer, leave the picker alone (`ModelPicker`). With one model on offer
  // there is nothing to choose, and no picker.
  const picker =
    models !== null && models.models.length > 1 && answers !== null ? (
      <ModelPicker
        models={models.models}
        answering={answers}
        onChoose={(model) => {
          choose(model);
          // The reader's newest decision counts: a model that stood in at a usage
          // limit answers no longer, and the limit stays. So for a choice made here
          // alone: one that is heard from another tab is as one read at the page's load,
          // and the model that stands in goes on answering before it.
          if (usage.standIn !== null) {
            usage.endStandIn();
          }
        }}
        onOpen={readAgain}
      />
    ) : null;
  const chat = {
    id,
    holder,
    model: answers,
    named,
    picker,
    models: models?.models ?? null,
    // A question refused because its model can't answer has them read again.
    readModels: readAgain,
    // The models that cost nothing, as far as this installation still offers them.
    offers: (usage.reached?.free ?? []).flatMap(
      (free) => models?.models.find((model) => model.id === free) ?? [],
    ),
    usage,
    documents,
    onExists,
    onActivity,
    onStartOver,
  };
  // Keyed by the id: a conversation that is opened again is loaded again, and never
  // shown as it was the last time it was on the page. And by the press on a found row that
  // opened it, where one did: that press opens it again where it is on the page already.
  return load ? (
    <StoredChat
      key={sought?.press ?? id}
      {...chat}
      found={sought?.message ?? null}
      onStartNew={onStartNew}
      keyboardToMain={keyboardToMain}
    />
  ) : (
    <Chat key={id} {...chat} stored={null} found={null} />
  );
}

/** A conversation the API has: loaded first, then shown. */
function StoredChat({
  id,
  found,
  holder,
  model,
  named,
  picker,
  models,
  readModels,
  offers,
  usage,
  documents,
  onExists,
  onActivity,
  onStartNew,
  onStartOver,
  keyboardToMain,
}: {
  id: string;
  /** The message that was found, by its id, if a found row was pressed for one: the same
   * for as long as this is on the page. */
  found: string | null;
  holder: string | null;
  model: Model | null;
  named: string | null;
  picker: ReactElement | null;
  models: readonly Model[] | null;
  readModels: () => void;
  offers: Model[];
  usage: UsageLimits;
  documents: Documents;
  onExists: () => void;
  onActivity: () => void;
  onStartNew: () => void;
  onStartOver: () => void;
  keyboardToMain: () => void;
}) {
  const loaded = useStored(id, found);
  // Its answers wait for the code that shows them as markdown, which is on its way by
  // now. Shown as written first, they would be swapped for markdown a moment later, and
  // the page would jump. But not for long: once the page's wait for that code is over,
  // which began when the conversation was read unless something else on the page began
  // it before, they are shown as written.
  const held = useWaitsForRenderer(loaded.state === "ready");

  if (loaded.state === "loading" || held) {
    return (
      <p
        className="px-4 py-10 text-center text-sm text-muted-foreground"
        role="status"
      >
        Loading the conversation…
      </p>
    );
  }
  if (loaded.state === "failed") {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 py-10">
        {/* Each button goes with its notice, which the page, or the conversation's
            loading, replaces. */}
        <Notice
          tone="warning"
          actions={
            loaded.missing ? (
              <NoticeButton
                onClick={() => {
                  onStartNew();
                  keyboardToMain();
                }}
              >
                Start a new chat
              </NoticeButton>
            ) : (
              <NoticeButton
                onClick={() => {
                  loaded.retry();
                  keyboardToMain();
                }}
              >
                Try again
              </NoticeButton>
            )
          }
        >
          {loaded.missing
            ? "This conversation doesn’t exist, or belongs to another session."
            : explain(loaded.error)}
        </Notice>
      </div>
    );
  }
  return (
    <Chat
      id={id}
      stored={loaded.conversation}
      found={found}
      holder={holder}
      model={model}
      named={named}
      picker={picker}
      models={models}
      readModels={readModels}
      offers={offers}
      usage={usage}
      documents={documents}
      onExists={onExists}
      onActivity={onActivity}
      onStartOver={onStartOver}
    />
  );
}

type Stored =
  | { state: "loading" }
  | { state: "ready"; conversation: Conversation }
  | { state: "failed"; missing: boolean; error: unknown; retry: () => void };

/** The conversation `id` as the API has it now, for its message `found` where one was found.
 *
 * It is read first, and the branch that `found` is on is asked for only where the one that
 * is shown doesn't hold it. Asked for a message that it holds, the server would follow the
 * newest version at each fork below that message, over one that the reader chose there.
 * Where the server has no such message any more, the conversation is read once more, and is
 * what that says: no message is deleted alone, so all of it was, between the two.
 *
 * `wanted` says whether anybody still waits for it. Where nobody does, since the reader went
 * elsewhere, no branch is asked for: the server would keep it as the one shown. */
async function readFor(
  id: string,
  found: string | null,
  wanted: () => boolean,
): Promise<Conversation> {
  const conversation = await getConversation(id);
  if (
    found === null ||
    !wanted() ||
    conversation.messages.some((message) => message.id === found)
  ) {
    return conversation;
  }
  try {
    return await showBranch(id, found);
  } catch (error) {
    if (error instanceof ApiProblem && error.status === 404) {
      return getConversation(id);
    }
    throw error;
  }
}

/** The conversation `id` as the API has it now, for its message `found` where one was found
 * (`readFor`). It is asked for once, when the component that uses this appears, and again
 * for each `retry`. */
function useStored(id: string, found: string | null): Stored {
  const [result, setResult] = useState<{
    attempt: number;
    conversation?: Conversation;
    error?: unknown;
  } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    readFor(id, found, () => current).then(
      (conversation) => {
        if (current) {
          setResult({ attempt, conversation });
        }
      },
      (error: unknown) => {
        if (current) {
          setResult({ attempt, error });
        }
      },
    );
    return () => {
      current = false;
    };
  }, [id, found, attempt]);

  if (result?.attempt !== attempt) {
    return { state: "loading" }; // nothing yet, or what is held is an earlier try's
  }
  if (result.conversation !== undefined) {
    return { state: "ready", conversation: result.conversation };
  }
  return {
    state: "failed",
    missing: result.error instanceof ApiProblem && result.error.status === 404,
    error: result.error,
    retry: () => {
      setAttempt(attempt + 1);
    },
  };
}

/** The models on offer, with whether each can answer right now (`list`), nothing until
 * the API has said, and a way to read them again, which nothing waits for. Asked again
 * and again while the one that answers can't, whichever answers: the one that stands
 * in at a usage limit (`standIn`), the reader's choice (`chosen`), or the default. And as
 * it is read, a choice that it no longer has is forgotten.
 *
 * Held under the session it was read in, like everything read from the API: a new
 * session reads it anew, instead of looking where the last one's answer was. */
function useModels(
  holder: string | null,
  standIn: string | null,
  chosen: string | null,
): { list: ModelList | null; readAgain: () => void } {
  const { data, mutate } = useSWR(
    holder === null ? null : (["models", holder] as const),
    listModels,
    {
      refreshInterval: (latest: ModelList | undefined) =>
        latest !== undefined &&
        answering(latest, standIn, chosen).model?.status !== "ready"
          ? UNREADY_POLL_MS
          : 0,
      // Of every read that was answered, one that says what the last one said too, and
      // right before the page is given the list: both are drawn at once.
      onSuccess: forgetUnlessOffered,
    },
  );
  // One at a time. Asked while a read is on its way, SWR begins another and drops the
  // answer of the first: where the list takes longer than the 5 s between two reads of an
  // open menu, none would ever arrive, and the menu's rows, and the notice of a model that
  // isn't ready, would stand still for as long as it is open.
  const reading = useRef(false);
  const readAgain = useCallback(() => {
    if (reading.current) {
      return;
    }
    reading.current = true;
    const over = () => {
      reading.current = false;
    };
    void mutate().then(over, over);
  }, [mutate]);
  return { list: data ?? null, readAgain };
}
