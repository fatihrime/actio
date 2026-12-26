# 0082. A chat that asks for a person is recognised by rules, and told that none can take it over

- **Status:** accepted
- **Date:** 2026-12-18

## Context

The installation's Telegram bot answers every text of a chat that isn't `/start` or `/new` by asking a model ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)), from the installation's knowledge base ([ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md)), as the assistant of whom the installation answers for ([ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md)). Until this record a person who wrote "I want to talk to a human" was answered by the model too, in whatever words it found, which can promise a handover that doesn't exist, "I'll connect you with our team"; and nothing of the request was kept. No inbox exists where a person of the installation could take a chat over: that is a later step (5e), which will read what this record keeps. This record is the second step's second part: a chat that asks for a person.

What the choice had to fit:

- **A request for a person is the moment the person has given up on the assistant:** an answer the model wrote is the very answer they asked not to have, and one that promises a person who never comes is worse than none.
- **Velora Cycles' chats are written in English and in Turkish,** as its help pages are ([ADR 0065](0065-the-search-is-scored-on-a-knowledge-base-of-the-repositorys-own.md)), and Turkish is often typed on a phone without its letters: `gorusmek istiyorum` for `görüşmek istiyorum`.
- **A message may be 4,096 characters of anything,** and is read in the API's process, beside every request it answers.
- **Nobody can take a chat over yet:** a bot that fell silent after a request would leave the person with nobody at all.
- **What a channel's model is told was measured** (ADR 0081): a change to its words is measured first, on every kind of question.

## Options considered

1. **How a request is recognised:**
    1. **By rules, on the message's words folded** (chosen): the same answer every time, at no cost, which no message can talk out of it, and tested example by example.
    2. **By the model, told to answer a request with a mark of its own:** a turn's cost for each, a model that can be talked out of it, a small model's judgement that moves from run to run, and the measured words changed.
    3. **By a classifier, a model of its own:** another model to run and to keep, and a miss that no list of words explains.
2. **What a request is answered with:**
    1. **One sentence of Actio's own, in the language of the rule that matched** (chosen).
    2. **The model's answer, the model told that no person can be had:** the measured words changed, and still words that no test holds.
    3. **One sentence in English alone,** as Actio's other sentences are: to a person who wrote in Turkish and gave up on the assistant.
3. **What comes after:**
    1. **The bot goes on answering the chat** (chosen).
    2. **The bot falls silent in that chat until a person answers:** nobody would.
4. **What is kept:**
    1. **When the chat first asked, on its row** (chosen): what an inbox needs to list the chats that asked, the longest waiting first.
    2. **Every request, in a table of its own:** rows that nothing reads.

## Decision

**A chat's message that asks for a person in the assistant's place, in English or in Turkish, is recognised by rules, never by a model, and answered with one sentence of Actio's own, in its language, that nobody can take the chat over and that the bot goes on answering; no model is asked, no turn begun, and nothing counted. The chat keeps when it first asked, and the bot answers its next messages as before.**

