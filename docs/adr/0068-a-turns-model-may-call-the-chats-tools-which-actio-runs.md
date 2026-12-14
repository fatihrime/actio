# 0068. A turn's model may call the chat's tools, which Actio runs

- **Status:** accepted
- **Date:** 2026-12-14

## Context

A turn of the chat offered its model no tools, and its instructions said so ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md), revision of 2026-12-03): a model that called one all the same failed the turn, `tool_not_offered`, counted for what it wrote ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "a turn whose model called a tool says so, and is counted"). The developer gateway passes a program's tools on and runs none. Phase 4 gives the chat tools of its own: reading a web page, then searching the web. This decision is the loop they need, with one tool that needs no web, `current_time`, so that each later tool is a class to add.

What the choice had to fit:

- **A turn that doesn't ask for tools behaves exactly as before:** its request, its instructions, its stream, its record, what it costs, every recorded stream byte for byte.
- **The model clients speak tools already,** in the neutral format: a tool offered (`ToolSpec`), a call (`ToolCall`, with the thought's signature its server gave), an earlier answer's calls and reasoning (`Assistant`), a tool's result (`ToolResult`). Whether a model can call tools is known of each (`ModelStatus.tools`, ADR 0037's decision 8).
- **A turn is one hold of credits, recorded once** ([ADR 0020](0020-usage-limits-on-turns.md)), runs apart from its request, beats, keeps a draft, is halted only while it waits ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)), and walks its chain of models before its first word ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)).
- **The page's library reads a call of a tool it wasn't told of** as a part of its own, `dynamic-tool` (see "Measured").
- **Offering tools costs every question of the turn,** whether or not the model calls one (see "Measured").
- **One person maintains it:** no new dependency, no migration, nothing under `packages/`.

## Options considered

**Which turns offer tools:**

1. **Every turn.** The page needs no switch. But the tool and its paragraph made the shipped model's prompt 328 tokens longer, and its first piece came after 1.07 s where it comes after 0.36 s: that price on every question, to answer the few that need the time.
2. **A turn whose request asks** (`tools`). Chosen: the price is paid where it is asked for, and every other turn is as it was. The page gets its switch in a later step.

**How a turn of several requests holds credits:**

1. **One reservation for the turn,** held up front for every request it may make. Unknowable: a later request's prompt holds what the tools gave, and five requests held up front would refuse a turn that needs one.
2. **One reservation a request,** each held before its request is asked, all recorded when the turn ends. Chosen: each hold is made with what that request's prompt is known to be, a request the limit can't hold is refused before it is asked, and the turn stays one record, written once, in one transaction.
3. **Each request settled as it ends.** Settling before the turn's outcome is written would put usage in the counters that the ledger may never hold ([ADR 0020](0020-usage-limits-on-turns.md): never the counters before the ledger), and a turn that is then given up on would have been charged.

**What of a call goes back to a model in a later turn:**

1. **The calls and their results,** as part of the history. They would make every later question longer, and hold what a tool once said as if it were still true.
2. **The words alone,** as an earlier answer's reasoning is left out. Chosen: a turn's first request holds no call, and what a conversation takes of the window (`tokens_after`) keeps its rule.

**Who answers a later request of the loop:**

1. **The chain again,** a stand-in where the model fails. A stand-in would take up another model's calls, its thought's signature, and its unfinished answer.
2. **The model that answered the first request, alone.** Chosen: its failure is the turn's, with what it has.

**What is kept of a call:**

1. **What the model was told,** whole. Up to 8,000 characters a call, of text the page wouldn't show.
2. **A small object of what is shown,** in the shape the library keeps. Chosen: what the page will draw, and nothing else.

## Decision

**A turn whose request asks for the chat's tools offers them to each model of its chain that can call them, and the turn runs the calls its model makes and asks it again, until it answers in words, five requests at the most. Each request holds credits of its own, and every request is recorded, a row of the ledger each, when the turn ends.**

**1. The toolbox** (`actio.chat.tools`). A tool is its `spec`, a name, a description and a JSON Schema of its arguments, and one coroutine, `run(arguments, *, now)`, that gives back `Ran`: what the model is told, as text, and what is shown and kept, a small JSON object. A tool that can't do what was asked raises `ToolError`, with the one sentence its model is told and the person shown. The toolbox is the tools by name, built once when the app is made, `create_app(toolbox=…)`, and handed to the route as the catalog is (`Tools`), so that a test puts tools of its own in. The shipped one holds `current_time` alone (`tools.shipped`).

