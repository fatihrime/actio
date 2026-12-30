# 0095. A question not yet sent is kept with its conversation

- **Status:** accepted
- **Date:** 2026-12-29

## Context

Words typed into the box and not sent were lost whenever their conversation left the page: a new chat left for a stored conversation and come back to, a stored conversation left for another one, a look at the account's place, a reload. The box is an element of its conversation ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)), drawn anew each time, and nothing kept what it held.

Since [ADR 0093](0093-an-answered-question-is-edited-in-the-box.md) more is lost than words. The box may hold the edit of a question, and what it held before that for "Cancel"; and since [ADR 0094](0094-the-files-a-question-brings-again-are-rows-of-its-box.md) what was taken off an earlier question's files.

This record is the first step of the rest of Phase 3. The files of the box's own ([ADR 0061](0061-files-are-attached-to-a-question-in-its-box.md)) are the next one's: they are deleted when their conversation leaves the page, as before.

Below, **a draft** is what is kept of one conversation's box, and **the new chat** is a conversation the server doesn't have yet.

What the choice had to fit:

- **The box's text is the browser's own,** and no draw of the page writes it (ADR 0015, revision "the box's text is the browser's own, and no draw writes it"). The page may not have heard of all that it holds.
- **The new chat has no lasting id:** the page gives it another one each time it comes onto the page.
- **What is held for a session is dropped when that session ends** ([ADR 0019](0019-accounts-in-the-one-screen.md)).
- **A conversation opens where its reader left it,** or at its end, before the browser first paints it (ADR 0015, revision "a conversation opens where its reader left it"), and the box takes its height from the window: a box that grows after that moves what is read, or hides the end.
- **The places are kept already,** in the page's memory and in the tab's `sessionStorage` (ADR 0015, revision "fewer messages at once, the end without a wait, the place kept over a reload"): how that is done, and how little of it is believed, was settled there.
- **One person maintains it, on a budget of nothing:** no new dependency, and nothing in the API changes.

## Options considered

1. **Where a draft is kept:**
    1. **In the page's memory alone.**
        - Con: gone at a reload.
    2. **In the page's memory, and in the tab's `sessionStorage`** (chosen).
        - Pro: there after a reload, and gone with the tab.
        - Con: another tab, window or device has none of it.
    3. **In `localStorage`.**
        - Con: every tab of the browser shares it, so two tabs write over each other's words, and the words outlive the tab.
    4. **At the server,** in a table, through a route written at every pause.
        - Pro: it would reach another device.
        - Con: a feature of its own.
2. **When the box is read:**
    1. **At every change the page hears of.**
        - Con: it misses what the page hasn't heard of.
    2. **From its element, as the conversation leaves the page, and as the page is left or hidden** (chosen).
        - Pro: what the box holds is what is kept, and a key costs nothing.
3. **The new chat:**
    1. **No draft,** since its id is another one each time.
        - Con: a first question is where words are lost most easily.
    2. **One draft, under a name of its own** (chosen).
        - Con: "New chat" no longer empties the box.
4. **An edit under way:**
    1. **Let go,** the box given back what it held before.
        - Con: the edit's words are lost, which may be long.
    2. **Kept as it is, with what was taken off the question's files** (chosen). A file taken off that came along again unseen would be sent.
5. **A session that changes hands:**
    1. **Kept through a login,** as the same person's.
        - Con: everything else that is held for a session goes with it (ADR 0019), and a login may be another person's.
    2. **Let go, with everything else of the session** (chosen).
        - Con: a guest who writes a question, signs up and comes back finds the box empty, as before.
6. **When the tab's copy is written:**
    1. **When the page is left** (`pagehide`), as the places are.
        - Con: a phone's browser ends a tab in the background, and tells it of nothing.
    2. **Then, and when the page is hidden** (chosen).

## Decision

**What the box of a conversation holds when the conversation leaves the page is kept, and is in the box again from the first draw when the conversation is next there: its words, the edit under way, and what was taken off an earlier question's files. For one session, in the page's memory; and for the tab, so that it is there after a reload.**

