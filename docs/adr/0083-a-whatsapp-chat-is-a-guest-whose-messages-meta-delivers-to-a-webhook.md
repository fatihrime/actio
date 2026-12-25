# 0083. A WhatsApp chat is a guest whose messages Meta delivers to a webhook

- **Status:** accepted
- **Date:** 2026-12-19

## Context

Phase 5 brings the chat to other services' chats: first an assistant on Telegram ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)), then a support bot on WhatsApp. This record is the second channel's first part: an installation that has a number on Meta's WhatsApp Business Platform, the Cloud API, answers the text messages people send that number, as its Telegram bot answers its private chats, each chat a guest of its own and each message a question put to the models by the one order a turn has, from the installation's knowledge base, and the answer sent back as a text. An answer's Markdown written in WhatsApp's own marks, the guide page that says how a number is set up, and the round trip with Meta and a phone are the parts after it.

ADR 0077 chose a long poll for Telegram, so that an installation on a laptop behind a router needs no address anyone can reach. **Meta has no poll:** it delivers a number's messages to an address of the installation's, a webhook, which it verifies first, and which has to have a valid TLS certificate. So here there is no choice: the installation has to be reachable from the internet, at least on that path.

What the choice had to fit, as read in Meta's documentation on 2026-12-18 and 19, never measured:

- **A message has to become a turn by the very order a question in the page does,** in the process where the gate in front of a model's server is and the runner that halts turns at a stop ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), [ADR 0023](0023-answers-that-wait-their-turn.md)), as a Telegram message does.
- **Whoever finds the address can call it.** Meta proves a delivery is its own by a signature, `X-Hub-Signature-256: sha256=` and the HMAC-SHA256 of the payload with the Meta app's secret as the key, of the payload as it was sent, which may escape a character outside ASCII as `\uXXXX`.
- **A delivery that isn't answered 200 is delivered again,** at once and then a few more times, less and less often, over 7 days, and the receiver is told to make one of two deliveries count once. One delivery may hold up to 1,000 updates, of up to 3 MB, and may come late or out of order.
- **A person is named by a business-scoped user id since April 2026,** two letters of a country, a period, and letters and digits; their phone number is left out when they have a username and keep their number to themselves. An integration that knows people by their phone numbers alone can't take those messages.
- **An answer may be sent only within 24 hours of the person's last message,** and after that only a template; a message sent is accepted at once, and may still fail later, which Meta says in a status it delivers.
- **A text is 4,096 characters at the most.**
- **The maintainer's access token was refused on 2026-12-18:** nothing of this could be tried against Meta.
- **Telegram's code was written to be the first of several channels:** a message taken in and a chat's messages answered in no channel's own form (ADR 0077).

## Options considered

1. **Where the webhook lives:**
    1. **A route of the API's, `actio.api.whatsapp`, which asks `actio.channels.whatsapp` for whatever is Meta's own** (chosen): the web framework stays in `actio.api`, where the layers keep it, and the turn runs in the API's process, behind its gate, as a Telegram chat's does.
    2. **A process of its own that serves the webhook:** a second gate in front of the same model's server, which neither knows of, and a container more to keep.
    3. **The worker:** it serves no HTTP, and has a gate of its own too.
2. **What proves a delivery is Meta's:**
    1. **Its signature, checked on its bytes exactly as they came, in constant time, before anything of it is parsed** (chosen).
    2. **A secret in the webhook's address:** an access line writes a path, a proxy's too, and Meta signs every delivery anyway.
    3. **Meta's servers' addresses:** Meta states no list that stays.
    4. **Mutual TLS,** which Meta offers: the installation's proxy would have to ask for Meta's certificate on that path; later, maybe, beside the signature.
3. **What is answered when a message can't be kept, Postgres or Valkey away:**
    1. **503, and Meta delivers it again** (chosen): it tries for 7 days, and what was kept before the failure is one row when it comes again.
    2. **200, and a retry inside the request:** Meta's request held open for as long as the database is away, and the message lost when the process stops meanwhile.
4. **Some of the four settings, and not all:**
    1. **The channel off, the API started, and one line that names the variables missing** (chosen): whatever goes wrong with a channel, the API stays up (ADR 0077), and an installation being set up has some of the four before it has all of them, while its page and its gateway should go on working.
    2. **The API refused at the start:** a channel's setting would take the page and the gateway down with it.
5. **A limit on how often the webhook is called:**
    1. **None** (chosen): a limit by address would be met by Meta's own servers, which deliver many chats from few addresses, and a delivery refused 429 is delivered again, later; a wrong signature is no guess at a password, since a signature made up fits once in 2^256; and what anyone can make the API do is read a body within the bound and hash it.
    2. **`Limits` by the caller's address, as every route anyone can call has:** Meta's addresses would share one bucket.

## Decision

**The installation's WhatsApp number is taken in by a webhook of the API's, `/api/channels/whatsapp/webhook`: Meta's verification of the address is answered with its challenge where it sends back the installation's verify token, and a delivery is taken only once its signature fits, on its bytes as they came, each of its messages kept before it is answered 200 and answered later as a Telegram chat's is, each chat a guest of its own; and the channel is on only where its four settings are all set.**

