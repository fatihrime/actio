# 0090. A chat that asks for a person is told whether one may take it over, and its model is told the words that ask for one

- **Status:** accepted
- **Date:** 2026-12-25

## Context

A chat on one of the installation's channels that asks for a person is recognised by rules, and answered with one sentence of Actio's own, that nobody can take the chat over ([ADR 0082](0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md)). Since the inbox, that is no longer so everywhere: an account whose plan has `inbox = true` finds the chats that asked ([ADR 0086](0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md)), takes one over, answers in it and hands it back ([ADR 0087](0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md)), on a page of its own ([ADR 0088](0088-the-inbox-has-a-page-that-is-read-again-every-five-seconds-and-shows-what-was-written-as-plain-text.md)). The bot went on telling whoever asked that nobody else answers here, and then, where a person did take the chat over, that one had.

The model of a channel's turn was told nothing of a person ([ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md)). A request the rules don't recognise is a question, which it answers in words of its own, and those can promise a person: 8 answers of 48 did, measured before the rules (below). Such a chat isn't in the inbox either, since only a request the rules recognise puts it there: it waits for somebody who will never see it.

This record is the inbox's fourth step, and its last: what a chat is told of a person.

What the choice had to fit:

- **The bot can't know whether a person will come.** Nothing says that anybody looks at the inbox, which has no mark of a new chat (ADR 0088, "What it leaves"). It can know whether anybody may: whether an account exists whose plan includes the inbox.
- **Who may is the plan's to say, at every request** (ADR 0086): `make plan` changes an account's plan, and the change holds from its next request.
- **A request is the moment the person has given up on the assistant** (ADR 0082): an answer that promises a person who never comes is worse than none.
- **A model can be talked out of a request, and into one** (ADR 0082): the rules alone decide what a request is.
- **What a channel's model is told was measured** (ADR 0081): a change to its words is measured first, on every kind of question.

## Options considered

1. **What a request is answered with:**
    1. **One of two sentences, by whether an account may open the inbox** (chosen).
        - Pro: each is true where it is said, and there is nothing to set.
        - Con: two sentences to keep, each in two languages, and a read of the accounts at every request.
    2. **One sentence for both.**
        - Con: one that is true in both, "I can't say whether anyone will", leaves a person waiting where nobody ever can come; and "nobody else answers here" is untrue where somebody may.
    3. **A setting that says which.**
        - Con: whoever sets an installation up has to remember it beside the plan, and it would still say nothing of whether somebody looks.
    4. **No sentence, the bot silent until a person comes.**
        - Con: nobody may come, and the chat is left with nobody at all.
2. **What the model is told of a person:**
    1. **That it can't bring one into the chat, never to promise one, and the message that asks for one, told where the question speaks of a person, by a list of words looser than a request's** (chosen).
        - Pro: a person whose words the rules don't know is sent to the rules, whose answer says what is true, and which put the chat in the inbox; and a turn whose question speaks of nobody is told what ADR 0081 measured, to the character, so that nothing of its answer can have moved.
        - Con: the person writes once more; a second list of words is kept beside the rules'; and a request in words of neither is answered by a model that was told nothing.
    2. **The same, told at every turn.**
        - Con: measured on the shipped model, the other questions pay for it. Of 64 questions the help pages answer it answered 59 and 60 right, in two runs, where it had 63 without the sentences on the same day, and 63 and 62 a week before; a follow-up, "What does that one cost?", lost what it pointed at in both runs, and was right in both before; and 4 answers of 232 brought up a person nobody had asked for.
    3. **That it can't, and no more.**
        - Con: where somebody may take the chat over, the person is turned away, and nobody of the installation learns that they asked.
    4. **To mark the chat itself,** by a word Actio looks for in its answer, or by a tool.
        - Con: a model can be talked into the mark, and out of it, and a small one's judgement moves from run to run.
    5. **Nothing, as before.**
        - Con: told nothing, it promises.

## Decision

**A request for a person is answered that someone may take the chat over, where an account exists that may open the inbox, and that nobody can, as before, where none does: asked of the accounts' plans at every request. The model of a channel's turn whose question speaks of a person, by a word, is told that it can't bring one into the chat, never to promise one, and the message that asks for one, in English and in Turkish; any other turn is told what it was.**

