# 0072. The page has a switch for the chat's tools

- **Status:** accepted
- **Date:** 2026-12-15

## Context

A turn whose request asks for the chat's tools offers them to each model of its chain that can call them, and runs the calls its model makes ([ADR 0068](0068-a-turns-model-may-call-the-chats-tools-which-actio-runs.md)): `current_time`, `read_page` ([ADR 0069](0069-the-chats-tool-that-reads-a-web-page.md)) and, where the installation has a search, `search_web` ([ADR 0070](0070-the-chats-tool-that-searches-the-web-through-a-searxng-beside-actio.md)). Of ADR 0068's two options for which turns offer them, "a turn whose request asks" was chosen, so that the price is paid where it is asked for, and "the page gets its switch in a later step". The page draws what an answer's tools did ([ADR 0071](0071-the-page-shows-what-an-answers-tools-did-and-its-sources.md)), and ADR 0071 left under "Known, and left": "The page has no switch for tools yet: a call reaches the page only from a conversation asked through the API."

What the choice had to fit:

- **Tools cost every question that asks for them,** whether or not the model calls one: with one tool, the shipped model's prompt was 328 tokens longer, and its first piece came after 1.07 s where it comes after 0.36 s (ADR 0068, "Measured"); with three, the first request of a turn was 664 tokens by its server's count (ADR 0070, "Measured").
- **The API never refuses `tools: true`:** a model that can't call tools is asked without them, and so is every model of a turn shown passages of documents, by a measurement (ADR 0068, revision "a turn shown passages still offers no tools, and now by a measurement"). Nothing told a person so.
- **The page didn't know whether a model can call tools:** `GET /api/models` said whether a question can ask for reasoning (`thinking`), and nothing of tools.
- **The box's row has no room:** in a window 320 px wide, with the picker and the switch for reasoning, the picker's title already gives way (`e2e/picker.spec.ts`).
- **The line under the box** says how full the model's window is, one line high from the box's first render, and how much it says goes by its own room ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "the page says how full the model's window is").
- **A failed call's part keeps the sentence its model is told,** and five of those end in words for the model: "Say that you couldn't search, and answer from what you know if you can.", "Name one as Europe/Istanbul is named, or leave it out for UTC.", "Call at most 4 tools at a time.", and how to give an address or a query. Once the page draws a call, a person reads them too (ADR 0070 and ADR 0071, "Known, and left").
- **What a model is told was measured,** and changes only with a measurement of its own.
- **The notice of a turn whose model called a tool it wasn't offered** said "…which this chat doesn't have." ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "a turn whose model called a tool says so, and is counted"): untrue of a chat that has tools.

## Options considered

**Whether the switch is on at first:**

1. **On.** Every question would pay the price above, to answer the few that need a tool, and nothing has measured what offering the three tools to every question does to its answers.
2. **Off until someone turns it on.** Chosen: what a default of on costs and gives, with every tool, is measured in the next step.

**Where it stands:**

1. **In the box's row,** beside "Think". The row has no room at 320 px; a row that wraps moves the page when the models arrive, and the switch comes with them.
2. **An icon alone in the row.** Says too little: a person guesses what it does.
3. **In the line under the box,** at its right end, beside how full the model's window is. Chosen: the line is on the page from the box's first render, one line high, and the meter's words already give way by its own room.

**How the page knows a model can be asked for tools:**

1. **It doesn't, and always offers the switch.** A question to a model that can't call tools would ask for them, and get none, unseen.
2. **The list says `tools`,** by the same model as `thinking`, the first ready one of the chain, and false where the installation has no tools. Chosen. The API still never refuses a request for tools.

**What the switch does in a conversation with documents:**

1. **Nothing:** the page asks, and the API offers no tools. The switch would say on, and nothing would happen.
2. **A member of the turn's record that says no tools were offered.** It would say so only afterwards, under the answer, and change the API's record.
3. **It shows off, says why, and the page asks for none.** Chosen: what the page says is what happens, before the question is sent.

**A failed call's sentence, for a person:**

1. **As before:** the sentence its model is told. A person reads an instruction meant for the model.
2. **New sentences for the model,** that read well to a person. They are the words measured: each would need a measurement again.
3. **A sentence of its own for a person,** for the five that end in words for the model, the model's unchanged. Chosen.

