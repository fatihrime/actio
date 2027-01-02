# 0104. The list of models says which run outside the installation, and the page says so

- **Status:** accepted
- **Date:** 2027-01-02

## Context

Actio is run by whoever hosts it, and its shipped model answers on that machine. The models file may offer others: the example for the free clouds offers four of Groq's and the Gemini API's beside the shipped one ([ADR 0027](0027-cloud-models-through-their-openai-compatible-layers.md)), and has two of its models stand in for one of them ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)). A question to a cloud model leaves the installation, with the conversation before it, the passages of the reader's files it is shown and what the tools read.

Nothing on the page said so. The empty conversation once did say where its model runs, "Answered by …, a model running on this installation.", of every model alike, which was untrue of a cloud's, and since the list of models had no member to tell the two apart, the half of the sentence that was wrong was taken out on 2026-11-30 ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md), revision of that day). Since then a model on the installation's own server and one at Groq have looked alike wherever the page names them, and a reader could learn which is which from the models file alone, which most of them never see.

What the choice has to fit:

- **A provider's `kind` can't say it.** `openai-compatible` is LM Studio on the same machine and Groq alike ([ADR 0013](0013-the-models-on-offer-are-a-file.md)), and an `ollama` is wherever `ACTIO_OLLAMA_URL`, or its table's own `url`, says.
- **The models files that are there say nothing of it,** and the page should be right of them without an edit.
- **The two mistakes are not alike.** A model of the installation's own that is said to be outside costs a reader a needless doubt. One outside that is said to be here has them send what they wouldn't have sent.

## Options considered

1. **A key of the file alone,** with a default by the provider's `kind`.
    - Con: with `openai-compatible` outside by default, LM Studio on the reader's own machine is said to be outside. With it inside, a cloud provider whose table lacks the key is said to be here, or nothing is said of it: the mistake that matters, in every file written before the key.
2. **The address alone,** told from the `url` as it is written.
    - Pro: right of every file there is, with no edit.
    - Con: an address can't tell everything, and nobody could correct it: a server of one's own behind a public name, and a proxy on this machine that passes questions on to a cloud.
3. **The address, with a key over it** (chosen).
4. **What the name resolves to,** asked of DNS.
    - Pro: a server of one's own under a public name that resolves to a private address is known for what it is.
    - Con: the start of the API rests on a resolver, or the list of models does, and the answer may be another one tomorrow, or on another network. And it still doesn't know a proxy.

## Decision

**Whether a model's server is outside the installation is said by its provider's table in the models file, by a new key, `outside`, and where the table doesn't say it, by the server's address as it is written. `GET /api/models` says it of each model, the empty conversation says of the model that answers where it runs, and a row of the menu of models says where a question leaves the installation.**

- **The key,** `outside`, `true` or `false` alone, in a provider's table of either kind (`ProviderEntry.outside` in `actio.catalog`). It is the server's and not a model's, as the address is.
- **The address's rule** (`outside_by_address` there), where the key is left out: a server is outside unless only a network of the installation's own reaches its address, which is the table's `url`, or `ACTIO_OLLAMA_URL` for an Ollama without one. Nothing is asked of DNS, and nothing connects.
    - **The host is the one the models' client connects to,** by that client's own reading of the URL (`httpx2.URL`), never another reader's: two readers of one URL disagree about some of them. A URL the client can't read is outside: no client is made of it either.
    - **An IP address** is not outside when it is one that only a network of one's own has (`_own` there): this machine's, a link's own, the address that names no machine, which a connection takes for this one, IPv4's three private ranges, the shared range `100.64.0.0/10` and IPv6's unique local addresses; an IPv4 address inside an IPv6 one, mapped, is judged by it. Every other is outside. This is not the rule that decides which addresses the chat's tools may read (`actio.core.fetching.public`, [ADR 0067](0067-what-actio-reads-from-the-web-is-fetched-by-one-function-which-connects-only-to-public-addresses.md)), turned round: that one refuses what isn't surely public, and this one takes for the installation's own only what surely is. Between the two are the addresses the registry sets apart without their being a network of one's own, 6to4's and Teredo's, a multicast one, a reserved one, the ranges kept for documentation and for benchmarks: the tools don't read them, and a server at one is said to be outside. Each rule is wrong on its own safe side.
    - **A name** is not outside when it has no dot, as `localhost` and a container's name, or ends in `.localhost`, `.internal`, which `host.docker.internal` does, `.local`, `.lan` or `.home.arpa`. Any other is. It is compared in lower case, and without a last dot.
    - **But a name without a dot that begins with a digit is outside.** A resolver may read such a host as a number, and the number as an address: `http://134744072/v1` leads to 8.8.8.8, and by the line above it would have been a container's name. The Mac's manual of `inet_aton` says which numbers it reads so: one to four parts with dots between, each decimal, octal by a leading `0` or hexadecimal by a leading `0x`, so each begins with a digit; and the ones with dots in them, as `8.8.2056`, are outside by their dots. What can't be judged is said to be outside, which is the mistake that costs less.