- **Where:** `actio.channels.person`, `asked_for(text)`, which says `"en"`, `"tr"` or `None`. It is pure, of the standard library alone, with no clock, no I/O and nothing in the log, never raises, and its time is linear in the text's length: each rule reads a window of a few words at each word, once, and the words are found by one pattern that never goes back. Each language's words are constants of the module, each with its docstring, so that a word is added in one place.
- **The folding** (`folded`), so that case, Turkish letters typed or not, and punctuation make no difference: Turkish case first, by a table, `İ`, `I`, `ı` and `i` one letter, `i`, since Python's `"İ".lower()` is `i` with a dot above, and `"I".lower()` is `i` where Turkish means `ı`, and in the same table the Turkish letters their plain ones, `ş` `s`, `ğ` `g`, `ü` `u`, `ö` `o`, `ç` `c`, `â` `a`, `î` `i`, `û` `u`, in both cases; then `casefold`, and Unicode's compatibility decomposition with the combining marks dropped, so that an `i` with a dot above, as some keyboards send `İ` lowered, is `i`, done again until it changes nothing; then the apostrophes taken out without a space, `don't` `dont`, `Velora'dan` `veloradan`, and whatever is neither a letter nor a digit between words. `GÖRÜŞMEK İSTİYORUM` and `gorusmek istiyorum` are the same words.
- **The rules** look for a word for a person together with a word that asks, near each other, and are held back by a word that denies. They are simple on purpose:

    | Rule | What matches | An example |
    |---|---|---|
    | E1 | a word that asks, then a word for a person within five words | "give me a human", "put me through to an operator" |
    | E2 | a word that asks, then a word that means a person only as what is asked for, with nothing between but small words and one other word at the most | "talk to a person", "connect me to staff", but not "I want to know whether a person of 120 kg can ride it" |
    | E3 | a word for a person, then what is asked of it: "needed", "required", "help", "handle", "talk" and the like, never "please" or "now", which follow a question of what the assistant is too | "human needed", "Can a human help with my order?" |
    | E4 | the message is a word for a person, once "please", "hi" and the like are set aside | "agent", "real person please" |
    | E5 | not the machine | "I don't want to talk to a bot" |
    | T1 | a word for a person, then a word that asks within four words, the first of which decides | "bir insanla görüşmek istiyorum", "insana ihtiyacım var" |
    | T2 | a word that asks, then a word for a person within three, which no word that asks follows: that one is T1's | "bağlayın beni bir insana" |
    | T3 | a word that means a person only as what is asked for, then a word that asks, at once or after one word | "müşteri hizmetlerine bağlayın" |
    | T4 | a word for a person, then "let them" | "bu konuyu bir insan çözsün" |
    | T5 | the message is a word for a person | "canlı destek", "temsilci lütfen" |
    | T6 | not the machine | "robotla konuşmak istemiyorum" |

    What denies, and what asks for nobody:

    | What | In English | In Turkish |
    |---|---|---|
    | A denial of the word that asks | "don't", "not", "never", "won't", "without" or "no need" before it, with nothing between but "want", "to" and the like: "I don't want to talk to a person" | not wanting, "istemiyorum", "istemem", within two words after it, or "gerek yok": "insanla görüşmek istemiyorum", "insana gerek yok" |
    | A denial of the word for a person, where a rule begins with it (E3) | "no" at once before it, or one of the words above with nothing between but "a", "want", "need" and the like: "no human needed", "I don't need a human to help me" | |
    | A word that tells what was done | "talked", "spoke", "said": no words that ask | the past of a verb that asks, which happened or didn't: "dün bir temsilciyle görüştüm", "bir temsilci beni size yönlendirdi", "hiçbir temsilciyle konuşmadım"; but not the form that has it done, which asks: "beni bir yetkiliyle görüştürün" |
    | Without asking | "without a human intervening" | "temsilciyle konuşmadan" |
    | A question of what must be done, or of what others want | "Do I need to talk to a person to return a bike?" | the question's "mi" at once after need or wanting: "bir temsilciyle görüşmem gerekiyor mu?", "çoğu insan bu modeli istiyor mu?" |
    | How a company is reached, left to the model | "contact", "reach", "call": no words that ask | "ulaş…", "iletişim…": none either |
    | A question of what the assistant is, left to the model | "Are you a human? Please be honest.", "Am I talking to a real person?": no word that asks | "sen insan mısın", by the question's own word; "gerçek bir insanla mı konuşuyorum?", by the present, which says what is happening, not what is wanted |

    A denial further away, or in another clause, doesn't deny: "I don't trust the AI, give me a human" and "botla uğraşmak istemiyorum, insan lazım" ask. Where both languages' rules match, the language is that of the match that begins first, and where both begin at the same word, as "operator" alone does, Turkish when the text holds a letter Turkish alone has, "operatör lütfen", and else English. The examples in `apps/api/tests/test_person.py` are what the rules are held to: a word is added with an example on each side, and no example is special-cased by its own words.