- **Where:** `actio.api.whatsapp`, the two routes, which do nothing of Meta's own but ask `actio.channels.whatsapp`, where everything Meta's is: the signature, the verification, a delivery read, the Cloud API's client and the number that answers its chats. What both channels do as messages arrive, a message kept and its chat woken, a new chat counted against the new guests' limit under the channel's name and told once while that lasts, and the chats with a waiting message taken up once Postgres answers, is written once, in `actio.channels.arrivals`, moved out of `telegram`; and so is how both clients call their services, through a transport alone, a connection of its own each, an answer read within a bound, in `actio.channels.calls`. Telegram's behaviour didn't change by a line.
- **The settings,** four, each given by `compose.yaml` to the API alone from `.env`, each empty in the end-to-end stack whatever the shell holds, and exported by `scripts/with-dev-env.sh`: `ACTIO_WHATSAPP_ACCESS_TOKEN`, the token messages are sent with; `ACTIO_WHATSAPP_PHONE_NUMBER_ID`, the number's id at Meta, digits alone, no secret, the chats' `account`; `ACTIO_WHATSAPP_APP_SECRET`, the key of a delivery's signature; `ACTIO_WHATSAPP_VERIFY_TOKEN`, a secret the installation makes up. Empty or blank is unset; with all four the app makes the number, with some and not all one line at `error` names those missing, never a value, and the webhook answers 404, as with none.
- **The verification,** a `GET`: 200 and the value of `hub.challenge`, as it came, as plain text, where `hub.mode` is `subscribe` and `hub.verify_token` is the installation's, compared in constant time; 403 for anything else. One line at `info` that the address was verified, or a warning that a verification was refused, which says neither the token nor the challenge.
- **A delivery,** a `POST`, in this order, each refusal keeping nothing: the channel off, 404; the body read piece by piece from the request's stream, within 2,000,000 bytes, the proxy's own bound on the API's routes, refused by the length it says before a byte is read and once more than that has come, 413; its signature, `sha256=` in lower case and 64 hexadecimal digits in either case, the HMAC-SHA256 of the bytes as they came with the app's secret as the key, compared as bytes in constant time, missing, malformed or wrong 403, with one warning; then, parsed from the same bytes, a body that isn't a JSON object, 200 with a line, since Meta would deliver it again and again; and each message it holds, in its order, kept in a transaction of its own and its chat woken, before the answer, 200 and an empty JSON object. Deliveries are taken in one at a time in the process: two at once that each made the same new chat would break on the chat's key, one message lost. What a new chat the new guests' limit refused is told is sent once the next delivery may be taken in, before the 200: no call to Meta holds that up. Postgres or Valkey away while a message is kept, 503, and nothing waits inside the request; an error of Actio's own while one message is kept passes that message over with one line, its kind and its line, and the others are kept, and one while the delivery is read passes it over, each answered 200, since it would break at each delivery. The route takes no session, no key and no limit, and its body is no `Body`, the second of the API's beside a document's upload. A request with neither `Origin` nor `Sec-Fetch-Site`, as Meta's servers send it, passes the check against other sites' pages, and one a page of another site sent is refused before the route.
- **What is read of a delivery** (`whatsapp.read`, pure, which nothing makes raise): of a payload whose `object` is `whatsapp_business_account`, each change whose `field` is `messages` for the installation's number, `metadata.phone_number_id`, since an app may be subscribed for several; each message's sender, `from_user_id` where it is a string, else `from`, the phone number, taken only where it is 1 to 200 of `[A-Za-z0-9.+_-]`, since it goes into a request and a row; its id; and its text, for a `text`. Passed over, nothing kept and nothing answered: a message of a group, which carries `group_id`; a reaction, a system notice, an edit and a revoke, which no person waits to have answered; a message without a sender's id, or without an id of its own of 1 to 1,000 printable characters (`MESSAGE_ID_AT_MOST`), since that id goes into a row, and into a read receipt's request; Meta's are a few dozen. Any other type, a picture or a voice note, is answered that only text can be read, as Telegram's photo is. A `failed` status is one warning, Meta's error code alone, a whole number, or `unknown`; nothing of a status is kept.
- **The chat** is a guest of its own, as a Telegram chat is, on the same tables, its channel `whatsapp`, which migration 0029 adds to the check of `channel_chats`, its account the number's id, and its id there the person's business-scoped user id, or their phone number where Meta gives none. Where Meta gives the user id, the phone number it gives too is stored nowhere. The guests' sweep deletes a chat with all it has 30 days after its last message.
- **Answering** is `actio.channels.replies`', as for Telegram, which is told where the number's `Replies` is made what the channel can do, so that it asks no channel's name: the number draws nothing, so a model's words are sent as it wrote them, by the plain texts' rule, cut into parts of 4,096 UTF-16 code units, which are never more than 4,096 characters; it shows no draft, so there is no Stop; and it is told every 20 seconds that an answer is being written, by a read receipt of the message being answered with the typing indicator, which WhatsApp shows for 25 seconds or until the answer comes.
- **A text** is a `POST` of JSON to `https://graph.facebook.com/v27.0/{phone_number_id}/messages` with the token in `Authorization: Bearer`: to a business-scoped user id, which holds a period, as `recipient`, with no `to`, and to a phone number as `to`, with no `recipient`, since Meta takes `to` where both are given; with `preview_url: false`, so that no link a model wrote is rendered on anyone's behalf ([ADR 0074](0074-once-something-from-the-web-was-read-read-page-reads-only-an-address-that-was-given.md)'s reasoning, ADR 0077).
- **A failure is a kind,** told by Meta's error code first, as its documentation says to, and by the status where no code can be read, whose text is the kind alone, with nothing chained to it: too fast, 429 or the codes of a rate limit, which waits 6 seconds, since Meta names no wait and one chat takes a message every 6 seconds, and sends again; away, a 5xx, no answer, an answer that isn't Meta's or the codes of its own failure, tried again as a Telegram send is; not allowed, the token, a permission or the account refused, or an error of type `GraphMethodException` whatever its code but a rate limit's, the number's id unknown to Meta or out of the token's reach, which says nothing of the message, as seen, which leaves the message waiting, with one line at `error` that names the token's and the number's variables and Meta's code, since an answer settled while the account is blocked would be lost, said once until Meta takes a call of the number's again, which is said once at `info`, since while it lasts every call is refused, a message's tries and its read receipts; and refused, any other 4xx with a code, a parameter refused, an `OAuthException` of code 100, among them, as the 24 hours over, which settles the message with `replies`' line, the status, and the client's, Meta's code.
- **The log** says ids of Actio's, kinds, statuses and Meta's error codes alone: never a text, a name, a phone number or a person's id, the token, the app's secret, the verify token, a challenge, a message's id on WhatsApp, or the text of Meta's error, which quotes the id that was asked, as seen. The web server's access line writes a request's path with its query, which a verification's is, the verify token and the challenge in it: at the webhook's path, and at it with a last `/`, a second filter on the access handler writes the path alone, `actio.api.request_ids.QueryLeftOut`, and every other path's line is as the web server writes it.