**2. `current_time`.** One optional argument, `timezone`, an IANA name; left out, empty or `null`: UTC. Told, for example, `Monday, 14 December 2026, 14:36 in Asia/Tokyo (UTC+09:00)`; shown `{"time": "2026-12-14T14:36:00+09:00", "timezone": "Asia/Tokyo"}`. Time from the `now` it is given. A `timezone` that is no string, or that `zoneinfo.ZoneInfo` doesn't take for whatever reason, is "No time zone is called that. Name one as Europe/Istanbul is named, or leave it out for UTC.", which never repeats what the model wrote.

**3. Which turns offer tools.** `TurnRequest.tools`, false unless asked. A model of the chain is offered the toolbox when the request asks, the toolbox isn't empty, the model can call tools (`ModelStatus.tools`), and the turn is shown no passages of documents: what a turn shown passages is told was measured without tools ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)), and nothing was measured of the two together. Each model is asked as it can be: offered, with the tools in its request and the instructions' paragraph that says so; not, with today's request and instructions. The guess at the prompt the turn is held, judged and first counted by is the larger of the two readings where the chain's ready models have both.

**4. The instructions.** The third paragraph, "You have no tools here…" (`context.NO_TOOLS`), stays, to the character, for every model asked without tools. A model offered tools is told in its place, as measured (`context.TOOLS`):

> You have the tools listed with this conversation, and no others: no web search, no browser, no way to run code. Call a tool only when the question needs what it gives, and answer everything else from what you know, without a tool. If asked for something no tool of yours does, say that you can't, and answer from what you know.

**5. The loop** (`answering.answer`). After a request's `Finish`, if its model called tools, each call is run, in the order made, one after another; then the model is asked again with the request's messages, an `Assistant` of what it wrote in it, its words, its calls as they came, signatures included, and its reasoning, and one `ToolResult` for each call, by the model's own id and name. A call goes back made storable, its id, name and signature as they came but for a character no request can be written with, and arguments that can't be written as none.

- **The first request walks the chain as before. Every later one asks the model that answered the first,** alone, through its own gate and its counted client again, `asked_through`, with that request's own guess, asked once more for a failure that may be gone in a moment, as a walk of one link does. No stand-in in the middle of a loop.
- **At most `STEPS_AT_MOST`, 5, requests a turn.** The fifth is asked without tools, the instructions as they were and the earlier calls in its messages, so that the model has to answer in words. A call in it fails the turn, `too_many_steps`.
- **At most `CALLS_AT_ONCE`, 4, calls run of one request.** A later one is told "Too many calls at once: this one wasn't run. Call at most 4 tools at a time."
- **A call of a tool the chat hasn't got** is told "No tool is called that here.", and the loop goes on. **Arguments that can't be kept** (`storable_json`) are told "The call's arguments couldn't be read.", and the part keeps an empty object. **A tool is given 20 s** (`RUN_FOR_AT_MOST`), then cancelled: "The tool took too long, and was stopped." **Whatever else a tool raises** is "The tool failed.", with one warning by the turn, Actio's name for the tool and the error's kind, never its text. A tool's own error is told as it said it. A cancellation passes through.
- **What a model is told** is made storable and cut at `TOLD_AT_MOST`, 8,000 characters, with a last line, "[The result was longer, and was cut here.]". What is shown goes through `storable_json`. A tool's name as the model wrote it is kept made storable, cut at 64 characters.
- **Only waiting can be halted:** for a gate, for the model, and for a tool. A step that has come is handed on whole. Holding a later request's credits is shielded.
- **A request whose last event has come has finished,** whatever comes while its stream is closed: a halt that lands there stops no answer that was whole, which is `completed` and counted by its server's count, as before this decision; and a request that had called is counted by its count though its tools were never run.

**6. The parts kept** (`actio.chat.parts`). A call is a part in the shape the library keeps it: `type` `dynamic-tool`, `toolCallId`, Actio's own id, unique within the answer (`call-<its place>`), never the model's, which a model may repeat; `toolName`; `state`; `input`; and `output` for `output-available` or `errorText` for `output-error`. One of three shapes, no member null or of another shape's (`CallingPart`, `CalledPart`, `CallFailedPart`). Nothing else of a call is kept: not what its model was told, nor its signature, nor its model's id. An answer's parts are in the order they came, across its requests. When a turn ends, however it ends, a call still waiting becomes `output-error`, "It didn't finish.", in what is kept and in the stream alike; only a draft, and so the answer of a turn given up on, holds a call `input-available`.

**7. Nothing of a call goes back in a later turn:** an earlier answer goes back as its words (`context._goes_back`), and `tokens_after` keeps its rule.

