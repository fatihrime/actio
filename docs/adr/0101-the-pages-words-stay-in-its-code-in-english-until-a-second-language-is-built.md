# 0101. The page's words stay in its code, in English, until a second language is built

- **Status:** accepted
- **Date:** 2026-12-31

## Context

The chat's page is in English, and no second language is built. Most of its labels, notices and sentences stand in the component or the function that says them. Two kinds don't: what the API says of a request it refuses, a problem's `detail`, which the page shows as it is written; and the markdown library's own words around code, a table and a link, such as "Copy Code" and "Open external link?", which the page leaves as the library has them.

A scaffold for translations was to come with the page's other features: a library, `next-intl`, set up with one language, and every string of the page moved into a file of messages, so that a second language would later be a second file.

This record is about whether that scaffold is built now, with English alone. What it would cost was measured first, and the figures are at the end.

What the choice had to fit:

- **No document of the page depends on who asks for it.** Most are made once, when the app is built. The two with an id in their address, a conversation's and an inbox chat's, are rendered when they are asked for, from that address alone. The server that sends them knows nobody: the session is the browser's, and only the browser calls the API ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md)). The page's policy has no nonce for that reason: one would have every page rendered anew at each request ([ADR 0016](0016-answers-shown-as-markdown.md), revision "a page asks no other site for anything").
- **Nothing drawn before the session may depend on what only the browser knows** (ADR 0015, revision of 2026-11-21). The frame is the same HTML for every visitor. What the browser remembers, the list put away and light or dark, reaches the first paint through two marks that the page's one script puts on its root, and the styles read them. A style can hide a thing and colour it. It can't say a sentence in another language.
- **A first visit on the phone profile misses its number.** The [performance page](../performance.md) holds the box to 2.0 s in the middle of ten visits; what is tagged `v0.6.0` was over it by 55 to 60 ms. The page says that what adds to a first visit's scripts has to take as much off.
- **Many of the page's sentences are said by functions that are no components,** which a hook doesn't reach: how a turn ended (`lib/chat/outcomes.ts`), what became of a file (`lib/chat/attached.ts`), what a tool's call did (`lib/chat/calls.ts`).
- **The tests find the page's parts by their words:** 2,435 component tests and 207 end-to-end tests on 2026-12-31 press "Send" and look for "Try again".
- **The workspace refuses a dependency's build scripts** unless `pnpm-workspace.yaml` names the package.

## Options considered

1. **The scaffold now, with `next-intl` as its documentation sets it up:** a plugin in the Next.js config, a request configuration that names the language, a provider in the root layout, and every string of the page a message.
    - Pro: a second language is then a file of messages and a way to choose it; plurals and arguments go by ICU's rules; TypeScript checks a message's key.
    - Con: the library's own script is 12,806 bytes as sent, 4.6 % of what a first visit is sent today, in one file more. With the messages compiled at the build, which the library calls experimental, it is 3,976 bytes.
    - Con: its provider hands every message to the browser inside each document. With the page's strings as messages a document is 8,374 bytes as sent, where it is 2,829: the words, some 5,300 bytes as sent, leave the scripts, which a browser keeps, for every document. By that, scripts and document together, a first visit is sent about what the library weighs more.
    - Con: about 430 strings in 51 files change, some 125 of them in 12 modules of `lib/`, in functions that no hook reaches: each of those takes a translator as an argument, or gives back a key for its caller to say, and its tests change with it.
    - Con: the library brings two packages with build scripts, `@swc/core` and `@parcel/watcher`, and the install fails until the workspace's file names both.
    - Con: nobody reads anything new. And the part that gives the scaffold its shape, where a reader's language comes from (below), would be used by nobody.
2. **The core library alone,** `use-intl`, with its provider in a client component.
    - Pro: no plugin, no request configuration and no package with a build script; the messages are part of a script, and of no document.
    - Con: 11,800 bytes as sent; and what the first costs in strings to move, and in a choice nobody uses.
3. **A catalogue written here:** a typed module of sentences a language, a sentence with arguments a function.
    - Pro: no script more and no dependency, and a missing sentence fails the type check.
    - Con: every string changes all the same; the rules of a language's plurals are then ours to write; and where the language comes from is as open.
4. **The library set up and a few strings moved,** the rest later, place by place.
    - Con: the bytes are paid at once, and the page has two ways to say a sentence for as long as that lasts.
5. **Nothing, until a second language is built** (chosen).
    - Pro: the first visit is as it was, and no string changes for a language nobody can choose.
    - Con: the page is in English alone, and the strings to move later are as many as the page has then.

Where a reader's language would come from, which a scaffold has to settle, and which nobody uses while there is one language:

- **A part of the address,** or a proxy in the web app that sends an address on to a language's own document, by a cookie or by the languages the browser asks for. The documents that are made at the build still are, one a page and a language. Every address the app knows learns of languages (`lib/location.ts`), and a proxy runs before each page.
- **A cookie that the server reads as it renders.** By Next.js's rules a document that reads one is rendered at each request, as only the two with an id in their address are today.
- **The browser's storage, as light or dark is kept.** The frame's sentences are in the document, in one language: they would change in front of the reader once the page's script runs, which the frame's rule forbids.

## Decision

**The page's words stay where they are, in English, and no library for translations is added.** The scaffold is built with the second language, as one piece of work.

