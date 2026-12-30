# 0097. An account's conversations are searched by the words of their messages

- **Status:** accepted
- **Date:** 2026-12-30

## Context

The list of conversations is in the order they were last active in, a page of 30 at a time, each under its title ([ADR 0018](0018-the-list-of-conversations-is-the-servers.md)). Someone who remembers what was said in a conversation, and not when, reads titles until one looks right. ADR 0018 and [ADR 0012](0012-conversations-as-a-tree-of-messages.md) both left a search to a later step.

This record is the first of two steps: the API's search. The box over the list, which asks it, is the second, and builds on what is decided here.

What the choice had to fit:

- **Conversations are private,** each one account's, a guest's too, and a guest's go to the account at a login by one statement that changes the conversations' rows alone (ADR 0012).
- **A message is a list of parts** stored as JSON: text, a model's reasoning, and its calls of the chat's tools. A conversation is a tree of them, of which one branch is shown.
- **People write Turkish and English.** A passage of a document has its words made by Postgres already, with Turkish's `İ`, `I` and `ı` folded to one letter ([ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md)).
- **What people write is in no log** ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md)), and the web server's access line writes a request's address with its query.
- **One process answers everybody,** on one thread, and Postgres has 512 MB in the shipped stack.
- **A question may be 100,000 characters,** of whatever its sender likes, and is stored in the transaction that begins its turn, which holds its conversation.
- **One person maintains it, on a budget of nothing:** no search server beside Postgres.

## Options considered

1. **How a message is matched:**
    1. **A plain match** of the text typed against the messages' text (`ILIKE`), with nothing stored.
        - Pro: finds the middle of a word, and changes no table.
        - Con: 172 ms for an account of 10,000 messages, it matches the names of the stored JSON and the reasoning unless the texts are taken out first, and the Turkish letters are as the database's locale has them.
    2. **By words, made at each search.**
        - Con: 943 ms at 10,000 messages.
    3. **By words, in a column that Postgres computes and stores, with their positions,** as a passage's.
        - Pro: phrases and a rank would be possible.
        - Con: more room than without, 1.63 to 2.20 times what the message itself takes, and three times as slow at 50,000 messages, for what nothing reads.
    4. **The same without the positions, and no index** (chosen).
        - Pro: the fastest where a search is slowest, 13 ms at 10,000 messages and 59 ms at 50,000, and the least room of the stored ones.
        - Con: a message takes about twice the room, and an account with many times more messages is searched in proportion.
    5. **With a GIN index on the column.**
        - Con: Postgres never read it. The search starts from one account's conversations and reads their messages by the index on their conversation, and an index of every account's words is no way to them. It took 38.8 MB more, and made storing a message slower.
2. **How it is asked:**
    1. **A `GET`, the words in the address,** as a search often is.
        - Con: the access line of the web server, and that of any proxy in front, would hold them.
    2. **A `POST`, the words in its body** (chosen).
        - Con: it reads like a change, and is none.
3. **What is found:**
    1. **Each message that holds the words.**
        - Con: a long conversation about a chain fills the page by itself, and a page of messages has no order the list has.
    2. **Each conversation once, with the newest message that holds them** (chosen).
        - Con: the older ones of the same conversation aren't said.
4. **Who makes the excerpt:**
    1. **Postgres,** `ts_headline`.
        - Con: it marks by its own reading of the text as it is written. Of `Isı pompası ve ISI`, asked with `isi`, it marked `ISI` alone. Given the folded text it marked both, and handed back `isi pompasi ve iSi`.
    2. **The API's code,** from text that Postgres cut (chosen).
        - Pro: the text's own letters, and every spelling marked.
        - Con: where a word starts is read twice, by Postgres to find it and by the code to mark it.
5. **The order:**
    1. **By how well a message matches.**
        - Con: the words' positions, a rank for every match before the first can be shown, and pages that nothing keeps apart while conversations go on.
    2. **The list's** (chosen): the conversation last active first.

## Decision

**`POST /api/conversations/search` finds the caller's conversations by the words of their messages and of their titles: every word asked for has to begin a word of one message, or of the title. Postgres makes the words, and keeps a message's beside it, without positions and without an index. Each conversation found comes once, in the list's order and pages, with the newest message that holds every word and an excerpt of it.**