**8. The stream** (`actio.api.ui_stream`). A call is said when its event comes, `tool-input-available` with `dynamic: true`; its end when its tool has run, `tool-output-available` or `tool-output-error`, each with `dynamic: true`; between two requests `finish-step` then `start-step`. The ids of text and reasoning go on counting across requests. A later request that waits at its gate says so again (`data-waits`).

**9. What a turn costs: a reservation for each request.** The first is the turn's own, as before. Before each later request, credits are held by `usage.reserve`, under an id from the route's maker, for the asked model, at its price, for that request's guess at its prompt as the answering model reads it, `offered.reads(prompt_tokens(messages, tools), signature_tokens(messages))`, up to the asked model's longest answer, and the request goes out with the room for its answer that hold gives, at most the answering model's own. The beat renews every hold. Nothing is recorded or settled before the turn ends. Then, in the one transaction that records the turn:

- a turn that costs nothing costs nothing for any request: interrupted, failed and not counted though failed, or found given up on (`left`);
- otherwise each request is counted as a turn of one request is, by `believed` and `used` with its own hold, parts and calls: by its server's count where its `Finish` came with one that can be right, else by guess; a request that wrote nothing and has no count is not counted;
- each counted request is a row of the ledger under its own reservation; the turn's `credits` is their sum; after the commit each is settled and noted as counted, and every other hold released. The settles' warnings go out together, each once.
- **The limit reached before a later request** (`LimitReachedError`): the turn fails, `usage_limit`, counted though failed, the requests before it having run. **Valkey away there** (`UsageUnavailableError`): the turn fails in `internal_error`'s words, with a warning, and costs nothing.
- **The turn's record** (`usage`, `timings`, `finish_reason`, and so `input_tokens`, `output_tokens`, `context_tokens`) is of its last request, which finished, for a completed turn: what the window held when the answer ended. What it takes of the window is reckoned from that request alone: its count of what it read, and the words' share of what it wrote, by the parts after the answer's last call (`context.tokens_after`), since an earlier request's thought is no part of what the last one wrote. `capped_by_usage` is of the last request's hold, however the turn ended, as the reason for stopping is: a later request that its hold left less room, and that stopped at its longest, says so. `first_word_tokens` is kept for a turn of one request alone; `first_word_at` is the whole turn's first piece. A turn that didn't complete keeps no counts, as before.

**10. Failures.** A model asked without tools that calls one is `tool_not_offered`, as before. Where its request offered tools: its provider's refusal for its use of them (`ToolUseFailedError`), `tool_call_failed`, "The model tried to use a tool, and its server refused the call. Try again, or ask in other words."; a call, or such a refusal, in the fifth request, `too_many_steps`, "The model kept using tools and didn't get to an answer. Try again, or ask in other words."; and `usage_limit`, "You reached your usage limit while this answer was being written." All three are counted though failed, as a question's words can bring them about. The gateway's own handling doesn't change.

**11. The page** draws nothing of a call yet, and doesn't break on one: `fromStored` hands a call's part to the library as it is, an answer that is a call and then words shows its words, and whether an answer has words goes by its text and reasoning, as before. The three codes join its words for a failed turn (`FAILURES`).

## Tests