- **The list** (`ModelOut.outside`): of the model itself, never of one that stands in for it, whose own entry says it. Every model has it, `true` or `false`.
- **Where the questions to a model go,** on the page, is worked out from the list by one module, `lib/chat/where.ts`: **outside** when the model's own server is; **outside at times** when its own isn't and a model of its own `then` is, a stand-in's `then` not followed, as the API doesn't follow it; and **here** otherwise.
- **The empty conversation's sentence,** of the model that answers, in the three cases:
    - "Answered by Qwen 3.5 4B, which runs on this installation."
    - "Answered by GPT-OSS 120B (Groq), which runs outside this installation: what you write is sent to its server."
    - "Answered by Qwen 3.5 4B, which runs on this installation, or by a model outside it when this one can't answer."

    It says where the model runs, and not who answers at the moment, which the menu says. It is said before the first question, which is when a reader can still choose.

- **A line of its own in the menu's row,** after what a question to the model would meet now and before what it costs: "Runs outside this installation", or "A model outside this installation answers when it can't". It is part of the row's description, and ends with the full stop that only a screen reader is given, as the line before it does.
- **A model here has no line.** What is worth a reader's notice is that a question leaves, and a line that said "runs here" of every other row would bury it. And the rows of an installation that offers local models alone are as they were.

### Measured

On 2027-01-02, on a MacBook Pro (M1 Pro, 16 GB), before the build:

- **The rule over the three models files of the repository,** by the API's own reader: the shipped file's Ollama not outside at `http://127.0.0.1:11434`, the setting's default, at `http://host.docker.internal:11434`, `compose.yaml`'s, and at `http://192.168.1.50:11434`, the one in `.env.example`; of the cloud example, `groq`, `gemini` and `gemini-patient` outside and its `ollama` not; of the end-to-end stack's file, none outside. And 36 more addresses that an installation could write, each as expected.
- **What a resolver makes of a number,** the Mac's own, asked for numeric hosts alone, where `ipaddress` of Python 3.13 refuses each of them: `134744072`, `0x8080808` and `8.8.2056` are 8.8.8.8; `127.1`, `2130706433` and `0x7f000001` are 127.0.0.1; and `010.010.010.010` is 10.10.10.10 there, where another system's resolver may read its parts as octal.

- **The build's first rule against the client's own reading of a URL,** after the review named two addresses. That rule read the URL with Python's `urlsplit`, and called an IP address outside when the tools' rule calls it public. Of 73 addresses, the ones above, a container's name that begins with a digit, and 29 more, it was wrong of 13:
    - `https://api。groq。com/openai/v1`, and the same with full-width full stops, were said to be inside, while the client's host was `api.groq.com`;
    - at `http://[lab/v1` it raised an error, which would have stopped the API's start with a trace, where the client reads a host that nothing resolves, `%5Blab`, and the API starts; and at `http://[::1/v1` too, which the client can't read either, so that the API doesn't start with it, before this record or since;
    - "localhost" in full-width letters, which the client can't read, was said to be inside;
    - and eight addresses that are neither public nor a network of one's own were said to be inside: a 6to4 and a Teredo address, a multicast and a reserved one, one each of the ranges kept for documentation and for benchmarks, Azure's own, and a site-local one.

    The rule as it is now was as expected of all 73. The second read of the review found one more at which it raised, an IPv6 address with a zone that isn't ASCII, `http://[fe80::1%é]:8000/v1`, which the client reads and can't write as a host: it is outside now, as what the client can't read is. And the system's resolver knew no address for `%5blab` or for `api%2egroq%2ecom`, a host whose dots are written as `%2E`, which the rule takes for a name without a dot.