- **A module of its own keeps the drafts** (`apps/web/lib/chat/drafts.ts`), beside the places': under `Session.holder`, for the 100 conversations most recently left, the one left longest ago let go first. `ChatApp` says whose they are whenever the session changes hands (`holdDraftsFor`): the last session's go at once, from the tab too. Whatever asks for another session's, or keeps something for one late, gets nothing and changes nothing.
- **A draft is the box as it is:** its words as the element holds them, untrimmed; the edit, with what "Cancel" puts back; and what was taken off. A box that holds blank space at the most, with no edit under way and nothing taken off, leaves none, and lets go of the one before.
- **Which draft is a conversation's** goes by what the page knows. One that the server has: the draft under its id. One that it doesn't have yet, as far as the page knows: the new chat's, one draft, whatever id the page gave that chat. So words typed in a new chat are there in the next one, also after "New chat" pressed in the new chat itself; and a conversation that began on this page has its own once its first answer has begun, by which the page knows that the server has it, and from then on: also while another answer to its question is asked for, or the question's edit is sent, and no answer is on the page.
- **A draft is in one place at a time.** Put into the box it is kept no longer (`takeDraft`), until its conversation leaves again. So a question that was sent is in no box afterwards.
- **It is there from the first draw.** `Chat` reads the draft as its state begins (`draftLeft`), so that Send, the edit's line, the pressed button and the files' rows are drawn with it, and the words go into the box in the commit of that draw, through the one function that writes it (`writeBox`), a fifth place. That is before the reader is put at their place, or at the end: the box has its height by then. "New chat" pressed in a new chat has the next one drawn before the one there has left, so the draft is read then from the box that is still on the page.
- **An edit whose question the conversation no longer shows is over** as the page is drawn, by the rule that ends one today (ADR 0093): the box's words are a new question's.
- **Nothing is done for it but that:** the keyboard is put nowhere, nothing more is said to a screen reader than the box's lines say as it is drawn, and nothing is asked of the server.
- **Kept as the conversation leaves the page,** whatever takes it off it, in the cleanup of a layout effect, while the box is there still (`boxOnPage`).
- **The tab's copy** (`actio.drafts`): the account whose they are and the drafts, the one left longest ago first. Written when the page is left and when it is hidden, never at a key, with what the box on the page holds at that moment, for which the module asks the conversation there. Read once, and again when the page comes back from the browser's back/forward cache, for the same account only, and believed only where it is to the letter what the module writes. Where the browser refuses to write it, as when its storage is full, the copy that was there is removed: an older draft must not come back in the place of a newer one. A page that comes back from the browser's cache after such a write asks for no copy, and keeps the drafts it has: none in the tab is its own.
- **A conversation deleted from the list takes its draft with it** (`letDraftGo`). Where it is on the page, it leaves only after its delete was answered: what its box holds then isn't kept.

## Consequences

- **Easier:**
    - a reader can look something up in another conversation, or in the account's place, and go on writing;
    - a reload, or a browser that ends the tab in the background, loses no words.
- **Harder:**
    - "New chat" is no way to empty the box any longer: the words are taken out by hand;
    - what the box holds beyond its words has to be put into the draft with them, and into what the tab's copy is believed by, or it is lost while the words come back.

### What it leaves

- **the files of the box's own go when their conversation leaves the page,** so a draft comes back without them, until the next step;
- **another tab, window or device has none of it,** and two tabs on one conversation each keep their own. But for a tab that the browser makes from this one, as when a tab is duplicated: it begins with a copy of this tab's storage, and so with the drafts as this one last wrote them;
- **a login or a sign-up lets every draft go,** as it does everything held for the session before;
- **a question that didn't arrive while its conversation was away is lost,** as before;
- **words typed under a conversation's first question before its answer has begun are the new chat's:** the page doesn't know by then that the server has the conversation;
- **the draft of a conversation that was deleted elsewhere, or that can no longer be read,** stays until 100 newer ones are kept or the session ends, and is shown to nobody;
- **words lie in the tab's storage** until the tab is closed or this page's session changes hands. A session that is ended in another tab leaves them there, shown to nobody, until this tab's page starts a new session or is loaded again;
- **a copy that the browser refuses for its size keeps nothing over a reload;**
- **a tab that ends without being left or hidden, as in a crash,** has the copy of the last time it was, which may hold words that were sent since;
- **a page that comes back from the browser's cache keeps what its box holds,** and lets go of a newer draft of that same conversation, which a later page of the tab had written;
- **the list of conversations doesn't say which have a draft;**
- **a draft sent at once after a reload may wait a moment for the code that draws its answer,** which is asked for at a change in the box, and otherwise once the list of conversations is there;
- **the box grows by its draft,** so less of the conversation is in the window than when the box is empty.

### How to reverse it

In the page: take out `apps/web/lib/chat/drafts.ts` with its test, its `Edit` going back into `components/chat/chat.tsx`; there, the state `draft`, by which `written`, `edit` and `off` begin, the ref `drafted` with what fills it, and the layout effect that puts the draft into the box and has it kept; in `chat-app.tsx`, `holdDraftsFor` and `letDraftGo`. Then `components/chat/draft.test.tsx` and `e2e/draft.spec.ts`, the last rule of `conventions/web/conversation.md` with its opening words, what the rule of the box says of the fifth place, the row of the known limitations that says that the words stay, the one on what was taken off and the countdown's, which says that the refused question is in the box again, `lib/chat/drafts.ts` in the web app's row of `conventions/layout.md`, and the revisions of ADR 0015, ADR 0021, ADR 0093 and ADR 0094 that point here. Nothing stored at the server changes. A tab's copy left behind goes with the tab.

## Measured

On 2026-12-29, on the development machine (an M1 Pro), in Playwright's Chromium, Firefox and WebKit, in a window of 1280 by 800.