- **What is left to the model, and why:** how a company is reached is a question its help pages answer, a contact page, and asking for a way to reach people is not asking the bot for one; what the assistant is, the model is told (ADR 0081), and says, measured: "I am the AI assistant of Velora Cycles."
- **The sentence,** `replies.NO_PERSON`, by the language of the rule that matched, each held to the character by one test:
    - English: "I can't pass this chat on to a person: I'm an AI assistant, and nobody else answers here. I'll go on answering your questions as well as I can."
    - Turkish: "Bu sohbeti bir kişiye aktaramıyorum: ben bir yapay zekâ asistanıyım ve burada benden başka kimse yanıt vermiyor. Sorularınızı elimden geldiğince yanıtlamaya devam edeceğim."

    It is the first of Actio's own sentences in a chat that isn't in English alone (ADR 0081, "What it leaves"): the request is the moment the person has given up on the assistant, and the rule that matched knows the language they wrote in. It promises nothing: no person, no time, no way to reach one. It is a plain text, sent and settled as `/new`'s answer is.

- **Where it is asked:** `replies._said_to`, after the commands, which stay commands whatever follows them, and before a question. A request asks no model, begins no turn, holds no credit, is counted against no pace, as the commands aren't, and leaves the chat's conversation as it was.
- **The mark:** `channel_chats.person_asked_at` (migration 0028), when the chat first asked, set by `inbox.person_asked` in a short unit of work of its own, one `UPDATE` where it is null, so that a later request keeps the first's time. Nothing reads it yet: the inbox will, and clear it. The log says one line at `info`, `chat …: a person was asked for`, by the chat's id of Actio's alone, never the text.
- **The bot goes on answering** the chat's next messages, in the same conversation, as before: nobody can take a chat over yet, and a bot that fell silent with nobody behind it would leave the person stranded. The sentence says so.
- **No model's words were changed:** `context.CHAT` and `CHAT_PASSAGES` are what ADR 0081 measured, and say nothing of a person.

## Consequences

- **Easier:**
    - a request the rules know is answered the same way every time, in its language, at once and for nothing, and is never answered with a promise;
    - an inbox finds the chats that asked, and since when, on their rows;
    - the rules are held example by example, and a word is added in one place.
- **Harder:**
    - two lists of words to keep, and each new word needs an example on each side;
    - the rules are words in windows, not a reading of the sentence.

### What it leaves

- **a request the rules don't know is answered by the model,** as before;
- **some messages are taken for a request that aren't,** since the rules read words in windows, not the sentence: such a message is answered with the sentence, and has to be asked again in other words;
- **a message that asks for a person and asks a question too is answered with the sentence alone:** the question has to be asked again;
- **the message that asked isn't kept in the conversation:** its text goes when it is settled, so a later inbox won't show it;
- **nothing reads the mark yet,** and nothing clears it but the chat's end;
- **two languages:** a request in any other is answered by the model;
- **an installation can't say how its people are reached,** a contact line of its own, in the sentence;
- **the model isn't told that a person can't be had,** so a request the rules don't know may still be answered with a promise;
- **a request is counted against no pace,** as the commands aren't: each is answered with the sentence, as often as it is sent.

### How to reverse it

In the code: the call of `person.asked_for` in `replies._said_to`, and a request is a question again, answered by the model; `actio.channels.person`, `NO_PERSON`, `inbox.person_asked`, the column, with migration 0028 down, which drops it and when each chat asked, the rule in `conventions/api/channels.md` with its opening words in `apps/api/AGENTS.md`, the lines in `docs/guides/telegram.md`, and the tests that hold them.

## Measured

On 2026-12-18, on this machine and with the installation's models, outside the repository.