On what was built, on the end-to-end stack, in Chromium 158, Firefox 159 and WebKit 27.2, which agreed but for a pixel of the menu's width:

- **The menu as the stack starts,** fourteen rows. Thirteen say their cost alone and are 48 px high, as before. "Away", whose server isn't there and is said to be outside, is given to a screen reader as "Can't be reached: Fake model answers for now. Runs outside this installation. 1 credit a token", in three lines under its title: 80 px high in a window 1100 px wide, a title's line of 20 px, three of 16 and 12 px around them, and 96 px at 320 px, where its first line folds once.
- **The empty conversation:** "Answered by Fake model, which runs on this installation." is one line at 1100 px and two at 320; "Answered by Away, which runs outside this installation: what you write is sent to its server." is one and three.
- **The longest words, at 320 by 568 px,** the list changed on its way to the page: a title of 79 characters, one short of the longest a title may be, "At its provider's limit for about 4 hours 12 minutes: … answers for now, and keeps failing" with such a title in it, "Runs outside this installation" and a cost make a row 184 px high. The menu stood from 29 to 312 px across and from 8 to 479 down, scrolling inside itself, and the page was no wider and no higher than the window. With such a title the empty conversation's sentence is four lines, in either of its longer forms.

## Consequences

- **Easier:**
    - a reader is told, before the first question, whether the model that answers runs on the installation;
    - a program that asks the API can tell the two kinds apart, and needs no list of providers of its own.
- **Harder:**
    - whoever runs an installation has one more thing to get right, where the address can't say it;
    - a new place of the page that names a model has to decide whether it says this too.

### What it leaves

- **A server of one's own behind a public name** is said to be outside, as `https://llm.example.com/v1` and a name of a private network's own service, such as `box.tailnet-1234.ts.net`, until its table says `outside = false`.
- **A name of one's own without a dot that begins with a digit,** as a container called `2fast`, and this machine written as one number, `2130706433`, are said to be outside too, until the table says otherwise.
- **A proxy on this machine that passes its questions on to a cloud** is said to be here until its table says `outside = true`. So is a local server that does it by itself: Ollama's documentation, as read on 2027-01-02, has models that run in its own cloud answer through the local API. The key is the server's, so an Ollama that runs one model itself and passes another on needs a table for each, and each table counts its `answers_at_once` by itself.
- **The model that names conversations and the one that embeds** the passages of documents, and the questions of a conversation that has some, aren't said anywhere on the page, wherever they run. In both models files that come with Actio they are on the installation's own Ollama.
- **A conversation under way says it only in the menu:** the sentence goes with the first question. The line under an answer says which model wrote it, and not where that one runs.
- **With one model on offer there is no menu,** and the sentence is the only place.
- **What the channels' people are told** of this is as it was: a chat of the Telegram bot or the WhatsApp number has no page that could say it.

### How to reverse it

Take out `outside` of `ModelOut` (`actio.api.catalog`) and run `make openapi`; `OfferedModel.outside`, `ProviderEntry.outside` with `is_outside`, `outside_by_address` with `_own`, `OWN_ENDINGS` and `OWN_NETWORKS` (`actio.catalog`); `lib/chat/where.ts` with its callers, `where` of `Choice` in `components/chat/model-picker.tsx` and the sentence in `components/chat/chat.tsx`, which is then "Answered by" and the title again; and their tests. A models file that has the key then fails to load, as it does with any key that nobody knows: it comes out of `deploy/e2e/config/models.toml`, and of whatever file an installation wrote it in.