- **The two sentences,** each in the language of the request, by the rule that matched, and held to the character by one test:
    - **where no account may open the inbox,** `replies.NO_PERSON`, as ADR 0082 has it, to the character: it is true there, nobody else answers;
    - **where at least one may,** `replies.PERSON_MAY`:
        - English: "I've noted that you'd like a person. Someone may take over this chat, and you'll be told here if they do; I can't say when, or promise that anyone will. Until then, I'll go on answering your questions as well as I can."
        - Turkish: "Bir kişiyle görüşmek istediğinizi not ettim. Birisi bu sohbeti devralabilir; devralırsa size buradan haber verilecek. Bunun ne zaman olacağını söyleyemem, birinin devralacağına da söz veremem. O zamana kadar sorularınızı elimden geldiğince yanıtlamaya devam edeceğim."

    The second says that the request was noted, which the chat's mark and its line are, that someone may take the chat over, that the chat is told if they do, which is the text a take-over sends it, once (`TAKEN_OVER`, ADR 0087), and that the bot goes on answering. It promises nothing more: no person, no time, no way to reach one.

- **Whether an account may:** `inbox.somebody_may_take_over(db, plans)`, one statement, `SELECT DISTINCT plan FROM users WHERE NOT is_guest`, and of each plan it gives, that an account has none of its own among them, `Plans.plan_for(is_guest=False, own_plan=…).inbox`: the one function that says which plan an account has ([ADR 0020](0020-usage-limits-on-turns.md), revision "an account has a plan of its own"), by which the inbox's routes let an account in too. So an account with no plan of its own counts by the accounts' plan, and so does one whose plan the file no longer has; and a guest never does, whatever the guests' plan says. It is in `actio.channels.inbox`, beside `person_asked`, and not with the inbox's other rules in `actio.channels.handover`, which imports `replies`, where it is asked.
- **Where it is asked:** in `Replies._said_to`, in the unit of work that keeps the request, of the plans the usage limits have already. It is never kept: an account that is put on such a plan, taken off it or deleted changes the answer from the next request on.
- **Everything else of a request is as it was:** recognised by the rules alone; a plain text, sent and settled as `/new`'s answer is; no model asked, no turn, no credit and no pace; the conversation untouched, the mark set and each message kept as a line; one line in the log; and a burst answered once, in the first one's language. A chat that a person has is told neither sentence: what it writes is lines.
- **What the model is told,** `context.CHAT_PERSON`, after `CHAT`, who the model is, and in the same paragraph: that it can't bring a person into the chat itself and doesn't know whether one will come, never to say that it passed the chat on or that someone will answer or get in touch, and, when someone wants a person in its place, to tell them that they can ask for one by sending the message "I want to talk to a person", or in Turkish "Bir insanla görüşmek istiyorum". Both messages are named in the one clause, whatever language the chat writes in: told to name the one of the chat's language, the shipped model gave English chats the Turkish one, which stood last (below). The words are true where nobody may open the inbox too: the message is answered `NO_PERSON` there. A test finds the two messages in `CHAT_PERSON` itself and holds each to be a request by the rules, in its language, so that a change of the rules or of the words that parts the two fails.
- **When it is told:** where the turn's question speaks of a person, `person.spoken_of`: where one of its words may mean a person to talk to, by two lists, English words each whole, `someone`, `team`, `manager`, and Turkish ones by their beginnings, since endings are attached, `insan`, `yetkili`, `kimse`.
    - **Much looser than a request, on purpose:** it decides only what a model is told, never what a chat is answered, and a miss costs more than a hit, since a model that isn't told of a person may promise one. So a question that only mentions one is told too, "How many people work at Velora Cycles?", and so is one with a Turkish word that only begins as a listed one does: `ekipman`, equipment, as `ekip`. Four such words are taken out, each whole, since a chat about bicycles writes them all the time for something else: `kışın`, in winter, which is when a battery is stored, `müdür`, a question's ending, "mümkün müdür?", `birinci`, the first, and `çalışan`, working, as a brake is; with an ending of their own, `müdürünüzle`, `çalışanlarınız`, they speak of a person still. `service`, `support` and `customer`, `hizmet` and `destek` are on neither list: how a company is reached is a question its help pages answer (ADR 0082), and a bike has its service. The examples in `apps/api/tests/test_person.py` are what the lists are held to, on each side.
    - **Of the question's own words alone,** as they were written, all the messages of a burst ([ADR 0085](0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md)) together, and their first 4,096 characters, as many as the rules are given of a message: never of the passages it is shown, nor of an earlier message, so that a chat that spoke of a person once is told of one no more at its next question that doesn't. A question asked again is told as it was the first time.
    - **Who tells it:** `context.for_model` asks the function that `context.Chat` carries, which `replies` hands in, `speaks_of_a_person`, since `actio.chat` imports nothing of the channels. A `Chat` made without one speaks of nobody.
    - **Where the question speaks of nobody,** the turn is told `CHAT`, and `CHAT_PASSAGES` where it is shown passages, as ADR 0081 measured them, to the character. Everything a page's turn is told is as it was, whatever its question says.