- **Whose they are is in the statement itself.** It starts from the account's conversations and reaches a message only through its conversation. Nothing kept of a message says whose it is, so a guest's conversations are found by the account as soon as it logs in.
- **What is searched** is the text of the `text` parts of every message, a question's and an answer's, on every branch, shown or not, and each conversation's title. Never a model's reasoning, a call of a tool, its name, what it was asked, what it gave or why it failed, nor a name of the stored JSON.
- **How it matches:** `ref pol` finds "refund policy", and `bisiklet` finds "bisikletler". A word is letters and digits, and every sign parts words, so `array` finds `np.array`, `commit` finds `session.commit()`, and `90` finds `+90`. The middle of a word is not found, nor are words spread over two messages, or over the title and a message. A search that holds no word, `?!`, finds nothing.
- **A message's words** are a column, `messages.words`, which Postgres computes whenever a message is written: its texts taken from the parts as an array of strings, folded and read back as JSON, the words made of each string by the configuration `simple`, and their positions dropped. The expression is one constant, `WORDS` in `actio.chat.models`, and SQLAlchemy is told not to ask for what was computed (`eager_defaults`), which sent every message's words back to the API as it was stored.
- **Nine signs are a space before the words are made,** `-`, `_`, `/`, `@`, `<`, `&`, `.`, `+` and `~`, beside the three letters that are `i`, in a message, a title and a search alike. They are the ASCII signs that Postgres's parser would keep inside a word or read more behind; it parts words at every other by itself. That is why every sign parts words, which a person can be told in one sentence.
    - **`-`, `_`, `/`, `@` and `<` for what the parser costs.** It reads addresses, paths, hyphenated words, tags and comments, and on some texts it reads the rest again at each such sign, or gives up: a question of 100,000 characters could have held the database for a minute, or not been stored at all.
    - **`<` and `&` for the words it hides.** It makes none of what it takes for a tag or an entity, so that "Saddle" in `List<Saddle>`, and "clamp" in `&clamp;`, would be found by nothing.
    - **`.`, `+` and `~` for the words it joins.** `np.array`, `+90` and `~5` would each be one word, which `array`, `90` and `5` don't begin.
- **One statement a search.** It walks the account's conversations, newest first, by the list's index, looks through each one's messages for the newest that matches, and ends when the page is full, by the list's own cursor. The query of the words asked for is made once a statement, not once a message. The words themselves are made by Postgres and written into that query between quotes, so quotes, `&`, `|`, `!`, `:*` and backslashes only part words, and are never operators.
- **An excerpt is made in the code, of the first 20,000 characters of the message found,** which Postgres cuts, for the messages of the page alone. It is 200 characters at the most, begins at a word up to 40 characters before the first word that was found, has every run of white space as one space, and says with `…` that the text goes on. It comes in pieces, each what was searched for or not, never as places counted in characters: a page counts them otherwise than the API once an emoji stands before one. Where the words stand only further on, it is the message's beginning, with nothing marked. Of a search of more than twelve words, the twelve longest are looked for, to be marked, in an excerpt and in a title: Postgres finds by every word, and the look for the marks, on the one thread that serves everybody, cost more with every word it tried.
- **No limit of its own on how often it is asked,** as the list has none: what a search costs goes by what its own account wrote.

## Consequences

- **Easier:**
    - an earlier conversation is found by what was said in it, in one request, also on a branch that isn't shown;
    - the page that asks draws the pieces as they come, and works nothing out about letters or places.
- **Harder:**
    - **a message takes about twice the room:** its words are 1.07 to 1.31 times its own bytes more;
    - **a search for a word that few messages hold reads the words of every message of the account:** as it is built, 20 ms at 10,000 messages and 76 ms at 50,000;
    - what is told of a text to `translate` stands in the column, and changing it writes the table anew;
    - whoever adds a kind of part that is text for the reader has to say whether it is searched (`TEXTS`).

### What it leaves