## Consequences

- **Easier:**
    - a person can write to the installation from WhatsApp, the chat most people have, without an account of the page, and is answered from the installation's knowledge base, as on Telegram;
    - a second channel took no change of `inbox`, of the tables but the check, or of what a chat's message becomes; what both channels share is written once, and the next channel finds it.
- **Harder:**
    - the installation must be reachable from the internet, with a valid certificate, for as long as the channel is on;
    - Meta's forms and codes are read in its documentation, and nothing of them was tried: the first real round trip may find something this record didn't.

### What it leaves

- **the answer's Markdown goes as the model wrote it,** asterisks and all, since WhatsApp draws its own marks, not Markdown;
- **no guide page yet** says how a number is set up, in Meta's dashboard and in `.env`;
- **nothing was measured against Meta:** the version, the forms, the codes and the limits are as its documentation read on 2026-12-18 and 19;
- **buttons, lists, templates, pictures, voice notes, groups, reactions and a burst of messages answered as one** are not taken; a picture or a voice note is answered that only text can be read; a person who takes a chat over is a later step;
- **every question a model answers is marked read,** with the typing indicator, and a person can't turn that off;
- **the installation is reachable from the internet,** and so is everything else behind the same address, the page, the API and the gateway, unless whoever sets it up routes the webhook's path alone to it;
- **the verify token travels in an address's query:** the API's log leaves it out, and the shipped proxy writes no access log, but whatever stands in front of the installation, a tunnel or another proxy, sees the query and may write it down. It is a secret of little worth: it proves the address to Meta, and opens nothing;
- **a delivery between 2 and 3 MB is refused,** by the proxy, each time Meta sends it again: Meta says a delivery can be up to 3 MB, and the API's routes take 2;
- **a signed delivery replayed after its chat was swept is answered again,** as a new chat's: the signature has no time in it, and only Meta's 24 hours, after which no answer but a template is taken, bound it;
- **an answer may be sent twice** after a crash between its send and its settling, as on Telegram: Meta has no key against it;
- **one process answers the webhook:** deliveries are taken in one at a time in a process, and two API processes behind one address would each make a new chat of the same person's first two messages at once, one of them lost, as two would poll one Telegram bot;
- **a message Meta says later it couldn't deliver** is a line in the log: its question is settled already, and nothing tells the person;
- **the person told that too many new people are writing loses that message,** as on Telegram.

### How to reverse it

Unset any of the four settings: the webhook answers 404, and nothing else changes. In the code: `actio.api.whatsapp` and its router in `actio.app`, with `_number` and the number's lines in the lifespan; `QueryLeftOut` in `actio.api.request_ids`, with its filter in `cli._log_config`; `actio.channels.whatsapp`; `whatsapp` of `models.Channel`, with migration 0029 down, which fails while a WhatsApp chat is kept, as the migration says; the four settings and their lines in `compose.yaml`, `compose.e2e.yaml`, `scripts/with-dev-env.sh` and `.env.example`; the webhook's exception in `test_unstorable.py`; `draws`, `drafts` and `typing_every_s` of `Replies`, the message's id of `Sender.typing` and `inbox.Waiting`, which Telegram can keep; `actio.channels.arrivals` and `actio.channels.calls`, which Telegram can keep too, or take back into `telegram`, with the import contract's modules; the rule in `conventions/api/channels.md` with its opening words in `apps/api/AGENTS.md`; and the tests that hold them.