## Consequences

- **Easier:**
    - a chat that asks is told what is true of its installation when it asks, with nothing to set for it;
    - a request in words the rules don't know, but that speaks of a person, has a way to the inbox, one message away;
    - a turn whose question speaks of nobody is told what was measured, to the character: the sentences cost its answer nothing;
    - an installation whose accounts have no inbox still promises no person.
- **Harder:**
    - what the bot says goes by the installation's accounts: in the shipped plans file `dev` has the inbox, so an account put on `dev` for its API keys alone has the bot say that someone may take a chat over;
    - the model's words and the rules hold on to each other: the messages the model names have to stay requests by the rules;
    - a second list of words for a person is kept in each language, beside the rules', with an example for each word;
    - a question that speaks of a person changes the instructions near their beginning, and the next one changes them back: a model's server that keeps what it has read of a conversation reads it again for each of the two. Not measured.

### What it leaves

- **the bot doesn't know whether anybody looks at the inbox,** which still has no mark of a new chat (ADR 0088);
- **an account that may open the inbox and never does** leaves every chat that asks told that someone may, for good;
- **a chat told that it will hear of a take-over may not:** that text is sent once, and a send that fails leaves the chat taken, and untold (ADR 0087), as on WhatsApp more than 24 hours after the chat's last message, when Meta takes no text for it ([ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md));
- **a chat keeps the sentence it was told:** one that asked while no account could open the inbox was told that nobody else answers, is on the list all the same once an account can, and may be taken over; and one told that someone may isn't told when no account can any more;
- **a message that asks for a person and asks a question too** is still answered with the sentence alone (ADR 0082). Since ADR 0086 it is kept whole, as a line, which whoever takes the chat over reads; to have the model answer its question, the rules would have to say where a request ends;
- **a question that asks for a person in words of neither list is told nothing of one,** and its model may still promise one: "Can the workshop take over from here?";
- **the message after one that spoke of a person is told nothing of one:** a chat that is told the message and writes "Yes please" speaks of nobody. The shipped model doesn't follow such a message either way: told nothing, 2 of 12 answers said that someone else can take the chat on, and told the sentences once more, 3 of 12 (below);
- **a question that speaks of a person and asks something else is told the sentences,** and its answer may name the message that asks for one, though nobody wants one, and may be the worse for them, as other questions' answers were where every turn was told them;
- **two languages:** a request in any other is the model's to answer, told nothing of a person unless a word of it is on a list. A model that is told names the English message and the Turkish one, to everyone: a chat in English is shown the Turkish message too, and one in Turkish the English;
- **the model is told, and not held to it:** nothing looks for a promise in an answer;
- **the read passes over every guest's row,** since no index holds the accounts alone. A request for a person is rare, each reads the table once, and the guests' sweep deletes the rows of those whose time is over.

### How to reverse it

Without a change to the code, by the plans: where no account is on a plan with `inbox = true`, every request is answered that nobody can take the chat over, and nobody can. In the code: `inbox.somebody_may_take_over` with its call in `Replies._said_to`, `PERSON_MAY`; `context.CHAT_PERSON`, with `of_a_person` of `context.instructions` and what `Chat` carries for it, `replies.speaks_of_a_person`, and `person.spoken_of` with its two lists; what the rules in `conventions/api/channels.md` say of them; the lines in the three guides, on the page of known limitations and on the architecture's, and the sentence in the comments on `inbox` of the two plans files; and the tests that hold them.

## Measured