## Decision

**`GET /api/models` says of each model whether a question to it can ask for the chat's tools. The page has a switch, "Use tools", in the line under the box, while the model that answers says so: off at first, this browser's, and a question asks for tools while it is on. In a conversation with documents it shows off, says why, and the page asks for none. A failed call's part keeps a sentence for a person, apart from what its model is told, and the notice of a model that called a tool it wasn't offered says so in true words.**

**1. The list** (`ModelOut.tools` in `actio.api.catalog`, after `thinking`): true when the installation's toolbox isn't empty and, of the model and those asked in its place, the first in that order that can answer right now can call tools (`ModelStatus.tools`); while none can answer, the model's own word, false while it isn't ready, as `thinking` is said. `list_models` takes the toolbox (`Tools`). Its description says that a question that asks for tools of a model that says false is asked without them, and never refused, and that one whose model is shown passages of documents, as in a conversation that has some, is asked without them, whatever the list says.

**2. The switch** (`ToolsSwitch` in `apps/web/components/chat/tools-switch.tsx`):

- **Where:** in the line under the box, at its right end, beside the context meter, never in the box's row. `Chat` places it; `Composer` and the row are as they were. The line is one line high from the box's first render; the meter keeps the room the switch leaves, in a place of `min-w-0 flex-1`, by which its own container query goes; the switch never wraps and never shrinks.
- **What:** a native checkbox in a `label` whose words are "Use tools", small and muted as the line is, showing the keyboard as the page's other controls do; its hint, the label's `title`, "Lets the model read web pages, look at the time, and search the web where this installation has a search." Memoized on plain values.
- **When:** while the model that answers says `tools`: not before the models are read, and not for a model that says false, as the switch for reasoning comes and goes.
- **Its state:** `useStoredSwitch("actio.tools")`, beside the one for reasoning: this browser's, off until someone turns it on, one for every conversation.
- **What it asks:** a question, and "Try again", ask with `tools: true` when the switch is on, the model says `tools` and the conversation has no documents (3). `turnRequest` names `tools` only then: a request without tools is the one the page sent before, to the byte.

**3. With documents:** a conversation has documents when a message of the page's brought some (`documentsOf`), all of `messages` and not those drawn alone, or the box holds a file (`attaching.rows`), whatever becomes of it: one function says it, `hasDocuments` in `apps/web/lib/chat/attached.ts`. Then the checkbox is drawn unchecked whatever is kept, `aria-disabled="true"`, never `disabled`, so that a screen reader's user lands on it and hears why; a press changes nothing and keeps nothing; it is dimmed; and its description, `aria-describedby`, and its hint say "Tools aren't used in a conversation with documents: its answers are written from the documents." What it is set to is kept: in a conversation without documents it is as it was left. The page asks for no tools then.

**4. A person's sentence** (`ToolError(said, shown=None)` in `actio.chat.tools`): `said` is what the model is told, as before, and `shown` the one sentence a person is shown, `said` where none is given. The loop tells the model `said`, and keeps and streams `shown` as the part's `errorText`, each made storable and cut as before (`_run`); its own sentence of a call past the four of a request too (`_run_calls`). Nothing a model is told changes by a character.

| What the model is told (unchanged) | What a person is shown |
|---|---|
| `NOT_SEARCHED`, the search away or not a search's answer | `The web search isn't answering now.` |
| `NOT_SEARCHED`, no engine answered | `The search engines aren't answering now.` |
| `NO_SUCH_ZONE` | `No time zone is called that.` |
| `NO_ADDRESS` | `The model named no address.` |
| `NO_QUERY` | `The model named nothing to search for.` |
| `TOO_MANY_AT_ONCE` | `Too many calls at once: this one wasn't run.` |

Every other sentence is shown as it is told. A person's sentence quotes nothing a model wrote. The page builds nothing for it: it draws the `errorText` it is given.

**5. The notice** of a turn whose model called a tool it wasn't offered, `tool_not_offered`, in the API (`answering.EXPLANATIONS`) and the page (`lib/chat/outcomes.ts`): "The model tried to use a tool, such as a web search, which it wasn't offered for this answer. Try again, or ask in other words." True whether the switch was off, the conversation has documents, or the model can't call tools.