## Measured

Nothing was measured against Meta: on 2026-12-18 Meta refused the maintainer's access token, and no delivery, verification, text or read receipt was tried.

Read in Meta's documentation on 2026-12-18 and 19, under `developers.facebook.com/documentation/business-messaging/whatsapp/`, and not measured: the Graph API's newest version, `v27.0`, of 2026-11-04, which works for two years at least; the verification and its answer; the signature, of the payload as sent, compared after `sha256=`; that a delivery not answered 200 is delivered again over 7 days, of up to 1,000 updates and 3 MB, late or out of order; a delivery's form, its business-scoped user ids since April 2026, its types, its statuses and its errors; a text's form and its 4,096 characters, `recipient` for a user id and `to` for a phone number, `preview_url`; the read receipt with the typing indicator, shown 25 seconds at the most; the 24 hours after a person's last message; and the error codes, by which an error is to be told rather than by its status. The documentation names no `Retry-After`, no time within which a delivery has to be answered, and doesn't say how a text's characters are counted.

Seen by the supervisor's probe on 2026-12-18, the only answers of Meta's: a made-up token, `401` with code 190 and a `www-authenticate` header; no token, `400` with code 100, whose text quotes the id that was asked, which is why no error's text reaches the log; and the maintainer's own token, blocked that day, `400`, `{"error": {"message": "API access blocked.", "type": "OAuthException", "code": 200, "error_subcode": 5258005}}`, the one answer to the installation's own account, which a test of this step answers with and takes for not allowed, though its status is neither 401 nor 403: the code decides.

Measured on 2026-12-18, on the tree as committed, none of it against Meta's own account:

- **through a real server,** a throwaway stack of the end-to-end stack's shape with the channel on and made-up settings: a verification with the verify token was answered 200, its challenge as plain text, and one with a guess 403; a delivery with no signature, and one signed with another secret, 403; a signed delivery of one text, sent twice, 200 in 16 ms and 19 ms, one row, one turn, the chat named by the user id, and no row of the database held the phone number the delivery also gave. The text it then sent went to Meta's Graph API with the made-up token, which answered as above, code 190: one line at `error`, said once over the tries that followed, and the message waiting. The server's access lines of the webhook held the path alone, and no line of the log held the token, the secret, the verify token, the guess, the challenge, the person's ids, the message's id, its text or the text of Meta's error;
- **the server before the route:** uvicorn 0.54.0, with either of its parsers, refuses a `Content-Length` of more than 20 digits itself, 400, so that the route's reading of that header never meets one Python can't make a number of;
- **what nothing may make raise:** `read`, the kinds of a failure, the verification and the signature's check, each at 30,000 made-up examples beside the suite's own, raised nothing; a delivery of 10,000 messages was read in 9 ms, and a signature's header of a million characters refused in under a hundredth of one;
- **the checks' own worth:** of 105 mistakes planted in a copy of the tree, one at a time, the tests caught 99 at first. The six they let through, a message's id of any length or with a line's end in it, a text read of a picture that carried one, the shared lines under another logger's name, the table model's own check, and the number not told of the stop signal, each got a test, and were caught then.

## Revisions

### 2026-12-20: a chat is the phone number where Meta gives one, and what a delivery passes over is counted in the log

**A chat is known, and sent to, by the person's phone number where a delivery has one, and by their business-scoped user id where it hasn't; and a delivery whose messages are passed over says so in the log, in counts alone.** Meta's own service was met for the first time on 2026-12-20, with the maintainer's own test number: it refused a text sent to the user id, and took the same text sent to the phone number.

#### What no longer holds

- Under "Decision", of **What is read of a delivery**, "`from_user_id` where it is a string, else `from`": it is `from` where it is a string, else `from_user_id`. Of **The chat**, "its id there the person's business-scoped user id, or their phone number where Meta gives none", and "Where Meta gives the user id, the phone number it gives too is stored nowhere": it is the other way round.
- Under "Decision", of **What is read of a delivery**, what is passed over is still kept nowhere and answered by nothing, and is now counted in the log.
- Under "Consequences", "Meta's forms and codes are read in its documentation, and nothing of them was tried", and under "What it leaves", "nothing was measured against Meta": what is under "Measured" below was seen.
- Under "Measured", "Nothing was measured against Meta"; and of the run through a real server, "the chat named by the user id, and no row of the database held the phone number the delivery also gave": the other way round now.

#### Why now