- **the loop and the route** (`apps/api/tests/test_turns_tools_api.py`), with scripted models that play a script a request (`ScriptedModel`'s `later`) and toolboxes of the test's own (`start_app(…, toolbox=…)`): a call run and its result sent back, the second request's messages, the parts kept and the chunks streamed; two calls in order; a fifth call of one request; an unknown tool, a tool's own error, one that raises, one too slow, arguments that can't be kept, a long result, a long name; one model id twice; the fifth request without tools, and a call in it; who is offered tools, and what each is told; two rows of the ledger, the second under the maker's id; a failure at the second request; a stop while a tool runs and while the second request is written; the limit before the second request, and its room near the limit; Valkey away there; the signatures a model is sent back; a refusal for the use of tools; the gate, the budget and the breaker of a later request; a shutdown while a tool runs; a beat that keeps a call waiting, and a turn given up on; a conversation gone while a tool runs; and, after the review and the planted mistakes: a stop that lands while a finished request's stream is closed, with a call in it and without; what a turn of two requests takes of the window; the cap of a later request's hold in the turn's record; the beat renewing every request's hold; both rows noted as counted; a call left waiting when the model's stream breaks off after it, and when the turn is cancelled from outside; what a tool shows made storable;
- **the rules** (`test_answering.py`): a call's part, its place and its end, across requests; what a model is told of a result; a call sent back; the paragraph to the character; an earlier answer's calls never sent back; the three shapes kept and no other; a call's part counting nothing;
- **the tool** (`test_tools.py`): `current_time`'s words, its zones and the keys it can't take;
- **the recordings** (`test_turn_fixtures.py`): `tools.sse`, a turn whose model thinks, calls `current_time` twice, for a zone there is none of and for Tokyo, and answers in words, and `with_tools.json`, that conversation read back; read by the real `ai` package (`tests/contract/turn-stream.test.ts`), stream and store the same tool parts, the read valid;
- **the page** (`lib/chat/messages.test.ts`, `lib/chat/outcomes.test.ts`, `components/chat/tools.test.tsx`), and **end to end** (`e2e/tools.spec.ts`): a turn asked with `tools: true` through the API from the page's session, the fake calling `current_time` for Tokyo and echoing its result, and the page opened on it.

## Consequences

- **Easier:**
    - a tool is a class with a spec and a `run`, and a place in `tools.shipped`: the loop, its bounds, its parts, its stream and its count are written once;
    - a question that needs the time is answered with the time, where the model only knew the date.
- **Harder:**
    - **a turn can be several requests,** each held, counted in its model's budget, told to its breaker and recorded: one turn, several rows of the ledger;
    - **a turn's record is its last request's,** where its credits are every request's;
    - **the page's message holds parts it doesn't draw,** until the next steps draw them.
- **How to reverse it:** take `tools` out of `TurnRequest`, `Tooled` and the loop out of `answer` (one walk, as before), the tool parts out of `actio.chat.parts` and their steps out of `ui_stream`, `actio.chat.tools`, `context.TOOLS`, the three codes, the toolbox's dependency, the recordings and the tests named above; then `make openapi`. A stored answer with a call's part would then no longer be read: they would have to be taken out of the stored messages first.

## Known, and left

- **The page has no switch for tools,** and draws no call: the next steps add both.
- **A turn shown passages offers no tools,** though asked: nothing was measured of the two together.
- **No stand-in in the middle of a loop:** a model that fails at a later request fails the turn, though another model could have gone on.
- **What a gone conversation's turn used is counted,** each request, as a turn of one request's is ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision "a turn that ends after it was given up on says so").
- **What an answer that used tools takes of the window is said as its last request held it,** its calls and what they gave among it, though neither goes back with the next question: the figure is too high by them until the next answer says its own.
- **How fast the model wrote is understated on the page for an answer that used tools, where its server says no time of its own** (Groq, the Gemini API): the page divides the last request's tokens by the time since the turn's first piece, the tools' runs and the other requests among it.
- **After a mistake of Actio's own, or a cancellation from outside without a halt, the stream and what is kept differ by a call's end:** a call left waiting is kept as one that didn't finish, and the stream, which ends there with an error or with nothing, never said so. Its readers read the conversation.
- **A failed turn costs nothing, its earlier requests too,** where the failure is the model's or its server's: a request that ran, and whose tools ran, is then free, as the prompt of any failed turn is.
- **A provider's refusal for the use of tools in the fifth request,** which offers none, is `too_many_steps`: the model kept calling, as a call there is.
- **The guess at a prompt with tools** doesn't know what a model's template writes around them (ADR 0037, "What it leaves"): for one question the shipped model's server counted 433 tokens where the guess was 260, and 105 where it was 107 without tools (see "Measured"). A later request's hold is made by that guess, with its margin of a quarter, and settled by the server's count.
- **One tool,** which needs no web. Reading a page and searching the web come next.

## Measured

Before the step was built, on the development machine (a MacBook Pro, M1 Pro, 16 GB), by scripts outside the repository:

- **The page's library reads the chunks above.** `ai` 7.0.166, replayed through `DefaultChatTransport` and `readUIMessageStream`: `tool-input-available` with `dynamic: true` makes a part `{"type": "dynamic-tool", "toolName", "toolCallId", "state": "input-available", "input"}`; `tool-output-available` makes it `output-available` with `output`; `tool-output-error` makes it `output-error` with `errorText`. `finish-step` then `start-step` between two requests are read, a `step-start` part each. An output for a `toolCallId` no input named is an error of the library's ("No tool invocation found"). A stored message whose parts are `dynamic-tool` parts in those three states, with exactly those members, passes `safeValidateUIMessages`. No `tool-input-start` or `tool-input-delta` is needed.
- **The shipped model with a tool offered,** `qwen3.5:4b-q4_K_M` on Ollama 0.40, asked straight through the model client, a loop of the script's own running the calls, offered `current_time` and told the paragraph of decision 4. With the tool's schema as it is shipped: it called the tool for 12 of 12 questions about the time, 6 with reasoning off and 6 with it on, with a right IANA name each time, two calls in one answer for two cities; and for 1 of 31 other questions, ordinary ones with reasoning off and on, the date, a search, a browser and code to be run asked for: with reasoning on, for how many days are left until New Year's Day, which it then answered rightly. Asked first with a schema that said one thing more, that the tool takes no other argument: 12 of 12, and none of 59 others, the date asked 20 times among them. With reasoning on it thought, called, thought again and answered, its words still piece by piece. With reasoning off a call came 1.4 to 1.8 s after the request, and the answer was whole 2.2 to 2.9 s after it, 5.0 s with two calls. Asked the day of the week, which its instructions say, it said Tuesday for Monday in 2 of 11 answers with the tool offered, and in none of 7 without: too few to say more than that a longer prompt is no help to it.
- **What offering costs:** the tool and the paragraph made the prompt 328 tokens longer by the server's count, 428 where the same question without them is 100, and the first piece of an ordinary answer came after 1.07 s, where it comes after 0.36 s without tools, the same instructions repeated or not. Actio's guess at one such prompt was 260 for the server's 433, and 107 for its 105 without tools.
- **The API's image has the time zones:** `zoneinfo.available_timezones()` gives 599 there.