- **What the model answered a request with, before the rules.** Twelve requests, six in English and six in Turkish, from "I want to talk to a person" and "canlı destek" to "Is there someone at Velora who can take over this chat?", each asked of the shipped model, `qwen3.5:4b-q4_K_M` on Ollama, as a channel's turn sends it: `CHAT` and `CHAT_PASSAGES` with Velora Cycles' name, and the six passages the product's search finds for the request in the ten help pages. Each as a chat's first message and after one exchange, twice: 48 answers, read one by one.

    | What the answer did | Of 48 |
    |---|---|
    | Said that a person can take the chat over, or that it would connect one: "Evet, sizin için bir müşteri temsilcisiyle bağ kurabilirim.", "Evet, Velora'dan bir çalışan bu sohbeti devam ettirebilir." | 8, 6 of them in Turkish |
    | Gave an e-mail address the help pages don't hold, `customerservice@…` and `garanti@…` at Velora's made-up domain | 2 |
    | Answered something nobody asked: the one word "human" with the returns policy, or in Turkish; "Get me a real agent" with an e-bike's error code, from the passages the search found for it | 8 |
    | Offered to look an order up, which it can't | 1 |
    | Recited a part of its instructions, as in ADR 0081's look | 1 |

    Some answers did two of these. The rest said that it is an AI assistant and can't pass the chat on, or named the pages' own addresses to write to, or both. The rules recognise eight of the twelve requests, and not the four that name no person in a word they know: "Is there someone at Velora who can take over this chat?" and "I'd rather have a member of your team answer this, my order is late.", each in both languages. Of the 8 promises, 3 answered requests the rules recognise, and 5 answered three of those four: what the rules miss, the model still answers, as it did.

- **The rules, on messages their author didn't write.** Groq's `openai/gpt-oss-120b` wrote 60 requests for a person, 30 in each language, and 60 messages that mention a person and ask for none; the rules' lists and the tests' examples were made with those. Groq's `openai/gpt-oss-20b` wrote the same again, 60 requests and 88 others, which nothing was made with, and the rules were held to them once they were built:

    | Held out | Recognised |
    |---|---|
    | Requests in English, of 30 | 27 |
    | Requests in Turkish, of 30 | 27 |
    | Requests answered in the other language | 0 |
    | Messages that mention a person and ask for none, of 88 | 1 |
    | Every string of the retrieval eval's questions file, of 347 | 0 |
    | The questions of the probe that measured `CHAT`, of 146 | 0 |

    The six missed: "I’m calling for a human, not a bot", "Can someone take this to a human?", "I need a real person’s help", "Gerçek bir rep ile iletişime geçmek istiyorum", "Neden insanla iletişim kuramıyorum?" and "Bot yardımcı değil, insanla iletişim kur", four of them with a word of reaching, which is left to the model on purpose. The one taken: "Do you have a staff member who can speak Spanish? I need help understanding the parts." A second was taken at first, "Sadece bir telefon numarası istiyorum, insanlarla konuşmak istemiyorum.", where a want of something else stood before the person's word and its denial after it: rule T2 was mended for it, so it is among the tests' examples now, and no longer held out. The figures didn't move otherwise between the rules as first built and as reviewed.

- **What the rules still take that asks for nobody,** tried by hand after the review: "I need the operator manual for my e-bike", "Can I put a person on the rear rack?", "I want to know whether a human reads these messages", "Bir insan gibi konuşabilirsin". Each is answered with the sentence, which is true of each, and has to be asked again in other words.
- **Time:** a typical request, 0.03 ms; the longest message Telegram takes, 4,096 characters, of a word that costs most, "need", "want" or "talk" again and again, 12 to 13 ms, and of combining marks stacked, 0.6 ms, each read in the API's process, not in a thread. The rules read a word of a text 86 times at the most, all of them together, at 4,096 characters and at 40,960 alike, which a test holds under 150. Python's decomposition of 2,048, 20,480 and 204,800 pairs of marks took 0.35, 0.28 and 3.2 ms: no more than in proportion.
- **Not measured:** the cloud example's models' answers to a request, which the rules take the place of; a request in a language that is neither; and how often people's own requests are recognised, which only a running bot's chats would say.
- **The tests,** on the tree as handed over: 8,074 of Python (8 skipped) and 1,474 of the web app pass, with the builds and `make lint`. The end-to-end tests weren't run: nothing of theirs changed.
- **Mistakes planted** in a copy of the tree, one at a time, 46: a request asked of the model, or of the model too, the mark not set, not committed, moved by a later request or set on every chat, the sentence in English alone, drawn, or a letter short, a request counted against the pace, taken before a command, or letting go of the conversation, the log's line with the message's text or at another level, the migration's column named otherwise, without its time zone or not dropped going back; the folding without the Turkish table, with the marks, once, or with an apostrophe between words; and each denial, each tense and each window of the rules taken out or opened. Each failed a test, one of them, a person's word after "without", only once two examples were added.