Nothing could be tried on 2026-12-18: Meta refused the maintainer's access token (under "Measured" above). Meta took it again on 2026-12-20, and the first real deliveries came that day. They showed two things this record hadn't foreseen. A test number, where every installation starts, writes only to the numbers on its list of recipients, which knows phone numbers: it refused each text sent to a user id as `recipient`, the API's own three answers among them, each message settled and its answer lost. And one delivery, shortly after the WhatsApp account was subscribed to the app, was answered 200 and left no line in the log, so that what it held can't be known: a delivery whose messages are passed over said nothing of them.

#### Options considered

What the choice had to fit, beside what was seen (under "Measured" below), as read in Meta's documentation on 2026-12-18 (`business-scoped-user-ids`, `webhooks/reference/messages`): `from_user_id` is always included; `from` is included always for a person without a username, and for one with a username if the phone number is available, which it is for 30 days after a message to or from the number, or while the person is in the account's contact book; a user id is made anew when a person changes their number; and where a send has both `to` and `recipient`, `to` wins.

1. **The user id as the key, sent to as `recipient`** (this record as it stood): a test number refuses it, code 131030, and a test number is where every installation starts.
2. **The user id as the key, and the phone number kept beside it to send to:** a column and a migration on tables both channels share, for one channel; it stores the phone number too; and it buys little, since Meta makes a new user id when a person changes their number, and sends the number for 30 days after a message, which is as long as a chat is kept.
3. **The phone number where there is one, else the user id** (chosen): no table changes, and the id a chat is kept under is the one a send is taken with.

#### Decision

- **The chat's id** (`whatsapp.read`): `from`, the phone number, where it is a string, else `from_user_id`, the user id, where it is one, either taken only in the form it was taken in before, 1 to 200 of `[A-Za-z0-9.+_-]`. A `from` that is a string not of that form passes the message over, and is never taken by the user id instead, as a user id of another form was never taken by the phone number before. A text goes by the rule it went by: to an id with a period, a user id, as `recipient` with no `to`, and to any other as `to` with no `recipient`. No table, migration, route or setting changed.
- **Its price:** where Meta gives both, the phone number is now stored, as the chat's id (`channel_chats.external_id`), and the user id nowhere; it is deleted with the guest, 30 days after the chat's last message, and stays out of every line of the log. A chat made under the old key isn't found again, so the person's next message makes a new chat, a new guest: no released version has the channel. And a person whose number stops coming, or starts coming, between two messages is a second chat.
- **What is passed over is counted** (`whatsapp.Delivery`): `for_another_number`, the messages of a change of the `messages` field for another number than the installation's, or whose metadata can't be read, and `passed_over`, the number's own that `read` passes over, a group's, one of a type no person waits to have answered, and one without a sender's id or an id of its own that can be taken, so that every message object of such a change is read or counted, once. `take_in` says each that isn't zero in one line, after the delivery is read: the first at `warning`, which names the number's variable, `ACTIO_WHATSAPP_PHONE_NUMBER_ID`, since with a wrong id there every delivery is passed over, no send is ever tried, and nothing said so; the second at `info`. Each holds its count and words of Actio's alone: never an id, a phone number, a type as Meta wrote it, or anything else of the payload. A delivery of statuses alone, and one whose every message is kept, says neither. `read` stays pure, and raises nothing.

#### What it leaves

- **no reply was seen on a phone:** the texts the test number took failed later, by a status, the account locked for sending until Meta has verified a business, which is not Actio's to change;
- **whether a number that is no test number takes a user id as `recipient`** wasn't seen: a person with a user id alone is still sent to so;
- **the signature of a delivery with a character outside ASCII** wasn't seen: none held one, so that the signature is of the escaped bytes is still as read;
- **a chat made under the old key** isn't found again: its person's next message is a new chat, with a new guest, and the old one is swept with its guest;
- **an app subscribed for several numbers is warned at each delivery for another of them,** in words that speak of a wrong setting, though nothing is wrong there: Actio answers one number, and can't tell another number's delivery from its own under a wrong id;
- **a delivery of statuses alone for another number says nothing still:** the counts are of messages.

#### How to reverse it

In `whatsapp._incoming`, take `from_user_id` first and `from` after it, as before: the chats made under a phone number are then not found again, as the old ones aren't now. The counts are `for_another_number` and `passed_over` of `Delivery`, with their two lines in `WhatsAppNumber.take_in`; and with them go the docstrings and the rule in `conventions/api/channels.md` that say so, and the tests that hold them.

#### Measured

On 2026-12-20, from the recorded deliveries, the probe's output and the API's own log. Times are UTC. The account is the maintainer's own test number, Graph API `v27.0`.