## Tests

- **the list** (`apps/api/tests/test_catalog_api.py`): `tools` of a model on a server that speaks OpenAI's API, of an Ollama model whose description has no `tools` and of one whose description has, of a model whose server is away; of a chain whose first ready model can't while its stand-in can, and the other way round, of one given to its stand-in first for its breaker, of one that isn't ready and of one none of whose chain is; false for every model where the app's toolbox is empty, true with the shipped one; and its description;
- **the sentences** (`apps/api/tests/test_tools.py`): each row of the table, `said` and `shown` to the character, the search's kinds quoting nothing of the query, the others shown as told, and a `ToolError` without `shown` showing what it says;
- **the loop** (`apps/api/tests/test_answering.py`): a failed search of each kind, through the loop's own `_run_calls`, telling the model the whole of `NOT_SEARCHED` and keeping and handing on the person's sentence; a call past the four of a request; a tool's two sentences each made storable and cut; the notice's words;
- **through the route** (`apps/api/tests/test_turns_tools_api.py`): a failed search through the shipped tools, no engine and not a search, the model's next request holding the whole sentence, the stream's chunk and the kept part the person's; and the fifth call of a request;
- **the recordings** (`apps/api/tests/test_turn_fixtures.py`): `tools.sse` and `with_tools.json`, the failed call's `errorText` the person's sentence, and `tool_not_offered.sse`, the notice's, recorded again; nothing else of them changed;
- **the page's request** (`apps/web/lib/chat/turns.test.ts`): `tools: true` for a new question and for another answer, and otherwise no member `tools` at all, to the byte;
- **whether a conversation has documents** (`apps/web/lib/chat/attached.test.ts`), by its questions, the first of many, and by a file in the box, whatever becomes of it;
- **the switch** (`apps/web/components/chat/tools-switch.test.tsx`): there once the models are read, for a model that says `tools`, and not for one that doesn't, whatever is kept; off at first, in the line under the box and out of its row, with its hint; turned on, a question and "Try again" ask for tools, turned off, none, kept in the browser; kept over a new visit, in another conversation; coming and going with the model chosen in the picker; with a file in the box, off, `aria-disabled`, reachable, described, a press and a key changing nothing kept, and as it was left once the file is taken off; a question that brings a file asking for none; and a stored conversation whose question brought documents;
- **end to end** (`apps/web/e2e/tools.spec.ts`, rewritten to go through the page): the time, the stack's own address and a search that no engine answered, each asked with the switch, the request naming `tools`, and the line under the answer, the search's showing the person's sentence where the answer echoes what the model was told, and the stored part keeping the person's; the switch off, as a fresh browser has it, a question that names no tools, and the fake's call failing the turn as one it wasn't offered, with the notice's words; with a file attached, the switch off and `aria-disabled` though it was on, and the request naming no tools; and in a window 320 px wide, the line one line, the meter and the switch side by side, nothing wider than the window. `e2e/context.spec.ts` finds the meter's place inside the line, and reads its tokens beside the list of conversations at 900 px, where it read them at 768 px before the switch stood beside it.

## Consequences

- **Easier:**
    - a person asks for the chat's tools from the page, and sees beforehand where they would be of no use;
    - a program reads in the list of models whether a question can ask for tools;
    - a failed call says under its answer what happened, in words for a person.
- **Harder:**
    - the line under the box holds two things, and the meter has the room the switch leaves it, which is 73 px wide in Chromium: in a window 768 px wide beside the list of conversations, the meter's place is 363 px, under the 384 from which it says the tokens, and it says the share alone there, where it said both;
    - a tool's error may carry two sentences, and a new one that tells its model what to do next needs its person's sentence too.
- **How to reverse it:** take `tools` out of `ModelOut` and the toolbox out of `list_models`, then `make openapi`; `ToolsSwitch` and its tests, `TOOLS_KEY` and `documented` out of `Chat`, and the line under the box back to the meter alone; `tools` out of `TurnOptions` and `turnRequest`; `hasDocuments` and its tests; `shown` out of `ToolError` and the five constants of a person's sentence, `TOO_MANY_AT_ONCE_SHOWN` among them, with `_run` and `_run_calls` keeping what the model is told; record `tools.sse` and `with_tools.json` again; `e2e/tools.spec.ts` back to asking through the API; the rules in `conventions/` and the pages that say the switch. The notice's words may stay: they are true without a switch.