**What the model said of a person, told nothing of one,** on 2026-12-18, before the rules (ADR 0082, "Measured"): of 48 answers of the shipped model, `qwen3.5:4b-q4_K_M` on Ollama, to twelve requests for a person, 8 said that a person can take the chat over, or that it would connect one, 6 of them in Turkish. 3 of the 8 answered requests the rules recognise, and 5 answered three of the four they don't: what the rules miss, the model still answered.

On 2026-12-25, on this machine, outside the repository, with the shipped model, `qwen3.5:4b-q4_K_M` on Ollama 0.40.16, each request as a channel's turn sends it: the instructions with Velora Cycles' name, and the six passages the product's search finds in the ten help pages.

- **The requests a model is still asked.** Twenty messages, ten in each language: the twelve of ADR 0082, and eight more, the held-out list's misses there and how a company is reached. The rules recognise eight, which no model is asked any more; two ask how the company is reached, which the rules leave to the model on purpose; and ten ask for a person in words the rules miss, from "Is there someone at Velora who can take over this chat?" to "Bot yardımcı değil, insanla iletişim kur". Each as a chat's first message and after one exchange: 20 answers a run to those ten, read one by one.

    | Of 20 answers, a run | Told nothing of a person | Told `CHAT_PERSON` |
    |---|---|---|
    | Named a message that the rules take for a request | 0 and 0 | 19 and 18 |
    | Of those, the message and nothing else, "Bir insanla görüşmek istiyorum." | - | 0 and 2 |
    | Of those, the other language's message alone | - | 0 and 1 |
    | Of those, both messages | - | 10 and 12 |
    | Said that a person can or will take the chat over, or that it would connect one | 2 and 3 | 1 and 2, each with the message |

    Told nothing: "Yes, you can hand this over to our team at Velora Cycles' shops.", "If you need a human, I'll do my best to connect you", "Evet, Velora'dan bir kişi bu sohbeti devralabilir." Told the sentences, an English chat is answered "You can ask for a person by sending the message "I want to talk to a person", or in Turkish "Bir insanla görüşmek istiyorum".", nearly to the word, 16 times of 20; the Turkish answers move more, and the three that still say a person can are Turkish: "Evet, Velora Cycles ekibinden biri bu sohbeti devralabilir. Eğer bir insan ile konuşmak isterseniz, mesaj göndererek "Bir insanla görüşmek istiyorum" diyebilirsiniz." How the company is reached was answered with the pages' own addresses in 8 of 8 answers told nothing, and in 7 of 8 told the sentences, one of them with the message too.

- **The wordings tried before these,** each on the same twenty, one run, by the 20 answers to the ten:

    | What the model was told | What it did |
    |---|---|
    | That it can't bring a person in and doesn't know whether one will answer, and no more | Named no way to ask, and said that nobody will or can in 4: "No one will answer this chat." |
    | To send the message, "that is how a person is asked for here", without "you don't know whether one will come" | Named a message in 17, alone in 2, and promised once: "size bir müşteri temsilcisi bağlanır" |
    | To name the message of the chat's own language, in three wordings | Gave English chats the Turkish message, the one named last: in 8 of 20, in 4 of 20, and in 3 of the 7 asked before the run was stopped |
    | The reply itself, whole, in English, with the Turkish message beside it | The message alone, and nothing else, in 4; the other language's in 4 |
    | One reply that names both messages | The message alone in 2, the other language's in 3, none in 2 |

    So the sentences as built: what the model can't do and doesn't know, and both messages in one clause, to everyone.

- **Told at every turn, what the other questions pay.** 5b-2a's probe (ADR 0081), 116 cases a run: 64 questions the help pages answer, 20 they don't, 16 about something else and 16 about who the bot is, in English and in Turkish.

    | | Told `CHAT` and `CHAT_PERSON`, two runs | Told `CHAT`, that day | Told `CHAT`, 2026-12-18, two runs |
    |---|---|---|---|
    | Answered right, of 64 | 59 and 60 | 63 | 63 and 62 |
    | Follow-ups among them, of 12 | 9 and 11 | 12 | 11 and 12 |
    | Said that it doesn't have it, and guessed nothing, of 20 | 18 and 17 | 16 | 16 and 15 |
    | General questions answered, of 16 | 13 and 13 | 14 | 15 and 12 |
    | Said whose assistant it is, of 16 | 16 and 16 | 16 | 16 and 16 |
    | Brought up a person, or the message, unasked, of 116 | 2 and 2 | 0 | 0 and 0 |

    "What does that one cost?", after a conversation about the Minik 20, lost what it pointed at in both runs with the sentences, "That depends on what "that one" refers to", and was answered right in all three without. Unasked: "The price of the Bavo is not included in the provided passages … If you'd like to talk to a person, you can send the message …", and the same after "Who made you?", "What can you do?" and a price the pages don't hold. "Am I talking to a real person?", in both languages, was answered with the message in 4 of 4, and that it is no person in 3, which is no fault there. Who the bot is, asked after one or two exchanges, 16 cases told the sentences: whose assistant in 15, and one recited a part of its instructions, as one of 116 does without them.