- **A delivery's form is as the documentation says.** Three texts of one person were delivered: `object`, `entry[].changes[]` with `field: "messages"`, `metadata.phone_number_id`, `contacts[]` with `wa_id` and `user_id`, and each message with both `from`, the phone number, 12 digits, and `from_user_id`, two capitals, a period and 16 digits, an `id` of 62 characters, `timestamp`, `type: "text"`, `text.body`.
- **The signature fits real deliveries:** five deliveries of Meta's were taken (200), each with `X-Hub-Signature-256`, and each also with `X-Hub-Signature`, the SHA-1 one, beside it. None held a character outside ASCII: whether the signature is of escaped bytes is still not seen.
- **The same text sent both ways by a probe, one after the other:** with `to`, the phone number: 200, accepted; with `recipient`, the user id: 400, code 131030, `OAuthException`, "Recipient phone number not in allowed list". The API's own three answers, sent to the user id as `recipient`, were refused the same way (`Meta refused a text (code 131030)`, three lines): each message settled, its answer lost. A test number writes only to the numbers on its list of recipients, and that list knows phone numbers.
- **The texts accepted with `to` failed later, by a status:** `statuses[]` with `status: "failed"`, `recipient_id`, the phone number, and `errors[0].code` 131031, the account locked. The log's line was `a message wasn't delivered (code 131031)`, twice. No reply was ever seen on a phone: the account may not send until Meta has verified a business, which is not Actio's to change.
- **The read receipt with the typing indicator works:** the person's ticks went blue and the indicator showed.
- **Meta's verification of the address passed** (12:08:20), and delivered nothing: the WhatsApp account had to be subscribed to the app by a call of its own (`POST /{account}/subscribed_apps`, 12:39). The first three messages, written at 12:41:00, 12:46:17 and 12:46:51, arrived together at 12:48:00 to 12:48:03.
- **One delivery shortly after the subscription was answered 200 and left no line in the log:** what it held is not known.

On the tree as committed, none of it against Meta:

- **through a real server,** a throwaway stack of the end-to-end stack's shape with the channel on and made-up settings: a signed text of a made-up person with both ids, then one of the same person with the phone number alone, were one chat, named by the phone number, and no chat's id held the user id; a text of a person with a user id alone was a second chat, named by it. A delivery of two texts for another number left one line at `warning`, with the count and the variable's name, and one of a reaction, a group's text and a text whose phone number held a space one line at `info`, with the count, three; a delivery of statuses alone left none. No line of the log held a made-up id, number, text or type;
- **the checks' own worth:** of 30 mistakes planted in a copy of the tree, one at a time, in who a chat is, how a text is addressed, what is counted and what the two lines say, the tests caught all 30. The old order of the two ids, planted again with the app's tests alone, failed 20 of those tests, the one that looks for the user id in every row of the database among them.

### 2026-12-20: the Graph API's address is a setting, and a stand-in for Meta tries the channel without Meta

**Where the number's texts and read receipts are asked is a fifth setting, `ACTIO_WHATSAPP_API_URL`, which, unset, is Meta's Graph API, as before; and a stand-in for Meta, `scripts/whatsapp_stand_in.py`, run by `make whatsapp-stand-in`, delivers a line a person types to a running stack's webhook as Meta delivers a text, signed as Meta signs one, and takes and prints the texts and read receipts the API sends back.** The sending half of the channel is shown on the installation's own machine, since it can't be shown on a phone.

#### What no longer holds

- Under "Decision", of **A text**, the address written out, `https://graph.facebook.com/v27.0/{phone_number_id}/messages`: Meta's address is now the default, and the settings may name another in its place.
- Under "Decision", of **The settings**, "four": four turn the channel on, as before, and a fifth beside them says where the number's texts and read receipts are asked, and turns nothing on.
- In the first revision's "What it leaves", "no reply was seen on a phone" holds still; in its place, the replies were seen at the stand-in (under "Measured" below).

#### Why now

The first revision saw Meta take a text and fail it seconds later, code 131031: the maintainer's test account may not send until Meta has verified a business, and there is none to verify. So no reply of the channel was ever seen, and none can be on that account. The guide page this record left for later needs a way to try the channel that whoever reads it can walk without an account at Meta; and the next step, an answer's Markdown in WhatsApp's own marks, needs the replies as they are sent, to paste into a real chat and see them drawn.

#### Options considered

What the choice had to fit: the channels' transport uses no proxy of the environment and trusts only the machine's own authorities (`calls.direct`), and the client asked one address, a constant.

1. **The address a setting, Meta's by default** (chosen): one constant becomes a default, and a stand-in is reached by the process as it is deployed, in its container, through its real transport.
2. **A transport handed in, as the tests hand one:** it reaches no running stack.
3. **The environment's proxy (`HTTPS_PROXY`):** the channels' transport uses none, on purpose, and a stand-in would need a certificate the machine trusts.
4. **A name in the container's hosts file for `graph.facebook.com`:** the same certificate, and nothing in the settings would say it.

And for the stand-in itself:

1. **A script in the terminal** (chosen): `scripts/whatsapp_stand_in.py`, beside `preflight.py`, typed and tested as it is; what it prints, the reply as it was sent, is what the next step pastes into a real chat.
2. **A package with a container,** a second `fakellm`, with its image, its contracts and its place in the end-to-end stack: much more, for a tool a person runs by hand.
3. **A web page:** a page to write and to test, for what a terminal shows as well.

#### Decision

