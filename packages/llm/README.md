# actio-llm

Actio's model clients: one neutral chat format, and two adapters that speak it.

- **The neutral format** (`chat`): a `ChatRequest` goes in, and text, reasoning, tool calls and one final event with token counts stream out. The rest of Actio never sees a provider's JSON.
- **The Ollama adapter** (`Ollama`) uses [Ollama](https://ollama.com)'s native API so that a model never answers from a quietly shortened prompt, and no answer runs without a limit.
- **The OpenAI-compatible adapter** (`OpenAICompatible`) serves every server that speaks OpenAI's Chat Completions API: [fakellm](https://fatihrime.github.io/actio/reference/fakellm/) in tests, Groq and the Gemini API, and vLLM or any other.
- **The walk down a chain of models** (`Walk`) asks one model, and when it can't answer before its first word, the next, in order.
- **A circuit breaker** (`Breaker`) says, from the tries of a model that ended, whether it keeps failing, so that its caller asks it after the others for a while.
- **Texts turned into vectors** (`embed`), by either adapter, with a model that embeds, so that texts that mean alike can be found by their vectors.
- **A command-line tool** (`actio-llm`) to try the Ollama adapter from a terminal.

The design and its trade-offs are in [ADR 0007](https://fatihrime.github.io/actio/adr/0007-local-models-through-ollamas-native-api/).

## Try it

You need Ollama 0.40 or newer, running, and a model:

```sh
ollama pull granite4:micro        # 2.1 GB: small, and it can call tools
uv run actio-llm models
uv run actio-llm chat granite4:micro "Say hello in five words." --context 4096
```

The answer streams to the terminal, followed by what the adapter learned about it:

```text
Hello, world!
[stop] · prompt 36 tokens (0 from cache) · answer 5 tokens · 61.0 tokens/s · model load 1.5 s
```

- `--think` and `--no-think` turn a model's reasoning on or off, for models that have it.
- `--context`, `--max-output` and `--system` set the context window, the answer's length limit and a system prompt.
- `--url`, or `ACTIO_OLLAMA_URL`, points at a server other than `http://127.0.0.1:11434`.

## In code

```python
from contextlib import aclosing

import httpx2

from actio_llm import ChatRequest, Finish, Ollama, System, TextDelta, User


async def ask() -> None:
    async with httpx2.AsyncClient(base_url="http://127.0.0.1:11434") as client:
        request = ChatRequest(
            model="granite4:micro",
            messages=[System("Answer in one sentence."), User("Why is the sky blue?")],
            context_window=4096,
        )
        async with aclosing(Ollama(client).stream(request)) as events:
            async for event in events:
                match event:
                    case TextDelta(text=text):
                        print(text, end="", flush=True)
                    case Finish(reason=reason, usage=usage):
                        print(f"\n{reason}: {usage.input_tokens} in, {usage.output_tokens} out")
```

A stream is any number of `TextDelta`, `ReasoningDelta` and `ToolCall` events, then exactly one `Finish`. Leaving the `aclosing` block early closes the connection, and Ollama stops generating: that is how an answer is stopped.

The HTTP client keeps a connection for the next request only when its response was read to its end. So once an answer's last event is in, the adapter reads the rest of its body before it hands on the `Finish`, a quarter of a second at the most (`Timeouts.after_last_s`), and hands nothing of it on: a caller that leaves at the `Finish` keeps the connection, and one that leaves before it closes it. How long a kept connection waits for the next request is the client's to say: `httpx2.Limits(keepalive_expiry=…)`, 5 seconds unless told otherwise. Actio's catalog keeps one 60 seconds.

A `ToolCall` has its `id`, its `name`, its `arguments`, read, and a `signature`: what the model's server gave with the call, such as the Gemini API's thought signature, to be sent back with it as it came, which nothing here reads or changes; empty when it gave none. Sent back in an earlier answer (`Assistant(tool_calls=…)`), a call goes with it to a model whose adapter is told to send it (below).

A request may offer the model tools (`tools`, each a `ToolSpec`), and require a call of one of them (`must_call`): `MustCall()` of any of them, `MustCall("get_weather")` of that one. A request that requires a call offers tools, and names one of its own, or it is refused with a `ValueError`. Whether the model is told is its adapter's to say (below): a server that can't be told may answer in words all the same, so a caller that needs the call checks the answer itself.

A request may hold several instructions (`System`), anywhere among its messages. Both adapters send a server one message of the role `system`, first: the instructions' contents in their order, each as it is, with a blank line between two, one of white space alone left out beside another; then every other message, in its order (`actio_llm.chat.as_sent`). A request with one `System`, first, is written as it is. The Gemini API's OpenAI-compatible layer reads the last of several `system` messages alone, and the shipped local model followed instructions that stood apart far less often than the same joined: [ADR 0047](https://fatihrime.github.io/actio/adr/0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation/).

## Loading a model ahead

Ollama loads a model at the first request for it, and lets it go five minutes after the last one (`keep_alive`). Until it is loaded again, the next question waits for the load: seconds, for a model of a few gigabytes. `load` has it loaded before anything is asked:

```python
await Ollama(client).load("granite4:micro", context_window=4096)
```

- **The request is a chat's, without its messages:** the one `stream` would send for that model and window. Measured on Ollama 0.40.16: after a load that left out `"shift": false`, or named another window, the next question loaded the model again, for 1.4 to 3.4 s. So give it the window the questions will have.
- **It returns once the server says that the model is loaded,** and waits for that as long as a chat waits for its first line. A model that is loaded already is answered in milliseconds, and kept for another five minutes. Hanging up before the answer abandons the load at the server. The rest of the answer's body is read first, as after a chat's last event, so that the question after it goes out on the same connection.
- **`isinstance(provider, LoadsAhead)` says whether a provider can do this.** The OpenAI-compatible adapter can't: that API has no such call.

Why, and what Actio does with it: [ADR 0026](https://fatihrime.github.io/actio/adr/0026-models-loaded-ahead-of-the-first-question/).

## Embedding texts

A model that embeds turns a text into a vector, a list of numbers, so that two texts that mean alike have vectors that point alike: their cosine is near 1. Both adapters can, with such a model (`isinstance(provider, Embeds)`):

```python
embedded = await Ollama(client).embed("bge-m3", ["Velora Cycles opens at nine.", "Ne zaman açılıyor?"])
embedded.vectors  # one list of floats for each text, in their order, all of one length
embedded.input_tokens  # what the server counted for the request, or None
```

From a terminal, with `ollama pull bge-m3` (1.2 GB) done first:

```sh
uv run actio-llm embed bge-m3 "Velora Cycles opens at nine." "Dükkan saat dokuzda açılıyor."
```

It prints a line for each text, with its place and its vector's length, from the second text on its cosine to the first, and last what the server counted. A failure is one line, as for `chat`. On Ollama 0.40.16, on 2026-12-09:

```text
text 1: 1,024 numbers
text 2: 1,024 numbers, cosine to text 1: 0.777
the server counted 23 tokens
```

The rules both adapters keep (`actio_llm.embedding`):

- **No texts send nothing,** and get no vectors. One `str` in the place of the texts, which would be sent letter by letter, is a `TypeError`, and a text that is empty or white space alone a `ValueError`, named by its place and never quoted: both before anything is sent.
- **Nothing else goes with the texts:** no window, no length of the vectors, and nothing of what a model is told about reasoning. A server that speaks OpenAI's API is asked for numbers, `"encoding_format": "float"`, and its answer is put in the texts' order by each entry's `index`.
- **The answer is checked:** one vector of finite numbers for each text, all of one length, or a `ProviderError`, which says what is wrong by counts and places, never by a text or a number.
- **A request is given as long as a load ahead:** the shorter of `Timeouts.first_event_s` and `Timeouts.answer_s`, from the moment it is sent, not the few seconds of a small call. Many texts at once take seconds: 64 passages of 490 tokens took 7.3 s on Ollama, measured. Past it, a `ProviderUnavailableError`.
- **No error the adapters write themselves holds a text that was sent.** A refusal is said in the server's own words, as a chat's is, and those may quote what the server was sent: log an error's kind, not its text.

Two more that the Ollama adapter keeps, and the other can't:

- **A text goes whole, or not at all.** Ollama is sent `"truncate": false`, by which a text longer than the model takes is refused, a `ContextOverflowError`, where by default it would be cut without a word: `bge-m3` takes 2,048 tokens of one text on Ollama 0.40.16. OpenAI's API has no way to say so: a server that speaks it refuses such a text or cuts it, as it does by itself. Ollama's own route of that form, `/v1/embeddings`, cut one without a word, also when told not to, which is why the Ollama adapter uses the native one, `/api/embed`. So cut a long text first, whatever the server.
- **A model that can't embed is never sent texts.** The Ollama adapter asks the server what a model can do before the model is first sent texts, and one without `embedding` among its capabilities is an `UnsupportedFeatureError`: measured on Ollama 0.40.16, a chat model asked to embed answered an error, and was loaded with another window afterwards, so that its next question waited 1.37 s for a load. The models that can are remembered until the server refuses a request of their texts, or fails at one. A server that speaks OpenAI's API doesn't say what a model can do, and is sent the texts whatever model is named.

What Actio does with it: [ADR 0054](https://fatihrime.github.io/actio/adr/0054-texts-are-embedded-by-a-model-the-models-file-names/).

## What the Ollama adapter guarantees

**A model never answers from a shortened prompt, and an answer is never unbounded.** How that is achieved depends on which of Ollama's two engines runs the model. Both were measured against Ollama 0.40.16.

| | Default engine (GGUF models) | MLX engine (the usual build on Apple Silicon) |
|---|---|---|
| What Ollama does by itself | Cuts a prompt that doesn't fit: it answers 200 from roughly the last half-window, and the start is gone, system prompt included. Lets an answer that fills the window push the oldest tokens out | Ignores the context window. Reads every prompt in full, and lets an answer run until the model stops |
| A prompt longer than the window, through this adapter | Refused: `ContextOverflowError`, with the prompt's and the window's size in tokens | Answered in full. Nothing is cut; `Usage.input_tokens` reports the real size |
| An answer, through this adapter | Stops when the window is full, or at its token limit | Stops at its token limit, which the adapter always sends |
| Memory | Fixed by the window | Grows with the conversation |
| `ModelInfo.enforces_window` | `True` | `False`: the window is the caller's budget |

On both engines:

- **Every answer has a token limit:** the request's `max_output_tokens`, never more than its `context_window`, and 4,096 when it names neither. Measured without one: a small reasoning model thought for 7,297 tokens, three minutes, to say hello.
- **A server older than 0.40 is refused** with `UnsupportedServerError` before any prompt is sent, because it may ignore the flags that stop the default engine from cutting prompts.
- **A model that asks for a tool** finishes with the reason `tool_calls`. Ollama itself says `stop`.
- **A call of a tool comes whole,** in one chunk, once the model has written all of it, and the stream says nothing while it is written: after the answer's words, or before any chunk when the call comes first. So a request that offers tools is given its whole answer's time alone (`Timeouts.answer_s`), and neither the first chunk's time nor the gap's ends it sooner. Measured on 0.40.16, the shipped local model was silent for 10 to 26 s before a call after its words, and for 37 to 95 s before one with none.
- **A call required** (`must_call`) is never written: Ollama's API has no member for it. Measured on 0.40.16, it reads no `tool_choice`, and a model offered tools calls one, or answers in words, as it chooses.

It also reports what the usage limits and the interface need:

- **Token counts:** the whole prompt, how much of it came from Ollama's prompt cache, and everything generated.
- **Timings:** model load, prompt reading and generation, so a cold start can be told from a slow model.
- **Capabilities:** `describe()` says whether a model can reason or call tools, and the largest window it was built for.

## OpenAI-compatible servers

```python
client = httpx2.AsyncClient(
    base_url="https://api.example.com/v1", headers={"Authorization": "Bearer ..."}
)
provider = OpenAICompatible(client, provider="Example")
```

The client carries the address and the credentials; the adapter never sees a key. Servers that share this format still differ, so the adapter reads leniently and sends explicitly:

| Difference between servers | What the adapter does |
|---|---|
| Reasoning arrives as `reasoning` (vLLM, Groq, OpenRouter) or as `reasoning_content`, the older name | Reads both |
| The Gemini API sends a model's thoughts inside the text, each piece marked as a thought, the first opened with `<thought>` and the answer's first piece with `</thought>` | Reads them as reasoning. `<thought>` is taken off the start of a thought piece, and `</thought>` off the start of the first piece of text after thoughts, nowhere else: an answer may write them itself |
| A tool call arrives in fragments: its name, then pieces of its arguments' JSON text | Joins and parses them by their `index`, and yields the call whole |
| The Gemini API sends two calls at once as two whole calls, neither with an `index` | A fragment without one that carries a new id starts a new call |
| The Gemini API gives the first call of an answer a thought signature, `extra_content.google.thought_signature` on its fragment, and refuses the call sent back without it | Reads it always, from any server, into `ToolCall.signature`: the first one of a call's fragments, and anything there that isn't a string that says something none, and no error. Sends it back only when told, `thought_signatures=True`: each earlier call with its own, in the same place, and the first call of an answer that has none with Google's stand-in, `skip_thought_signature_validator` (`SIGNATURE_STAND_IN`). Not told, which is the default, nothing of it is written |
| Some servers ignore the request for token counts | `Finish.usage` is `None`, never zeros: zeros would be charged as a free request |
| The Gemini API's `completion_tokens` leaves the reasoning out, which its `total_tokens` holds | The output is `total_tokens - prompt_tokens` when that is more |
| The Gemini API counts on every chunk of a stream as it writes, the thoughts it never sends included; Groq and most servers count at the end alone | `Finish.first_piece_tokens`: what the chunk of the first piece handed on had counted, read the same way, from that chunk and no other, and `None` when it came with no count. As the server said it: the caller judges it |
| A count that is no whole number, `true` too | No count: `Finish.usage` is `None`, and so is the first piece's |
| Groq says where the time went, in seconds | `Finish.timings`, as from Ollama, with no time to load |
| Some finish a tool call with the reason `stop` | The finish reason is `tool_calls` whenever a tool was called |
| The Gemini API's layer has one place for a request's instructions, which the last `system` or `developer` message takes, the others dropped without a word | Sends every `System` of a request as one message of the role `system`, first, as above, to every server |
| A call can be required of the model, of any tool or of one by its name | `must_call` is sent as `tool_choice`, `"required"` or `{"type": "function", "function": {"name": …}}`, and nothing when the request requires none. Groq refuses an answer that didn't use the tools as asked, a call required and not made, a call where none was offered, or one its schema doesn't take: in a stream, after the model's thought, and its words where it wrote any, with an error event whose `code` is `tool_use_failed`, a `ToolUseFailedError` by that code alone, whose text says the server's message and nothing of the model's writing it quotes. Any other error event is a `StreamInterruptedError` |
| The output limit is `max_completion_tokens`; older servers only know `max_tokens` | Sends the first; `output_limit_field="max_tokens"` switches |
| Groq's models and `gemini-3.5-flash-lite` refuse to be told `reasoning_effort: "none"`, and the Gemini API sends a model's thoughts only when asked to | `thinking_off` and `thinking_on` say, for each model, what goes into a request that asks for no reasoning and for some. Left out: `{"reasoning_effort": "none"}`, and nothing. An empty mapping is nothing |
| A refusal is `{"error": {...}}`, or a list of one (the Gemini API). A 429 says how long to wait in `Retry-After`, in seconds or as a date, or in its body (the Gemini API) | Reads both, and a date against the response's own `Date` |
| The Gemini API, too busy in the middle of an answer, sends that list as plain lines that are no event, and ends the stream | A `StreamInterruptedError`, whose message says what the list said |
| The Gemini API refuses a key it doesn't know with 400, and Groq a request larger than the account takes in a minute with 413 | The first is a refusal of the credentials, as a 401 is; the second a `ContextOverflowError` |
| The Gemini API's list of models names `models/gemini-3.6-flash`, and its chat takes `gemini-3.6-flash`. Another server may name a model `models/qwen` and take exactly that, as vLLM started with a path does | `models()` gives such an id both ways, as written and without `models/` |
| Keep-alive comments, a missing `[DONE]` marker | Tolerated |

For a model on Groq, which always reasons:

```python
provider = OpenAICompatible(client, provider="groq", thinking_off={"reasoning_effort": "low"})
```

`context_window` is not sent: these servers fix it per model. This is also why Ollama has its own adapter, although it offers this format too. What Groq and the Gemini API were seen to send, and why the adapter reads it so: [ADR 0027](https://fatihrime.github.io/actio/adr/0027-cloud-models-through-their-openai-compatible-layers/).

## Errors

Every failure is an `LLMError`. The subclasses answer what a caller has to decide:

| Error | Meaning | What a caller can do |
|---|---|---|
| `ProviderUnavailableError` | Can't connect, the server is overloaded, or it didn't start answering in time | Try another provider: nothing was generated |
| `ConnectionFailedError` | No connection could be made, and that was known at once: nothing listens, the name doesn't resolve, or the server hung up while it was made. Nothing was sent. A kind of `ProviderUnavailableError`; a connection that was never answered, or that was made and then closed, is a plain one | Ask the same provider again at once, then another |
| `RateLimitedError` | The provider answered 429. A kind of `ProviderUnavailableError` | Try another provider, or wait `retry_after_s` when the provider gave it |
| `StreamInterruptedError` | The answer started, then broke off or went silent | Keep what arrived; retry only if nothing was shown |
| `TookTooLongError` | The answer started, and wasn't over when the time for a whole answer was (`Timeouts.answer_s`). A kind of `StreamInterruptedError` | Keep what arrived: it is an answer cut at its time; another provider only if nothing was shown |
| `ToolUseFailedError` | The model wrote, and the provider then refused the answer for what it did with the request's tools: no call where one was required, a call where none was offered, or one the tool's schema doesn't take. No `Finish` follows. Not in `FOR_NOW`: whoever sends the request can bring it about | Keep what arrived; another provider only if nothing was shown. Sent again, it may end otherwise |
| `ContextOverflowError` | The prompt doesn't fit the context window, or is larger than the provider takes from the account in one request, or a text to embed is longer than the model takes | Shorten the history, or use a larger window; cut a text to embed |
| `UnsupportedFeatureError` | The model can't reason, can't call tools, or can't embed texts | Ask `describe()` first |
| `ModelNotFoundError` | The server doesn't have the model | Pull it |
| `RequestRejectedError` | The server refused the request for another reason | Fix the request: retrying won't help |
| `ProviderError` | The server failed, refused Actio's credentials, or didn't speak its own protocol | Report it; another provider may work |
| `UnsupportedServerError` | Ollama is older than 0.40 | Upgrade Ollama |

Deadlines (`Timeouts`) apply to connecting, to the first chunk, to the gap between chunks, and to the whole answer, but for a request that offers tools to Ollama, which has the whole answer's time alone, since a call comes whole after a silence as long as it takes to write (above). The first chunk's and the gap's time each read from the server, never the caller's own work between two chunks. The whole answer's, `answer_s`, 300 seconds from sending the request, is the exception: it goes by the clock, the caller's time included, since it is a bound, which a server that sends faster than it is read would otherwise stretch for ever. Once it is over, `TookTooLongError` is raised, and nothing more is handed on, not even what had arrived already. Before the first chunk it is a plain `ProviderUnavailableError` when it is shorter than `first_event_s`, and when a silence would end both, the one over first says which error it is. One more, `after_last_s`, 0.25 seconds, is how long the rest of an answer's body is read after its last event: past it, the connection is closed, not kept, and the answer ends all the same, with its `Finish`. So it does when the connection breaks then, or the whole answer's time runs out: once the last event is in, nothing on the connection is an error. An adapter says which times it was given (`timeouts`).

A request that went out on a connection kept from an earlier one, and lost it before anything of its answer came, as when the server closed the connection as the request came, is sent once more, at once, by the adapter itself, before any of these errors is raised: only for a connection lost, never for a time limit, and once. A request that lost a connection made for it isn't sent again: its server may have read it. The HTTP client says which connection a request went out on through its `trace` extension, and a transport that says nothing of connections, as `httpx2.MockTransport`, has nothing sent again.

`FOR_NOW` names the errors that another try may not meet again: `isinstance(error, FOR_NOW)` is true for `ProviderUnavailableError`, `ConnectionFailedError` and `RateLimitedError` with it, `StreamInterruptedError` and `TookTooLongError` with it, and `ProviderError`.

## Asking another model in one's place

A `Walk` is given a chain of `Link`s, in order: each a provider, the request for it, a name for the caller's log, and optionally something to hold while it is asked, such as the gate in front of its server. Its stream yields the events of the first link that answers:

```python
from contextlib import aclosing

from actio_llm import Link, LLMError, Walk


def told(failed: Link, error: LLMError, later: Link | None) -> None:
    print(f"{failed.name} failed ({type(error).__name__}), next: {later and later.name}")


def again(failed: Link, error: LLMError, pause: float) -> None:
    print(f"{failed.name} failed ({type(error).__name__}), asked again after {pause:g} s")


walk = Walk(
    [Link("groq", groq, groq_request), Link("local", ollama, local_request)],
    on_failed=told,
    on_again=again,
)
async with aclosing(walk.stream()) as events:
    async for event in events:
        ...
print(walk.answered.name)  # the link whose request the answer was written for
```

- **One at a time, in order:** a link is asked only after the one before it failed.
- **Before anything was handed on, any `LLMError` moves on to the next link:** too busy, a limit, a request too large or refused, a model missing, a provider that failed, a server too old, an answer that broke off with nothing in it yet, a stream that ended without its `Finish`.
- **But a link whose failure may be gone in a moment is asked once more first,** with the same request: after a `ConnectionFailedError` at once, and after a `RateLimitedError` whose `retry_after_s` is from 0 to 2 seconds (`WAITS_AT_MOST_S`), once that wait is over. No other failure is, nor a longer wait, or none. Each link is asked twice at most, each with a second try of its own, and the second try's error is the link's failure.
- **After something was handed on, nothing moves on, and nothing is asked again:** the error is raised as it came. Something is a piece of text or reasoning with text in it, a tool call, or a `Finish`: a thought counts, since a page that showed it can't take it back. A piece with no text in it doesn't.
- **A cancellation, or any exception that isn't an `LLMError`, passes through as it came,** from a hold, a stream or the pause before a second try, and nothing more is asked.
- **One hold at a time:** a link's hold is entered once, and kept through its pause and its second try. Each try's stream is closed before the next begins, and a link that failed has its last stream closed and its hold given back before the next link's hold is waited for. Closing the walk's stream early closes the open link's, and gives its hold back.
- **When every link failed,** the first error in `FOR_NOW` is raised, and without one the last link's: the object itself.
- **`on_failed` is told of each link that failed,** once, after its last try, with that try's error and the link asked next, as it happens. **`on_again` is told of each link asked once more,** with its first error and the pause, before the pause. `answered` says which link answered.

With one link, the walk is that provider, asked once more by the same rule. How Actio uses it, and why a thought counts: [ADR 0028](https://fatihrime.github.io/actio/adr/0028-a-model-names-those-that-stand-in-for-it/). `hands_on(event)` is its rule for what is handed on, for whoever watches a stream by the same rule.

## Whether a model keeps failing

A `Breaker` is one model's. It is told of each try of the model, one stream of its client, when it begins and how it ended: answered, failed, or with nothing to say. It reads no clock, and logs nothing: every moment is given to it.

```python
from datetime import UTC, datetime

from actio_llm import Breaker

breaker = Breaker()
now = datetime.now(UTC)
call = breaker.begins(now)
change = call.ends("failed", now)  # what that changed: None, or Opened, OpenedAgain, Closed
said = breaker.failing(now)  # None, or Failing: the wait left, or None while one try is under way
```

- **It opens** when a try ends failed and, with it, half or more of its last tries failed: the last 20 at the most, none older than 30 minutes, five at the least. An answer never opens it.
- **Open,** the model is failing for 30 seconds. A try that answers meanwhile closes it, and one that fails changes nothing.
- **Once the wait is over,** the next try is asked of the model in its place, and while it is under way the model is failing for everyone else, with no wait. If it fails, the breaker is open again, for a minute, then two, four, and five minutes from then on; if it answers, it is closed. A try that ends with nothing to say lets the next one try.
- **Tries end in any order:** one that began as the try of the model, and ends after the breaker closed or opened again, no longer counts as trying it by then, and takes no other try off the count. Each try ends once.

What a try ends as is its caller's to say, and so is what a model that is failing gets: Actio asks it after the others of its chain, and never refuses anything for it. [ADR 0031](https://fatihrime.github.io/actio/adr/0031-a-model-that-keeps-failing-is-asked-last/).

## A guess at token counts

Sometimes nobody has counted. Before a request is sent, its prompt has no count yet. A stream that is closed early ends without a `Finish`, and some servers report no counts at all. For those cases `actio_llm.estimate` guesses, without any model's tokenizer:

```python
from actio_llm import System, User, prompt_tokens, tokens_in

tokens_in("1,250.00 TL")  # 9: six digits, two marks, and "TL"
prompt = [System("You are a helpful assistant."), User("Hello")]
prompt_tokens(prompt)  # 31, with what a chat template writes around the two messages
```

- **Three rules:** a digit is a token, a punctuation mark is a token, and everything else is four bytes to a token. White space is free.
- **Any text is counted:** half of a surrogate pair, which a server sends when it cuts an emoji in two and which no UTF-8 holds, counts as the three bytes it would take. A guess never raises.
- **A tool and a call are counted as the model reads them:** `prompt_tokens(messages, tools)` and `call_tokens(call)` count their JSON's text with its characters as they are, never by its escapes, six characters of JSON for one `ş`. Counted by the escapes, a tool described in Turkish came to 102 tokens for 86, and one in Japanese to 157 for 82.
- **A thought's signature is counted apart:** `signature_tokens(messages)` is the signatures the earlier calls of a prompt carry, each at four bytes a token, rounded up, never digit by digit, for a caller to add to the prompt of a model that is sent them back. Neither `prompt_tokens` nor `call_tokens` counts one: a model that isn't sent them never reads them. Against the Gemini API's counts, the guess at the signature of a thought of a thousand tokens and more came to 1.03 to 1.28 times the tokens its answer wrote, and at one of a short thought, or of none, to 51 to 91 tokens more than the provider counted for it.
- **Measured against two models' own counts,** for whole prompts, as guess ÷ count:

    | | English | Turkish | Python | Japanese | JSON full of numbers |
    |---|---|---|---|---|---|
    | `qwen3.5:4b` | 1.05 | 0.90 | 1.11 | 1.26 | 1.06 |
    | `granite4:micro` | 1.05 | 0.70 | 1.16 | 0.66 | 1.47 |

- **It can be as much as a third under or a half over,** because tokenizers differ. Counting bytes alone, at three to a token, came out at 0.46 for the JSON: under half. A caller that must not come out short adds its own margin, and uses the provider's count when one arrives.

## Not here yet

- **Images and structured output** (a JSON schema for the answer). They arrive with the features that use them.
- **Unloading and pulling models.** They arrive with the model manager.
- **A guess that learns.** The estimate uses the same rules for every model. Correcting it per model, from the counts providers report, comes with the rest of the router.
- **The rest of the router:** a breaker that heeds the wait a provider names. The walk and the breaker above are its first parts.

## Tests

```sh
uv run pytest packages/llm      # replays recorded exchanges: no Ollama needed
make test-live                  # the same requests, sent to a real Ollama server
make test-cloud                 # those of Groq and the Gemini API, sent to the real servers
```

- **Recorded exchanges.** `tests/fixtures/ollama/` holds real responses from an Ollama server, one file per request. The tests replay them, and fail if the adapter no longer sends exactly the recorded request. A text embedded is asked after what its model can do: that question is answered from a cassette of its own, `embed_show.json`, as the check of the server's version is from `version.json`, and its request is held too.
- **Live mode.** `make test-live` needs `granite4:micro` on the server, and `bge-m3` for the texts embedded. It also runs what a recording can't show: that closing a stream frees the server, that a model loaded ahead isn't loaded again by the next question, and that the guess at a prompt's tokens stays near the server's count. That test unloads `granite4:micro` first.
    - Set `ACTIO_TEST_OLLAMA_THINKING_MODEL` to a model that can reason, to test reasoning against it too.
    - Set `ACTIO_TEST_OLLAMA_MLX_MODEL` to a model that runs on the MLX engine, to pin that engine's behaviour. On an Apple Silicon Mac, `qwen3.5:4b` serves for both.
    - Add `ACTIO_RECORD_OLLAMA=1` to save the server's answers as the new recordings, after an Ollama upgrade.
- **Groq and the Gemini API.** `tests/fixtures/groq/` and `gemini/` hold real exchanges with the two, through the OpenAI-compatible adapter, replayed the same way. A test compares what the adapter yields with the recorded lines, read apart from the adapter.
    - `make test-cloud` sends the same requests to the real servers, with the keys in `GROQ_API_KEY` and `GEMINI_API_KEY`: about nineteen short requests, which count against the accounts' limits. A provider without a key has its tests skipped.
    - Add `ACTIO_RECORD_CLOUD=1` to save the answers as the new recordings. What is saved holds no header of the request, and a fixed stand-in for Groq's ids of a request and of a chat completion, for the account's organization and for a thought's signature, in the answer and in the request, but for Google's own stand-in, which a request keeps as the adapter wrote it. The Gemini API's ids of a chat and the tool calls' ids stay: they name no account. Live, the request goes as the adapter wrote it, and the adapter reads the answer as the server sent it: only what is saved is tidied, so that the tool loop's second request sends back the signature its first answer gave, which the server would refuse a stand-in for. The loop's two exchanges are recorded together. A test fails at an organization's id other than the stand-in, a longer signature, in an answer or in a request but for Google's stand-in, or a header named `authorization`.
    - Two of the requests go to `gemini-3.6-flash`, of which a free account had 20 a day on 2026-11-25. The Gemini API's other exchanges are `gemini-3.5-flash-lite`'s, which had 500. `make test-cloud args="-k thoughts"` asks one alone.
    - Six exchanges are never asked live, written from real answers: five depend on the account's or the provider's state, such as a limit that was reached or a model too busy, and one on what the model chose to write, an answer in words where a call was required, which Groq refuses at the end of its stream.
- **Hand-written responses** cover what a healthy server won't produce on demand: dropped connections, stalls, malformed lines, old versions.
- **Connections kept between requests** are tested on real sockets, against a small HTTP/1.1 server of the tests' own that counts its connections and its requests (`tests/test_connections.py`): the in-process transports have no connections.
- **The OpenAI-compatible adapter runs against fakellm,** in process. fakellm is a separate implementation of the format, itself checked with OpenAI's official SDK, so neither is only tested against itself. Directives in the prompt script its reasoning, tool calls and failures.
- **The walk runs against providers and holds scripted in its test,** which note in one log, in order, when each is asked, closed, held and given back, and when a link is said to be asked again. A test that names a server's wait gives the walk a pause that waits nothing, or waits a twentieth of a second, or names two seconds and cancels the walk in them: none waits longer than that twentieth.
- **The breaker runs by moments its tests give it,** each rule by example and each number by its value, and a property test plays made-up sequences of tries that begin and end in any order against a breaker written the plain way in the test.