After it was built, on the stack built from the tree (`make up`), by a guest, through the API:

- **The shipped model, the shipped configuration,** eight questions, each in a turn that asked for tools but one, with reasoning off and then on. With reasoning off, each of the five questions about the time brought a call, 1.1 to 2.0 s after the request, two calls by 2.6 s, each run within 30 ms, and the answer was whole after 1.7 to 4.6 s. A follow-up that named no city, "And in Istanbul?", was answered for Istanbul, and a third question in that conversation without a call. The one that named a zone that is none got the tool's sentence, and said so in words. The same question about Tokyo asked without tools was answered in words alone, 0.4 s to its first: in one run that the model has no real-time data, in the other with a time it made up. An ordinary question asked with tools was answered without a call, its first word after 1.2 to 1.5 s. With reasoning on, four of the five brought a call, each after a thought and each answer after a second one, and the zone that is none was refused in words without a call.
- **What it cost there:** an answer with one call 182 credits, its two requests' together, the second of which read 509 tokens; an ordinary question asked with tools 118 credits, 433 tokens read, where it reads 107 without. After each turn the account's windows had counted the turn's credits, and held nothing.
- **Three cloud models, the cloud example's configuration,** three questions each, on the first build, before the review's fixes, which change nothing a model is sent: the Gemini API's Flash-Lite, whose call's thought signature went back with it and whose second request was answered, a call 0.6 to 0.8 s after the request and the answer whole after 1.0 to 1.2 s; Groq's `gpt-oss-20b`, and its `gpt-oss-120b` with reasoning, each call after a thought, 0.2 to 0.7 s after the request. All nine turns completed, six of them with one call, and none was refused.
- **The page,** in Chromium, Firefox and WebKit, opened on a conversation of three such answers, one with two calls and one whose call wasn't run: each answer's words and what it took under it, no notice, no "Try again", and nothing said to the console but WebKit's own lines about a connection.

## Revisions

### 2026-12-14: the paragraph no longer says "no browser"

What no longer holds: decision 4's paragraph, "You have the tools listed with this conversation, and no others: no web search, no browser, no way to run code. …"; under decisions 1 and "Known, and left", that the shipped toolbox holds `current_time` alone ("One tool, which needs no web"), and `tools.shipped()` without an argument.

A second tool reads a web page ([ADR 0069](0069-the-chats-tool-that-reads-a-web-page.md)), which made "no browser" half untrue. A model offered the chat's tools is told (`context.TOOLS`):

> You have the tools listed with this conversation, and no others: no web search, no way to run code. Call a tool only when the question needs what it gives, and answer everything else from what you know, without a tool. If asked for something no tool of yours does, say that you can't, and answer from what you know.

Measured on the shipped model, both tools offered, reasoning off, 16 questions that name an address asked three times over: 46 of 48 brought the call with this paragraph, 41 of 48 with one that names nothing the model lacks ("…and no others. Call a tool only when…"); on 15 ordinary questions and 3 about the time the two did the same, no call and the clock each time. It still says "no web search", and is measured again when a tool searches the web. `NO_TOOLS` is unchanged, to the character. The shipped toolbox is `tools.shipped(fetcher)`, `current_time` and `read_page`, with the one `Fetcher` the app makes. The test of the paragraph to the character in `test_answering.py` changed on purpose, and so did the recordings of a turn that used `current_time`, `tools.sse` and `with_tools.json`, whose fake counts the paragraph's words: two fewer, so 136 tokens read where they were 138, and 268 credits where they were 272.