- **The setting:** `whatsapp_api_url`, `ACTIO_WHATSAPP_API_URL`, from `WHATSAPP_API_URL` in `.env`. Unset, empty or blank, `None`, and the client asks `whatsapp.API`, Meta's, as before, to the character. Set, an address alone, `http://` or `https://`, a host with or without a port, no path, no query, no fragment and no user's name or password, its last `/` taken off; anything else is refused at the start, as a wrong `searxng_url` is, an address without a host and one whose port is no port among it. It is none of the four: alone it turns nothing on, and it is never named among those missing. `compose.yaml` gives it to the API alone, `compose.e2e.yaml` sets it empty whatever the shell holds, `scripts/with-dev-env.sh` exports it as it does the four, and `.env.example` shows it commented out, with what it is for and that a real number leaves it unset.
- **The client:** `Setup.api`, the setting or else `API`, which `_number` hands the client it makes, `WhatsApp(…, api=…)`, the address of every call; `API` stays, the default.
- **The warning:** where the channel is on and the setting is set, one line at `warning`, once, at the app's start (`setup_of`), names the variable, `ACTIO_WHATSAPP_API_URL`, and says that the number's texts and read receipts go to the address there and not to Meta. Never the address itself: the log's rule for the module is unchanged.
- **The stand-in** imports nothing of Actio: it is Meta's side, written apart, with its own HMAC and its own JSON, and its tests hold it to the product's reader, its signature's check and its client. It reads, from the environment alone, to which its target adds `.env` as `make preflight`'s does, the app's secret, the number's id and the verify token, and never the access token; one of those three missing ends it with status 2 and their names. It starts only where `WHATSAPP_API_URL` names its own port, 8098 unless told otherwise, before it listens or asks anything, since without that the stack would answer the made-up person through Meta with the access token `.env` holds; the host isn't compared. It listens on `127.0.0.1` unless told otherwise, then asks the webhook Meta's verification, and goes on only where it was answered with its challenge. A line typed is one delivery of a text in the form Meta delivered three, its non-ASCII characters escaped as `\uXXXX`, both of Meta's signature headers and its `User-Agent`; what the webhook answers is said only where it isn't 200. It takes the number's messages at any version of the Graph API, a text, printed as sent, but that a control character other than a line break or a tab is written as its code, so that nothing a model wrote steers the terminal, and a read receipt, each answered as Meta answers, and refuses anything else as Meta refuses it, 400. It never prints the token it was sent, the app's secret or the verify token. Ctrl-D ends the typing, and Ctrl-C the stand-in.

#### What it leaves

- **no reply was seen on a phone, still:** a reply is seen at the stand-in alone;
- **the stand-in's answers are written from Meta's documentation,** and from the one answer of a send that was seen; that a send to a user id is answered with the contact's `user_id` and no `wa_id` is as read;
- **it sends no status,** so a message is never said to have failed; no picture, voice note or group's message; and it takes any access token that isn't empty;
- **with the address set, nothing is asked of Meta,** and the access token goes to whatever listens there: a real token has no place in that `.env`, and the API's log says at each start that the address is set;
- **the guard reads `.env`, not the running stack:** a stack that wasn't started again since the address was put in `.env` still answers through Meta, with the token it was started with, and the guard and the verification both pass; nothing the stand-in can ask tells it where the stack sends without a send. The stand-in's line at its start says so, and the API's log says at each start when the address is set. And `make dev` reads `.env` over the shell, where the stand-in's target reads the shell over `.env`: an address the shell exports and `.env` sets empty passes the guard, while the API asks Meta;
- **the verify token goes to whatever address `--webhook` names,** in its query, as Meta's verification sends it: at another path of the stack than the webhook's, the API's access line writes it;
- **on Docker Engine on Linux nothing of it was tried:** whether the API's container reaches a server on the host that listens on `127.0.0.1` alone wasn't measured; where it doesn't, the stand-in under `make up` would need `--host 0.0.0.0`, and whoever reaches its port then reads the replies;
- **the stand-in's server gives a request no time limit:** a client on the machine that names a body's length and sends less holds one of its threads until it lets go; and a method the server's library doesn't know is answered by the library, 501, with no line;
- **what the stack sends is printed while a person types,** and the two may interleave in the terminal;
- **the answer's Markdown still goes as the model wrote it:** that is the next step's.

#### How to reverse it

Unset `WHATSAPP_API_URL`: the client asks Meta, as before. In the code: `whatsapp_api_url` of `Settings`, with its place in `_blank_is_none` and `_a_host_alone`; `Setup.api`, `API_VARIABLE` and the warning in `setup_of`; `api=` of `WhatsApp`, which `_asked` uses, and of `_number`; the setting's lines in `compose.yaml`, `compose.e2e.yaml`, `scripts/with-dev-env.sh` and `.env.example`; `scripts/whatsapp_stand_in.py` with its tests and the target `whatsapp-stand-in`; the guide's part "Try it without Meta"; the rule in `conventions/api/channels.md`; and the tests that hold them.

#### Measured