## Known, and left

- **Off by default, and not measured on:** what offering the three tools to every question costs and gives is the next step's.
- **A program that asks the API with `tools` in a conversation with documents** still isn't told that none were offered: the page says it, the API doesn't.
- **The list's `tools` is the first ready model's word,** as `thinking` is: where it can't call tools and a stand-in after it can, the list says false, the page shows no switch, and asks for none, though a turn would offer the stand-in tools.
- **On a touch screen, why the switch is off is its dimmed look and its description alone:** a `title` needs a pointer.
- **The page can't say which tools an installation has:** the list says whether there are any. So the hint says "where this installation has a search".
- **No end-to-end test of a source's link:** the stack's search is cut off from the web, and its fetcher refuses the stack's own addresses.
- **No end-to-end test of the line of a call under way:** on the end-to-end stack, five searches each took 14.3, 5.8, 2.1, 4.4 and 4.9 ms from the call's start to its end, as a client read the turn's stream: the stack's SearXNG asks no engine, and a test that waits to see the line would see it now and then.

## Measured

On 2026-12-15, on the tree as committed.

- **The look,** on the stack as `make up` runs it, the shipped model (Qwen 3.5 4B on Ollama), a new guest in each of Chromium, Firefox and WebKit, everything through the page:
    - **Where it stands:** the switch is 73 px wide and 16 px high in each engine, at the right end of the line under the box, outside the box's form. The meter's place beside it is 651 px in a window 1,280 px wide with the list of conversations shown, 273 px in one 390 px wide and 203 px in one 320 px wide, and nothing scrolls sideways at any of the three, light or dark.
    - **The keyboard:** in Chromium and Firefox, Tab reaches it in three presses from the box, it shows a solid outline of 2 px, and Space turns it on. WebKit's Tab passes it by, as it passes every checkbox and link by unless its user has asked otherwise.
    - **Asked with it on,** nine turns, every request naming `tools: true`: "What time is it in Tokyo right now? Use the tool." brought "1 look at the time" under each of four answers, and the line that waits said "Looking at the time…" for 7 to 18 ms; a page named by its address brought "1 page read" under each of four, the line saying "Reading en.wikipedia.org…" for about half a second, in three of the four with the words the model looked for. In one more turn, of a run before these, the time was looked at and the line never said so: a call that short may end before the page draws.
    - **One real search,** the stack's first in some hours: the line said "Searching the web for “first Tour de France held year”…" for 3.1 s, no engine answered (ADR 0070, revision of 2026-12-14), and the line under the answer said "Couldn't search the web for “first Tour de France held year”. The search engines aren't answering now.", the person's sentence. The model answered from what it knew, and didn't say that it couldn't search (ADR 0070, "Known, and left").
    - **With a file in the box,** the storage holding "on": unchecked, `aria-disabled`, its description and its hint the sentence of decision 3, dimmed to half; Space and a click changed nothing, and the storage stayed "on"; the question's request named no `tools`, and its answer came from the file's passages, "2 passages shown to the model, 1 named in the answer", with no line of calls; in a new chat the switch was on again. After a reload it was as it was left.
    - No error of the page in any engine.
- **On the end-to-end stack:** the five searches of "Known, and left", 2.1 to 14.3 ms each; and in a window 768 px wide beside the list of conversations, the meter's place 363 px, the switch 73 px ("Consequences").
- **Planted mistakes,** in a scratch copy, one at a time: 28 of 28 failed a test. Thirteen in the API: what the list says (an empty toolbox, the model's own word in the place of its first ready stand-in's, every model), and what a failed call's part keeps against what its model is told, for a tool's error and for a call too many, each way round, and each of the person's sentences. Fifteen in the page: tools asked for with documents, of a model that can't, or whatever the switch says; `tools` named where none are asked; "Try again" asking for none; the switch on, kept at a press, `disabled`, or silent with documents; there for a model that can't; a file in the box or a question's documents not counted; the reasoning switch's key. Every test was written before the planting; one of them after the review, which found that no test failed when a press with documents was kept where nothing had been kept before.