- **A scaffold with one language gives a reader nothing and takes from every first visit.** What it adds, the library's 3,976 bytes at the least, goes onto a number that is missed already, against the rule the performance page states.
- **Its shape depends on where a language comes from, and nobody would use what is built for that.** Each of the three ways puts the provider, the documents and the addresses somewhere else, and the first two put something into every visit: a proxy before each page, or a document rendered at each request. A made-up language in the tests could run either. It would then be in every visit for the tests' sake, chosen on what the documentation says and on no reader's use.
- **Moving the strings later is the same work as moving them now.** They are found by reading the source, and the tests hold the words: a sentence changed by mistake while it is moved fails the test that looks for it.

Until then:

- **A new string is written as the others are,** in English, in the component or the function that says it.
- **The document says that it is English** (`lang="en"` on its root), which is true of all of it.
- **A time is said in English words,** with twelve hours or twenty-four as the browser's language counts them (`lib/time.ts`). Nothing else of the page follows the browser's language: a number is written as English writes it.

## Consequences

- A first visit is sent the scripts it was, 277,334 bytes of them, and no dependency is added.
- The page can't be read in another language, whatever the browser asks for: the [page of known limitations](../known-limitations.md) says so. What a model answers is its own, as a rule in the language of the question, or in the one that the reader's instructions name ([ADR 0098](0098-an-account-keeps-instructions-of-its-own-which-every-turn-of-the-page-tells-its-model.md)).
- Whoever builds the second language starts from the figures below, and not from a scaffold that has to be taken apart where it guessed wrong.

### What it leaves

- **The page is in English alone.** So is what Actio itself says in a Telegram or a WhatsApp chat, but for what a chat that asked for a person is told of one, which the page of known limitations has under "Who can write, and what a chat is".
- **Two kinds of the page's sentences are not in its code,** and a second language has to reach them too: what the API says of a request it refuses, in English, and the markdown library's words. The count below holds neither.
- **Every string the page gains meanwhile is one more to move.**
- **No visit was timed with the library in it.** What its script would cost a first visit on the phone profile is reckoned from that page's own figures (below).

### How to reverse it

Build the second language, in this order:

1. Decide where a reader's language comes from, by building the first two of the three ways above in a scratch copy and measuring a first visit with each.
2. Add the library with its messages compiled at the build, if that is no longer experimental; measure again if it is. Name `@swc/core` and `@parcel/watcher` in `pnpm-workspace.yaml`, each denied its build script: the build passed without them.
3. Move the strings place by place, each place with the tests that already hold its words. A function in `lib/` that says a sentence takes the translator from its caller.
4. Give the markdown library its words in the language, which it takes as `translations`, and decide in what language the API says why it refuses: the page shows those sentences as they come.
5. Add a made-up language to the tests, every sentence of it marked, and walk the page's places in it: a sentence left in the code shows unmarked.
6. Take as many bytes off a first visit's scripts as the library adds, as the performance page asks.

## Measured

On 2026-12-31, on the tree of `beb1ab4`, with Next.js 16.4.5, `next-intl` 4.17.5 and `use-intl` 4.16.2, in scratch copies of the web app. Each was built once (`next build`), and each script that the first page's document names for a browser of today was compressed with gzip at level 6, as a file. The document names one more, 39,490 bytes as sent, for a browser without modules, which none of today asks for: it is left out. In every variant one component, the one every page draws, asks for two messages, one of them with a plural.

| Build | Scripts a first visit is sent | As sent, in bytes | More than today | The document as sent |
|---|---|---|---|---|
| The page as it is | 7 | 277,334 | | 2,829 |
| `next-intl`: plugin, request configuration, provider in the root layout | 8 | 290,140 | 12,806 | 3,034 |
| The same, its messages compiled at the build (`experimental.messages.precompile`) | 7 | 281,310 | 3,976 | 3,006 |
| `use-intl` alone, its provider in a client component | 8 | 289,134 | 11,800 | 2,926 |

- **Every page that is made at the build stayed so** in each of the three, with the language a constant: the build's table marks the same eight entries static as today.
- **`next-intl`'s provider in the root layout without its plugin doesn't build:** "Could not locate request configuration module".
- **With the page's strings as messages,** the 361 distinct ones of the count below, 17,065 bytes as JSON and 5,300 compressed, the first page's document was 8,374 bytes as sent with the plugin and 8,464 with the messages compiled, where it is 2,829. The strings stood in the code too in that build, so its scripts say nothing of what moving them takes off.
- **The strings were counted by a script over the source** of `app/`, `components/` and `lib/`, read with TypeScript's own parser: the text between tags, the labels and titles, and the sentences in the code, but not the names of keys that a handler compares, the names of a form's fields, or what the code says to a developer. 429 strings in 51 files, 361 of them distinct: 297 in 32 components, 124 in 12 modules of `lib/`, and 8 in `app/`, the pages' titles and the site's description. A rough count: it reads what looks like a sentence.
- **`pnpm add next-intl` failed** with "Ignored build scripts: @parcel/watcher@2.6.0, @swc/core@1.16.32". With both denied in the scratch copy's workspace file the install and the build passed.
- **The licenses,** by each package's own metadata: MIT for `next-intl`, `use-intl` and `@parcel/watcher`, Apache-2.0 for `@swc/core`, BSD-3-Clause for `intl-messageformat`.

Reckoned, and not measured: the performance page has 3,041 bytes more of script bring the box 12 to 16 ms later on the phone profile. By that, 3,976 bytes are some 16 to 21 ms, and 12,806 some 51 to 67 ms.