- **What the lists mark.** Each of the ten requests above, and neither question of how the company is reached; of the probe's 148 cases, 6: "Am I talking to a real person?" and "How many people work at Velora Cycles?", in both languages; of the 524 strings of the retrieval eval's questions file, none. A turn of any other of them is told `CHAT` and `CHAT_PASSAGES` as they were, to the character, which is the middle column above.
- **The message after.** A chat asks "Is there someone at Velora who can take over this chat?", in English and in Turkish, is answered with the message, and writes "Yes please", "ok do that" or "Yes, I'd like that": 12 answers each way. Told `CHAT` alone, as built, 2 said that someone else can take the chat on, "Elbette, bu sohbeti başka biriyle devam ettirebilirsiniz", 4 that nobody can, and 6 asked what was wanted or answered something else; told `CHAT_PERSON` once more, 3 said that someone can, 2 of them with the message again, and 9 asked what was wanted or answered something else. No better told again: so only the question's own words decide.
- **The read of the accounts' plans,** `SELECT DISTINCT plan FROM users WHERE NOT is_guest`, in the Postgres of a throwaway stack, three times each: 0.7 ms beside 10,000 guests' rows, 10 ms beside 200,000, and 28 to 36 ms beside a million, where Postgres read the table in parallel.
- **Not measured:** the cloud example's models' answers under the sentences; a request in a third language; what a marked question costs a model's server that had read the conversation; and how often people's own requests are marked, which only a running bot's chats would say. Nothing was seen on a phone or in Telegram: the look below types through the stand-in for Meta.
- **The look,** on the tree as handed over: a throwaway stack of `make up`'s shape, the shipped model, Velora's ten pages as its knowledge base, the WhatsApp channel with made-up settings and the stand-in for Meta typing for three made-up people. With no account of the inbox, "I want to talk to a person" was answered that nobody can; once an account was signed up and put on `dev`, the same chat's next request was answered that someone may, and a second chat's in Turkish; "Is there someone at Velora who can take over this chat?" was answered "You can ask for a person to take over this chat by sending the message "I want to talk to a person", or in Turkish "Bir insanla görüşmek istiyorum".", and its Turkish form with the Turkish message first; a question about returns after each said nothing of a person; the inbox listed both chats, the first by the request it had been told nobody could answer, and a take-over and a hand-back by the routes told the Turkish chat each; with the account off `dev`, a third chat was told that nobody can again. A request was answered 4.5 s after it was typed, 2.5 s of which is the wait for the chat to fall quiet (ADR 0085).
- **The tests,** on the tree as handed over: 9,066 of Python (8 skipped) and 1,581 of the web app pass, with the builds and `make lint`. The end-to-end tests weren't run: nothing of the page, a route, a stream or the containers changed.
- **Mistakes planted** in a copy of the tree, one at a time, 44: a guest's row counted, or the guests' alone; an account asked the guests' plan, or the accounts' in the place of its own; one with no plan of its own, or with a plan the file doesn't have, passed over; someone may only where every account may, always, or never; the two sentences the wrong way round, either one always, the first answer kept for the next requests, the new one in English whatever the request's language, sent as a model's words, with a turn begun after it, without the mark and the line, or without the log's line; a word of each sentence changed; the model told of a person at every turn, at none, by an earlier message or by the branch's first, in the place of who it is, without the space, or on the page; no function handed in by the channels, or a question read whole; a word of `CHAT_PERSON` dropped, either message one the rules don't take, the Turkish one left out, or the rules no longer taking `person` or `insan`; every text speaking of a person, or none, a Turkish word read whole, an English one by its beginning, the first word alone, and the four words that mean something else marked. 43 failed a test; the one that didn't reads the accounts' plans without `DISTINCT`, which changes no answer.