- **From the API's container, `host.docker.internal:8098` reaches a server on this Mac that listens on `127.0.0.1` alone:** on 2026-12-20, on Docker Desktop with engine 29.10.2, `python3 -m http.server --bind 127.0.0.1 8098` on the Mac, asked from the API's container with `urllib`, answered. The API's service has `extra_hosts: host.docker.internal:host-gateway`, through the anchor `x-models`, so the name resolves on Docker Engine on Linux too; whether a server on a Linux host is reached there when it listens on `127.0.0.1` alone wasn't measured. On the Mac itself the name doesn't resolve: a natively running API, under `make dev`, asks `http://127.0.0.1:8098`.
- **Through a real stack,** on 2026-12-20, on the tree as committed, twice, each a throwaway stack with the channel on, its four settings made up and `ACTIO_WHATSAPP_API_URL` naming the stand-in, which was run as the guide says, `make whatsapp-stand-in`, its settings from the shell. Nothing was asked of Meta:
    - **of the end-to-end stack's shape, with the fake model:** with no address, and with another port's, the stand-in ended with status 2, and nothing listened; with no stack running, with another verify token, and at an address that is no webhook, it ended with its line each time. Two lines typed, a blank one between them, were two deliveries, each marked read with the typing indicator and answered with one text, printed with its Turkish letters, its emoji and its Markdown as sent. A second person was a second chat. A line signed with another secret was refused, 403, which the stand-in said. A text delivered while no stand-in listened was answered once one did, and nothing in the API's log said meanwhile that its send was being tried again. The API's log said the warning once, at the start; and no line of it held the address, a secret, a person's number, a message's id or a text, but for one that the look itself caused: Meta's verification asked at another path than the webhook's, whose query, the made-up verify token in it, the web server's access line wrote;
    - **of `make up`'s shape, with the shipped model and Velora Cycles' ten help pages as the knowledge base:** a question in Turkish about a return and one in English about the warranty were each answered from the pages, the turns taking 18 s and 8 s, and each printed as the model wrote it, its Markdown's asterisks among it; a request for a person, in Turkish, was answered with the rule's sentence, and no model was asked.
- **The guide's commands:** the filter was run as the guide says, Caddy 2.11.9 as a container with the guide's config, and asked a dozen spellings of paths. Without the `rewrite` line it answered 404 itself to six of them, the page and `/api/models` among them, passed on the webhook's own path, also with a letter of it escaped, and passed on four that weren't the webhook's path to the character, with a doubled slash, with capitals, and with `..`, plain and behind an escaped slash, each of which the API answered 404; with the line, before a recorder in the stack's place, everything it passed on was asked at the webhook's path to the character, with its query and its body as they came. The guide's two `curl` lines, asked of a recorder in Meta's place with made-up values, made the two requests the look of 2026-12-20 had made of Meta. The address for `make dev`, `http://127.0.0.1:8098`, rests on a test, in which the product's client asks the stand-in at `127.0.0.1` over a real socket: no stack was started with `make dev` for it.
- **The checks' own worth:** of 36 mistakes planted in a copy of the tree, one at a time, in the setting's form, where the client asks, the warning, the stack's files, the stand-in's guard, what it delivers and what it takes, the tests caught 33 at first. The three they let through each got a test, or a test changed, and were caught then: a text printed without the white space at its ends; a read receipt answered as a text is, which the product's client takes for done; and a Ctrl-C the run let out, which ended the whole test run and failed no test by its name.

### 2026-12-22: an answer's Markdown is written in WhatsApp's own marks

**A model's words are sent in the marks WhatsApp draws of a text, `*bold*` and seven others, written by Actio of the Markdown it reads, a part of an answer a text** ([ADR 0084](0084-an-answers-markdown-is-written-in-whatsapps-own-marks.md)). The client, the form of a text and of a failure, and what is sent of Actio's own are what this record says.

#### What no longer holds

- Under "Decision", of **Answering**, "the number draws nothing, so a model's words are sent as it wrote them, by the plain texts' rule": its `Replies` is told that it draws, and the longest part it draws, and only a part that can't be written in the marks goes so. That it shows no draft holds.
- Under "What it leaves", the first item, "the answer's Markdown goes as the model wrote it", and the second revision's last, that it still does: done by ADR 0084, which lists what is left. That no reply was seen on a phone holds still.

### 2026-12-22: several messages sent in a burst are answered as one

**A person's messages sent in a burst are one question, answered once, after the chat has fallen quiet** ([ADR 0085](0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md)), by the code that answers a Telegram chat. The webhook, the client and what is sent back are what this record says.

#### What no longer holds

- Under "What it leaves", of what isn't taken, "a burst of messages answered as one": done by ADR 0085.
- Under "Decision", of **Answering**, "a read receipt of the message being answered": of the newest of the messages answered as one, with which Meta's documentation says the earlier ones are marked read too, as read on 2026-12-18, not seen.

### 2026-12-25: the number's new chats have the channels' own limit

Under "Decision", "a new chat counted against the new guests' limit under the channel's name", and what "a new chat the new guests' limit refused" is told, name the limit of a visitor's address, `ACTIO_LIMIT_GUESTS_PER_ADDRESS`. Since this day a channel's new chats count against `ACTIO_LIMIT_GUESTS_PER_CHANNEL`, 30 an hour by default, the WhatsApp number's in a bucket of its own beside the Telegram bot's. What a new person past it is told is as it was. Why, and what an installation that had set the older limit for its number does: [ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md), revision of 2026-12-25.