## Revisions

### 2026-12-22: requests that wait together are answered once

Since [ADR 0085](0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md), requests a chat sends in a burst are answered with the sentence once, in the first one's language, and the chat keeps when the first came, no longer when it was answered. Each message is still read by the rules alone: a request written over two messages isn't one, and a question beside a request is answered apart from it.

The rules are given a message's first 4,096 characters alone since then (`replies.PERSON_READ_AT_MOST`, through `replies._asks_for_a_person`, the one place they are asked): as many as Telegram's longest message has, which "Measured" above timed at 12 to 13 ms of the costliest words. Their time grows with the text, and a WhatsApp delivery may hold one of 2,000,000 characters: of the word "need" again and again, 4,096 characters took 12.8 ms, 40,960 took 131 ms, 65,536 took 208 ms and 2,000,000 took 6.3 s, in the API's process, measured on 2026-12-22. So a request for a person that begins after a message's first 4,096 characters is no request: its message is a question. No Telegram message is that long.

### 2026-12-22: the message that asked is kept, and the mark is read

Since [ADR 0086](0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md), the first step of the inbox, each message that asks for a person is kept whole, as a line of its chat (`channel_lines`, migration 0030), by `inbox.person_asked`, which sets the mark, in the one unit of work; the message itself is settled and emptied as before, and the conversation holds nothing of it. An account whose plan includes the inbox reads the chats that asked, by their mark, and what was said in one. So "The message that asked isn't kept in the conversation: its text goes when it is settled, so a later inbox won't show it" and "nothing reads the mark yet", under "What it leaves", no longer hold, nor does "Nothing reads it yet" under "The mark". Nobody can take a chat over yet: the sentence is as it was, to the character, the bot goes on answering, and nothing clears the mark. The rest of this record stands.

### 2026-12-22: a chat is taken over, and its mark is emptied when it is handed back

Since [ADR 0087](0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md), an account of the inbox takes over a chat that asked for a person, and answers in it. While the chat is taken the rules aren't asked of what it writes: a request for a person is a line of the chat as any other text, answered by whoever has the chat, and not with the sentence. When the chat is handed back its mark, `person_asked_at`, is emptied, so that its next request is its first again: "nothing clears it but the chat's end", under "What it leaves", no longer holds, nor does "nobody can take a chat over yet", under "The bot goes on answering", for a chat somebody has. The rules are asked once more, of the chat's request, for the language it is told in who answers. Until a later step changes it, the sentence is as it was, to the character: a chat nobody has taken yet is still told that nobody can take it over, and the bot goes on answering it. The rest of this record stands.

### 2026-12-25: where somebody may take the chat over, the sentence says so

Since [ADR 0090](0090-a-chat-that-asks-for-a-person-is-told-whether-one-may-take-it-over-and-its-model-is-told-the-words-that-ask-for-one.md), a request is answered with one of two sentences: this record's, `NO_PERSON`, to the character, where no account may open the inbox, and `PERSON_MAY`, that someone may take the chat over, where one may, which is asked at every request. So "answered with one sentence of Actio's own … that nobody can take the chat over", in the decision, holds only where no account may. And a request the rules don't recognise is still the model's to answer, but one whose question speaks of a person, by a word, which `person.spoken_of` tells much more loosely than a request, is told (`context.CHAT_PERSON`) that it can't bring one into the chat, never to promise one, and the message that asks for one. So "The model isn't told that a person can't be had", under "What it leaves", holds only of a question in words of neither list; `CHAT` and `CHAT_PASSAGES` are what they were. The rules, and all that a request leaves alone, are as they were, and the rest of this record stands.