- **No middle of a word, no stemming, no phrase and no rank:** `chain` finds "chains", and `chains` doesn't find "chain"; `saddle clamp` finds a message that holds both, however far apart.
- **What signs hold together is searched as its parts:** `3.14` is the words `3` and `14`, `example.com` is `example` and `com`, and `v0.6.0` is `v0`, `6` and `0`, so a search for such a thing finds every message that holds those words, or longer ones that begin so, anywhere. And a unit written onto its number is one word with it: `4.5Nm` is `4` and `5nm`, which `nm` doesn't find.
- **Where a word starts is read by Postgres to find it and by Python to mark it,** and the two differ over a few characters ("Measured"): behind an accent written apart from its letter, a soft hyphen or a circled letter, a mark can stand where Postgres found nothing; and behind a `²`, a letter newer than the image's or a number with an exponent, as `f44` in `8e1f44`, and at a capital sigma that ends a Greek word, what was found isn't marked.
- **A page of long messages can hold up the one thread that serves everybody** while its excerpts are made: about 50 ms for a hundred messages of 20,000 characters with nothing to mark in them, and up to 111 ms for messages and a search written to cost the most, a dozen words that begin alike. They are the messages of the account that searches. A search of more than twelve words has its shorter ones found and not marked.
- **An answer that is being written is found once it is stored.**
- **The chats of the channels** are conversations of guests who have no session, and nobody searches them here.
- **More than a megabyte of different words in one message can't be stored,** Postgres's own bound for the column. A question can't come near it: the longest, of the longest letters, is under half. An answer of a million characters of different words would, and the shipped models file lets a model write 4,096 tokens.
- **Two things that no test holds:** that the statement starts from the account's conversations, and that the query is made once a statement. A small test database is planned otherwise than a large one. The figures below are what they rest on. A third is held in part, that a message's text is read for the page's messages alone, once the page is cut: a test asks the database how many texts it read, and fails where they are read for every conversation, but not where the read stands in the page's own `SELECT`, which Postgres puts off past the cut by itself. And a fourth is held by none: that a long text is looked through to its end only once, which only its time shows.

### How to reverse it

- **An index** is one migration, and a second statement for searches that match little, which starts from the words.
- **Positions, or another folding,** are a new expression: a migration that writes the table anew.
- **The whole search** goes by dropping the column, the route and `actio.chat.history`: nothing else reads them.
- **The route's form** is the page's contract from the next step on.

## Measured

On 2026-12-30, on the development machine (an M1 Pro, 16 GB), in a throwaway Postgres 17.11 of the image pinned in `compose.yaml` with the stack's 512 MB, migrated by the product's own migrations to 0031: 121,000 messages, 131 MB as JSON, of 603 accounts, three of them of 1,000, 10,000 and 50,000 messages in conversations of 20, the other 600 of 100 messages each. Made-up words, drawn from 40,000 by Zipf's law. Medians of 15 runs in a row on one connection, of 5 where nothing was stored. These figures, down to the line on SQLAlchemy, are of the words with the three letters folded alone.

A search for **a word nobody wrote,** which reads every message of the account, the worst case:

| | account of 1,000 | of 10,000 | of 50,000 |
|---|---|---|---|
| Nothing stored, the words made at each search | 97 ms | 943 ms | not run |
| Nothing stored, a plain match (`ILIKE` over the parts as text) | 18.6 ms | 172 ms | not run |
| Words stored with positions, no index | 1.8 ms | 18.0 ms | 200 ms |
| The same with a GIN index | 2.1 ms | 18.3 ms | 133 ms |
| **Words stored without positions, no index** | **1.6 ms** | **12.8 ms** | **58.9 ms** |

- **With the GIN index built, Postgres ran the same plan, and never read the index:** the statement walks the account's conversations by the list's index and reads each one's messages by the index on their conversation.
- **A search whose first page fills,** for a common word, two letters, three words or sixty words of one letter, took 1.4 to 3.0 ms at every size, with an index or without.
- **No search got slower in its row of 15:** a statement is prepared after five runs, and the query of the words is made once a statement, so what [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) found of the search of passages, a plan made for any value that makes the query again for each row, doesn't come up here.
- **Room:** the table with what is kept beside it was 161.2 MB without the column, 371.0 MB with words and positions, and 311.9 MB with the words alone. The GIN index was 38.8 MB more, built in 5.2 s. On real text, Velora Cycles' help pages in English and in Turkish, 115,601 characters cut as messages of 200, 1,500 and 6,000, the words without positions took 1.07, 1.18 and 1.31 times the bytes of the message's parts, and with positions 1.63, 1.88 and 2.20 times.
- **Storing:** 1,000 messages inserted in one transaction took 0.083 ms each without the column, 0.185 ms with the words alone, 0.195 ms with positions, and 0.259 ms with positions and the GIN index.
- **The migration:** the column was added to 118,000 messages in 14.3 s, and in 14.6 s with positions. Postgres writes the table anew, and holds it meanwhile.
- **SQLAlchemy 2.1.8 asks for a deferred computed column back at every insert,** `INSERT INTO … RETURNING …words`, and with `eager_defaults` off for the class it asks for nothing.

Then with the nine signs a space as well, the same day, on the same data in another such Postgres:

- **Texts that Postgres's parser reads over and over,** each a few characters repeated to 100,000, the longest question, and the time their words took:

    | | The three letters folded alone | The nine signs a space too |
    |---|---|---|
    | `a_` | 51.0 s | 27 ms |
    | `/~` | 50.4 s | 10 ms |
    | `/.` | 39.8 s | 10 ms |
    | `a-a.` | 24.1 s | 23 ms |
    | `<!--` | 10.1 s | 10 ms |
    | `a@1` | refused, "stack depth limit exceeded"; 33.9 s for 40,000 characters | 23 ms |

    With the nine a space, the slowest of 104,976 patterns of four characters, of two letters, a digit, a space and fourteen signs, repeated to 8,000 characters, took 33 ms, and the slowest of 3,000 longer ones drawn at random, repeated to 100,000, took 36 ms.

- **What stands inside a word:** of the 32 ASCII signs, each between, before and after letters and digits, `.`, `+` and `~` still did with `-`, `_`, `/`, `@`, `<` and `&` a space, as in `x.y`, `+2` and `~10`, and none does with the nine. Of 1,559,328 short texts of letters, digits, spaces and signs, the words were the runs of letters and digits in all but 9,338, each of which holds a number with an exponent and a letter written onto it, as `1e1a`: Postgres makes two words of it, `1e1` and `a`.
- **Where Postgres and Python read a word otherwise,** both asked of each of the 1,112,063 characters that can be stored: 7,706 are inside a word to Postgres alone, 2,420 combining marks, 170 characters that aren't drawn, such as the soft hyphen, 130 circled and squared letters, and 4,986 that Python's Unicode doesn't know; and 5,905 to Python alone, 915 numbers such as `²` and `½`, and for the rest letters and digits that the image's locale doesn't know. No ASCII character is among them, and each that is a letter to both has the same lower case by itself. A capital sigma that ends a word is `σ` to Postgres and `ς` to Python.
- **The words of real text take about a hundredth less room so:** 156,142 bytes against 157,047 for the messages of 200 characters, and 87,657 against 88,923 for those of 6,000.
- **The search as it is built,** through the API's own code below the route, its excerpts made, 30 conversations a page: a word nobody wrote took 4.7, 20.4 and 76.4 ms for the three accounts, medians of 15 runs, a common word 10.8 to 12.9 ms, and with 100 a page up to 27.5 ms. The 2,500 conversations of the largest account that hold a common word came in 25 pages, each once.
- **It doesn't get slower the more it is asked:** 60 times in a row on one connection, three times over, for a word nobody wrote, the medians along each row stayed within 23 to 28 ms at 10,000 messages, and within 76 to 80 at 50,000 but for the first runs of one row, at 95. With the plan made for its values each time they were 17 to 23 and 74 to 79 ms.
- **The migration as it is written** took 18.6 s for 121,000 messages, and the table with what is kept beside it went from 166.6 to 314.6 MB.
- **The excerpts of a page of 100 messages of 20,000 characters, with nothing to mark in them,** which are looked through to their end: 45 to 59 ms, for one word, for 50 of three letters and for 66 of two. With every word of a search looked for, the most that was found was 322 ms, for 55 words of which 54 begin with one letter, in texts of that letter over and over, and 145 ms for 50 words whose first letters all differ; the time grew with the words, from 51 ms for one to 140 ms for 50 whose second letters differ. With the twelve longest looked for, as it is built, the same shapes took 62 to 111 ms, and one word 47 ms.
- **The planted mistakes:** 61, one at a time, in a scratch copy of the tree: in who may read what, the order and the pages, what is searched and how it matches, what is stored of a message, the excerpt, and the route. 57 failed a test at once. Of the four that failed nothing:
    - **a page cut by the conversations' ids, and not by when each was last active,** since the test began its conversations in the order of their times. It begins them in no such order now, and fails;
    - **a `coalesce` around whether a title holds the words,** which nothing reached: it was taken out;
    - **the doubling of a quote and a backslash in a word,** since no word holds one with the nine signs a space: it is kept, for a folding that changes;
    - **the second look going to a text's end,** which "What it leaves" names.
- **The review** found one test that passed with its rule broken: the newest message was held by its id alone, since every test stored a conversation's messages in the order of their times. It stores an older one last now.
- **The checks,** on the tree as it is committed: 9,251 Python tests passed and 8 were skipped, 2,214 of the web app passed, and the 185 end-to-end tests.
- **Through the stack as people get it, with the shipped model:** one question and its answer were found by `torq`, in the title and in the answer, by `isi` for "Isı", marked in its own letters, by `array` for `np.array` and by `90` for `+90`, and not by `orque`; a page of another site was answered 403 and a request without a session 401; and no line of the API's log or the proxy's held a word that was searched for.