- **Before, on a stack at `v0.6.0` with the shipped local model:** words typed in a new chat and in a stored conversation, and then looked for after "New chat", after Back and Forward, after a reload at the new chat, and at the stored conversation loaded at its address and loaded again. The box was empty in all six looks.
- **The look, on the end-to-end stack with this record's build, in the three engines:** 231 observations, 77 an engine, none unexpected.
    - The new chat's words and a stored conversation's were each in their own box after the other had been on the page: by "New chat", by Back and Forward, after the login form and Back, after "New chat" pressed in the new chat itself, and after a reload at either. Sent, they were in no box afterwards, nor after a reload.
    - An edit under way, with one of its question's two files taken off and words in the box from before it: after a new chat and back, after a reload and after Back, the box had the edit's words, its line, the pressed button and the one row, the form as high as when it was left (194 px in Chromium and WebKit, 190 in Firefox), and nothing was deleted. "Cancel" gave back the words from before the edit, and "Edit" again both files. Sent, its request named the one file and followed what the edited question had followed.
    - Read at each frame from the moment a conversation's box came onto the page, in the twelve times the look read so: the box held its draft, Send could be pressed and, for the edit, its line was shown, from the first frame on.
    - A guest's words were gone after a sign-up, and an account's after a log-out, from the box and from the tab's storage. A conversation deleted while it was on the page with words in its box left none of them in the tab's copy.
    - The page hidden, by the event dispatched by hand: the tab's copy had the box as it stood.
    - A tab opened from this one by the page's own script began with an empty box where this one had never written its copy, and with this one's words where it had: the browser copies a tab's storage into the tab it makes from it, in the three engines.
    - Another document in the same tab and Back: the words were in the box. The three engines loaded the page again there, so the back/forward cache itself was not looked at.
- **A long conversation opened at its reader's place, with and without a draft:** 600 messages, left some screens above its end, a short conversation opened, and the long one opened again from the list, twice each way an engine, with the load at 5.7 to 7.1. With a draft of eight lines the box was 204 px high where the empty one is 36. In all twelve tries the same message stood at the window's top, at the same place to the pixel, and the box was as high as when it was left, from its first frame. From the press to two frames after the conversation was shown: 115 to 223 ms with the draft, 117 to 222 ms without; no frame longer than 34 ms either way, 17 in Chromium, and no long task.
- **Mistakes planted in a scratch copy of the tree, each run against the module's tests and the page's:** 47, of which 47 failed a test. In a first run 43 of 44 did. The one that failed nothing was the copy left in the tab after a write that the browser refused: in the module's tests the pages of the tests before were listening still, and one of them removed the copy before the page under test could leave it. Each page of that file's tests now ends the listening of the one before it, as a browser does, and the mistake fails its test.
- **Not measured:** a real back/forward cache; a page really hidden, behind another tab or by a phone's browser; a tab the browser duplicates, for which a tab opened by script stands here; a screen reader, at an edit that comes back with its files' rows; a phone.

## Revisions

### 2026-12-29: the files of the box's own are kept with the draft

The first item under "What it leaves", that the files of the box's own go when their conversation leaves the page, is ended. Since [ADR 0096](0096-the-files-of-a-question-not-yet-sent-are-kept-with-it-while-the-page-lives.md) a draft holds them as a fourth thing beside the words, the edit and what was taken off, for as long as the page lives, and a box that holds a file leaves a draft whatever else it holds.

- **The tab's copy** has a fourth member for each draft too, `files`, the names of its files and nothing else of them, and is believed only with it: a copy as this record's build wrote it is as if there were none. After a reload each name is a row that says that the file is no longer attached.
- **A page that comes back from the browser's back/forward cache** reads the copy again only where that is another one than it wrote itself: to the letter the same, its drafts stay as it has them, with their files.
- **"Nothing is asked of the server"** for a draft holds but for one reading of the account's documents, where files of its came back.
- **A draft that is let go** takes its files with it, which the page deletes, but where the session changes hands.

### 2026-12-30: a wait that is counted down is kept with the draft

A fifth thing is kept in a draft: the wait that the page counts down above the box as the conversation leaves, where the question in it was refused for now or was one of too many in a short time ([ADR 0021](0021-usage-limits-in-the-page.md), revision "a refusal comes with the question back in the box, too many messages are counted down, and a countdown is kept with its question"). It is the model that was refused, by its id, or none, and the moment the wait is over, by this browser's clock.

- **It makes no draft by itself:** a box that holds nothing leaves none, and the wait goes with it. It is about the question in the box.
- **It is there from the first draw,** as the rest of the draft is, for what is left of it by then.
- **The tab's copy** has a member more for each draft, `wait`, and is believed only with it: a copy as an earlier build wrote it is as if there were none, once, and with it the words it held. Of a wait its form alone is asked there, a model's id or none and a number.
- **A wait that is over when its draft is asked for is left out,** and so is one that is over more than a day ahead: the longest the API says is a day, by a provider's budget and by an account's pace alike. The browser's clock may have been set back since, and the notice would stand for as long as it was. The rest of the draft is there all the same: neither says that something else than this page wrote the copy, and the question is worth keeping.
