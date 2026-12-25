# 0033. API keys, made by their account and kept as their hashes

- **Status:** accepted
- **Date:** 2026-11-28

## Context

A request says who is asking in one way: a session's cookie ([ADR 0009](0009-sessions-in-the-database.md)). That suits a browser, which keeps the cookie and sends it by itself. A program that works for an account, as the developer gateway that Actio is to have will let one ([ADR 0020](0020-usage-limits-on-turns.md), revision "an account has a plan of its own"), has no browser: it needs something its owner makes once, puts into the program's settings, and sends with each request. ADR 0009 named it among what was to point at the same accounts: "the developer API keys".

What the choice had to fit:

- **A key lives far longer than a session,** and goes where a cookie never does: into a script, a shell's history, a program's settings. It leaks more easily, and a copy of the database must not be one more way to have it.
- **A session's token is kept as its SHA-256,** found by it in one statement, and its "last seen" time is written at most once a minute (ADR 0009). The same reasons hold for anything random that says who is asking.
- **Which plan an account has is one function's to say,** `Plans.plan_for`, read with the request, never kept between requests (ADR 0020, revision "an account has a plan of its own"). `actio.identity` and `actio.usage` don't import each other: what a plan says of keys meets a key in `actio.api`.
- **A request that changes something, from a page of another site, is refused** (ADR 0009): a browser sends a cookie by itself, and never a key.
- **The API describes itself** (`/api/docs`), and its description can say how a key is sent, so that the page of docs can send one.
- **One person maintains it:** no new dependency, and no new setting.

## Options considered

**How a key is kept:**

1. **As it is.**
    - Pro: it could be shown again.
    - Con: a copy of the table is every key.
2. **As a fast hash, SHA-256.** Chosen.
    - Pro: found by its hash in one indexed read, as a session's token is.
    - Pro: a key drawn at random, of 256 bits, leaves nothing to guess faster: a slow hash protects what people choose, and nobody chooses a key.
    - Con: a key that people chose, or a short one, would be guessed from its hash. So nobody chooses one, and none is short.
3. **As a slow hash, as a password is (Argon2id).**
    - Pro: a weak key would be slow to guess from its hash.
    - Con: 60 ms and 64 MiB at every request ([ADR 0010](0010-accounts-with-a-password.md)), for a key that isn't weak.
    - Con: a salted hash can't be looked up by its value: the key would have to be found by another part of it first, and then checked.

**How a key is found:**

1. **By its hash,** unique in the table. Chosen.
    - Pro: one statement, which reads the key with its account's row, as a session's does.
2. **By its prefix, and the rest compared.**
    - Pro: works with a slow hash.
    - Con: the prefix has to be unique, and the comparison written to take the same time whatever it finds. With a fast hash, nothing is gained.

**What revoking is:**

1. **The row deleted.** Chosen.
    - Pro: nothing more is asked at each use, and a revoked key is answered as a key that never was.
    - Con: nothing is kept of it.
2. **The row marked.**
    - Pro: the list could say which keys there were, and when each was revoked.
    - Con: every use has one more thing to check, which a mistake could leave out, and the rows only grow.

**What a plan says:**

1. **Nothing: every account may make keys.**
    - Con: whoever runs an installation can't keep keys to the accounts they choose, and every account could make any number.
2. **Yes or no.**
    - Con: an account allowed keys could make any number of rows.
3. **A number, from 0 to 100.** Chosen.
    - Pro: says yes or no, and bounds the rows.

**What takes a key now:**

1. **Nothing.**
    - Con: a key that nothing takes can't be tried, and nothing shows that it is recognized as built.
2. **A route by which a key says what it is.** Chosen.
    - Pro: recognizing a key is built and tested whole, through the API and from `/api/docs`, and a key can do nothing else.
3. **Every route a session can call.**
    - Con: a key would make and revoke keys, change the password and read every conversation: one that leaked would be a session that never ends.

## Decision

**An account makes API keys in its session, and sees each one whole once. A key is kept as its SHA-256, found by it, and recognized in one place. Revoking deletes its row. The account's plan says how many keys it may have, asked when a key is made and at every use of one. One route takes a key: `GET /api/key`, which says what the key is.**

**The key** (`actio.identity.keys`):

- `act_`, then 8 characters, then `_`, then 43 characters: 56 in all. Both runs are digits and ASCII letters, 62 of them, drawn with `secrets`. The 43 are a little over 256 bits. With no `-` or other sign in it, a double-click selects the whole key.
- Its first 12 characters, `act_` and the 8, are its **prefix**: what a list shows, so that whoever holds a key can tell which row it is. It is no secret, and need not be unique.
- A text that isn't of this form is no key: it is answered without asking the database.

**The table,** `api_keys` (migration 0016): `id`, `user_id`, deleted with its account and indexed, `name`, `prefix`, `key_hash`, the SHA-256 of the whole key, 32 bytes, unique, `created_at`, and `last_used_at`, empty until the key is used. No column holds the key or its 43 characters, and none holds scopes, an expiry or a revocation.

**The rules,** in `actio.identity.keys`, which knows nothing of HTTP or the plans, never commits, and takes the time as `now`:

- **making a key** holds the account's row until the transaction ends, counts its keys, and refuses when it has as many as it may have, as its caller says. Two keys made at once are counted one after the other, and the second sees the first;
- **an account's keys** are listed oldest first;
- **revoking** deletes the row, by the key's id and the account's id in the statement itself, and says whether there was one;
- **recognizing** a text at `now` is `None` for a text that isn't of a key's form, with no query, and for one no row has. Otherwise it is who holds the key, from one statement that reads the key with its account's row. `last_used_at` is written at most once a minute, as a session's `last_seen_at` is. A key is an account's: no route gives a guest one, and a key that a guest's row was given by hand is nobody's, answered as one that isn't known.

**What a plan says,** `api_keys` in a `[plans.<name>]` table: how many keys an account on the plan may have at once, a whole number from 0 to 100. Left out, or 0: none. Unlike the plan's three limits, leaving it out gives nothing. The shipped plans file and the example's give `dev` 10, and `guest` and `free` none. A guest never has a key, whatever its plan says: that rule is the routes', not the file's, so a file with one plan for guests and accounts is still right.

- **The plan is asked when a key is made, when the keys are listed, and each time a key is used,** through `Plans.plan_for` and nothing else (`keys_allowed` in `actio.api.dependencies`). So the keys of an account taken off its plan stop working at their next request, are still listed and can be revoked, and work again when it is put back. An account on a plan the file doesn't have has the accounts' plan here too.

**The routes** (`actio.api.keys`):

| Route | Takes | Answers |
|---|---|---|
| `POST /api/keys` (`make_key`) | a session; a body with `name`, 1 to 64 characters without the spaces around them | 201, with the key's row and `key`, the whole key, this once |
| `GET /api/keys` (`list_keys`) | a session | `keys`, oldest first, and `at_most`, how many the account's plan allows: 0 for a guest and for a plan with none |
| `DELETE /api/keys/{key_id}` (`revoke_key`) | a session | 204; 404 for a key that isn't the account's, or isn't there |
| `GET /api/key` (`get_key`) | a key | what the key is (its id, name, prefix, `created_at` and `last_used_at`), whose (the account's id and address), and on which plan (its id and title) |

- **The first three take a session, never a key:** a key can't make, list or revoke keys. Two keys may have the same name.
- **Making a key refuses,** in this order and before anything is written: a guest, 403; an account whose plan allows none, 403, naming the plan by its title; an account that has as many keys as its plan allows, or more, 409, with the number and the plan's title.
- **A key is recognized in one place,** `CurrentKey` in `actio.api.dependencies`, beside `CurrentPrincipal`: the headers, then recognizing, then the plan, then the commit that keeps `last_used_at`. The key is taken from `x-api-key` or from `Authorization: Bearer`, the scheme in any case of its letters, without the spaces around it in either. Both there with the same key is that key.
- **`GET /api/key` refuses:** no key, 401; a text that isn't a key's form, or one no row has, 401, in the same words, since it may be mistyped or revoked; two different keys in the two headers, 401, saying so, though one of them works; a key whose account's plan allows none, 403, naming the plan. Each 401 carries `WWW-Authenticate: Bearer`. A session's cookie on the same request is not looked at: with a cookie and no key, the answer is 401.
- **No answer repeats a key that was sent.** The one member that holds a whole key, `key` in the answer of `POST /api/keys`, says that this answer is the only one that ever holds it.
- **The API's description** says both ways to send a key, as security schemes, so that `/api/docs` offers to send one ("Authorize"), and its introduction says what a key is, beside sessions.

**No whole key is written in any file of the repository,** made up or real: a test makes its keys when it runs, and a document writes `act_…`. The commit hooks scan for secrets, and refuse a key in some places and not in others (below, under "Measured"): the rule is the repository's own, and no hook holds all of it.

**Tests:**

- **the rules** (`apps/api/tests/test_keys.py`): a key's form, written in the test apart from the module's, and two keys that differ; its row holding its SHA-256 and its prefix, and no column the key or its last 43 characters; a key recognized with its account and its own plan; a key no row has, and texts of no key's form answered on a session that has no database behind it; a key on a guest's row, written by hand, recognized as nobody; `last_used_at` written at most once a minute; the number an account is told it may have, and fewer, as after a plan was lowered, with another account's keys not counted; an account's keys alone, oldest by when each was made; revoking by the account's id, and twice; the database refusing a second row with one hash, and deleting an account's keys with it;
- **the routes** (`apps/api/tests/test_keys_api.py`): a key made and shown whole once, never in the list; a name of 1 to 64 characters; a key recognized by each header alone, by `bearer` in lower case and in capitals, with spaces around it, beside another scheme, and in both headers; two different keys refused, whichever works; texts of no key's form refused by an app that has no database; a revoked key answered in the words of one that never was; another account's key left alone; a cookie that is no key, and a key that is no session, at each of the three routes; a key that works after a change of password and after a log-out everywhere; `WWW-Authenticate` on each 401, and no refusal holding the key that was sent; a guest, whose plan allows two here, refused and told 0, and a key given to a guest's row by hand answered as one that isn't known; a plan with none; the plan's number, reached and passed, and one key said as one; an account taken off its plan and put back, and one on a plan the file doesn't have; two keys made at once, one short of the plan's number, while the test holds the account's row: one made and one refused; `last_used_at` through the list, by the test's clock; and the description, with its two schemes;
- **the plans file's member** (`apps/api/tests/test_plans.py`): left out it is 0; 0, 1 and 100 are taken; −1, 101 and a word are refused, in one line; and the shipped files give `dev` 10, and the others none.

## Measured

On 2026-11-28, on the development machine, against the stack as `make up` runs it, through the proxy, with `curl`.

- **A request with a key costs what one with a session does.** 200 requests of each, one after the other and taking turns:

    | Request | Median | 95th percentile |
    |---|---|---|
    | `GET /api/me`, by a session's cookie | 4.6 ms | 6.0 ms |
    | `GET /api/key`, by a key | 4.6 ms | 6.1 ms |

- **A refusal costs no more.** Measured the same way:

    | Request | Median | 95th percentile |
    |---|---|---|
    | `GET /api/me`, with a cookie no session has | 4.8 ms | 6.1 ms |
    | `GET /api/key`, with a key of a key's form that no row has | 4.8 ms | 6.2 ms |
    | `GET /api/key`, with a text that isn't of a key's form | 3.1 ms | 4.0 ms |

    So whoever tries keys costs the server what whoever tries cookies does, a hash and one indexed read, and less for a text that isn't of a key's form, which asks the database nothing. Nothing counts either.

- **On the running stack,** with an account put on `dev` by `make plan`:
    - a key was made, of 56 characters in the form above. Its row's `key_hash` was the key's SHA-256, worked out apart with `shasum`, and the row, read whole, held neither the key nor its last 43 characters;
    - the key was recognized by each header, and by both at once;
    - no key, a cookie alone, a text of no key's form, a key no row has and two different keys were each answered 401, with `WWW-Authenticate: Bearer` and in the words above, and no refusal's body held the key that was sent;
    - the key alone was answered 401 at the three routes that take a session, and at `GET /api/me`;
    - with the account taken off `dev`, the key was answered 403 at its next request, and was still listed, with `at_most` 0. Put back, it was answered 200;
    - revoked, it was answered 401, and a second revoke 404;
    - the logs of the API, the worker and the proxy over that time, 1,076 lines, held neither the key nor its prefix.
- **From `/api/docs`, in Chromium, logged in to the account:** `POST /api/keys` made a key with the browser's session. Before "Authorize", `GET /api/key` went out with neither header, and was answered 401. With the key in the dialog's first box it went out as `Authorization`, and was answered 200; in the second, as `x-api-key`, 200. After the key was revoked, 401.
- **The commands of the "API keys" section of the getting-started page** were run as they are written there, from signing up to revoking the key.
- **What the commit hooks catch of a key,** tried with the hooks' own gitleaks, 8.30.1, on a made-up key of this form, in a folder outside the repository:
    - refused after `curl --header "Authorization: Bearer …"`, by its rule `curl-auth-header`;
    - let through as an assignment in Python, in a JSON answer, and after `x-api-key:`;
    - `act_…` and a prefix alone are let through, as they should be.
- **Fifty-eight mistakes were planted,** one at a time, in a scratch copy of the tree: in a key's form and in what is kept of it, in when it was last used, in whose keys are counted, listed and revoked, in the hold on the account's row, in what a guest's row may have, in each refusal and its header, in how a key is sent, in the plans file's member and the shipped files, in the migration and in the description. Each fails a test. Of the fifty-six planted before the review, two had failed none: every account's keys counted against one account's number, and one key said as "1 API keys". Each got a test.

## Consequences

- **Easier:**
    - a program can say which account it works for, with a key its owner made, listed and can revoke;
    - a stolen copy of the database gives no key, as it gives no session;
    - a route that takes a key asks for `CurrentKey` in one line, and gets the 401 and the 403 in the shared format, with the plan asked;
    - whoever runs an installation decides who may have keys, and how many, in the plans file and with `actio plan`.
- **Harder:**
    - **a key is shown once.** Lost, it can't be read again: its owner revokes it and makes another;
    - **each use of a key is one indexed read,** and a write at most once a minute, as a session's is.
- **What it leaves:**
    - **no scopes:** a key can do one thing, so there is nothing to tell apart;
    - **no expiry:** a key works until it is revoked, or its account's plan allows none;
    - **no page:** keys are made, listed and revoked through the API, or from `/api/docs`;
    - **a key reads nothing of its account but what it is;**
    - **no limit of its own for a key:** nothing counts how often keys are made or tried. The plan's number bounds the rows, and a key of 256 bits isn't guessed: a session's cookie has no such limit either;
    - **a key outlives a change of password and a log-out everywhere,** and is revoked by itself;
    - **making one asks no password,** so whoever holds a session can make one;
    - **nothing is kept of a revoked key,** nor of what a key was used for beyond when it was last used.
- **How to reverse it:** routes that take a key depend on `CurrentKey`, as routes that take a session depend on `CurrentPrincipal`. Keys kept another way change `actio.identity.keys` and a column, with a migration; revoking by a mark is a column and one more condition in `recognize`. Keys taken out altogether are `actio.api.keys`, `CurrentKey` with `NO_KEY` and `keys_allowed`, `actio.identity.keys`, `ApiKey` and a migration that drops the table, which deletes every key, and `api_keys` in the plans files and `PlanEntry`, with their tests, then `make openapi`.

## Revisions

### 2026-11-28: an account's keys in its place on the page

"No page", under "What it leaves", is done: the account's place on the page, `/account` ([ADR 0019](0019-accounts-in-the-one-screen.md)), lists the account's keys, makes one and shows it whole once, and revokes one, through the three routes that take its session. The API didn't change.

**Why now, and not with the routes.** The decision built and measured the rules, the routes and the description whole first, and left a key to be made with `curl` or from `/api/docs`. Whoever an installation lets have keys is a person at a browser, logged in already, who needed a shell or the API's own page of docs for what is a box and three buttons.

**The decision: a last section of the account's place, which shows the keys as the API last listed them, makes a key and shows it in one selected box once, and revokes one after asking.** In `apps/web`: `components/account/api-keys.tsx`, and `lib/api-keys.ts` for what is read.

- **Where it is: last, after "Log out", headed "API keys".** Its list comes after the place is drawn, and a key just made and the form change its height. Last, nothing below it moves; above "Log out", it would move those buttons under the reader.
- **What it reads:** `GET /api/keys`, held under the session it was read in, as everything the page reads is (ADR 0019), under `["keys", holder]`. Only the account's own part of the place reads it: a guest at `/account` asks nothing, and nothing is asked before the page knows whose session it has. A reading that fails is said, with "Try again", and is never tried again behind the reader's back; the keys are read again whenever the window is returned to, which is how a key used meanwhile, or one made or revoked in another window, comes in.
- **The server is the truth about the keys,** as about the list of conversations ([ADR 0018](0018-the-list-of-conversations-is-the-servers.md)): the page shows them as the API last listed them, in its order, and inserts, takes out or sorts nothing. After a making and after a revoking, whatever was answered, they are read again. A refusal says that the list was out of date; an answer that never arrived may have made a key all the same, which the list then shows, to be revoked, or revoked one, which the list then no longer shows.
- **What the plan allows is the API's `at_most`,** said in words under the heading, after "An API key lets a program use Actio as this account.": "Your plan allows 2 at once."; "Your plan allows none."; and with keys still listed, as after a plan was lowered to none, "Your plan allows none now: the keys below are refused until it does." Where the form stands, the form while the account has fewer keys than that; at the number "You have as many keys as your plan allows. Revoke one to make another."; over it "You have more keys than your plan allows. Revoke some to make another."; and with a plan that allows none, nothing. The section doesn't name the plan: the usage meter does.
- **The list:** each key by its name, its prefix and `…`, in the page's monospace, when it was made and when it was last used, or "Never used", and a button "Revoke", named "Revoke “…”" for a screen reader, as a conversation's delete button is. A name of 64 characters without a space folds inside its row. A moment is said by a new function of `lib/time.ts`, `onDay`, by the reader's clock: "today at 2:30 PM", in the reader's hours as `atTime` says them, and any other day "on Nov 16, 2026", with its year and without a time, since a key may be months old. The list reads the clock once a minute, as the usage meter does.
- **The form:** one box, "Name", with what it is for under it, and "Make a key", "Making…" while it is sent, once however often it is pressed. The name goes without the spaces around it, and is held to the API's 1 to 64 characters first (`KEY_NAME_MIN` and `KEY_NAME_MAX` in `lib/account.ts`, held to the API's description by a test): none is "Give the key a name.", with nothing sent. The box is no password's and no address's (`autoComplete="off"`). A 422 that names `name` is "Use 1 to 64 characters." under the box, and the 403 and the 409 are the API's own words there, which name the plan; the keyboard goes on the box. Anything else is said in the section's notice.
- **A key just made stands where the form was,** from the answer of `POST /api/keys`, whatever the reading after it says: one read-only box, named "Your new key, “…”" and described by "Copy it now, and keep it as you keep a password: it isn’t shown again.", with "Copy" and "Done".
    - **All of it can be read at once:** a `textarea` of two rows, in the monospace, that breaks anywhere, so that the 56 characters stand whole in it in a window 320 px wide. The box is as high as what is in it (`field-sizing: content`): with letters larger than the browser's own, the key takes a third row there, and none of it is out of sight (below, "Measured"). The browser is told to leave it alone: no spelling, no filling in, no correcting and no capitals.
    - **When it appears, the keyboard is put on it, and all of it is selected.** So a copy by the keyboard works at once, in every browser and at every address (below, "Measured").
    - **"Copy" writes it with `navigator.clipboard.writeText`,** and a line under the buttons says "Copied.", with the keyboard put on the button by the page: WebKit puts it on no button that is clicked. Where the page has no clipboard, as at a plain http address other than localhost, or the browser refuses, the keyboard is put on the box with all of it selected again, and the line says "It couldn’t be copied for you. It is selected: copy it with your keyboard." The line is a `role="status"`, on the page and empty from the key's first draw. `document.execCommand("copy")`, which browsers keep for old pages, is not used: the selection is there for the keyboard already.
    - **"Done" takes it off the page,** its box and the state that held it.
    - **It is held in the state of the component that shows it, and nowhere else:** never in the cache of what the page read, the browser's storage, the address, the title, an attribute or the console. The section is drawn anew for each session, so the key is also gone when the account's place is left and when the session ends.
- **Revoking asks first, in the row's place,** as deleting a conversation does: a group named "Revoke “…”?", the key's name, "Revoke this key? Whatever uses it is refused from then on, and it can’t be brought back.", "Cancel", which takes the keyboard, and "Revoke", "Revoking…" while it is sent, the filled one, with its line where a system's own colours take the place of the page's. Escape is Cancel, and goes no further: around it, Escape puts away the list of conversations over a narrow window. Confirmed, the key is revoked once, the keys are read again whatever was answered, and its row goes when that reading says so, not before. A 404 is a key revoked already, in another window: done, and nothing is said. After any other failure, a key the reading no longer lists is revoked all the same, its answer lost on the way, and nothing is said of it; one it still lists stays, and the failure is said in the section's notice.
- **The section's notice** says what went wrong with the last making or revoking, or else with the last reading, with "Start a new session" for a session that ended, and otherwise "Try again" while the keys couldn't be read. One notice: a making refused because the session ended is followed by a reading refused for the same reason, which would say it twice.
- **Where the keyboard goes,** put there by the page each time, and never left to a click: on the key's box when it is made, and on the name's box when it wasn't, refused or failed; on "Copy" once it has copied; after "Done", on the name's box where the form is then, and otherwise on the section's heading, which can take it; on the heading too when the form gives way under the keyboard to a sentence or to nothing, as after a refusal whose reading says the plan's number is reached, and never when the keyboard is elsewhere by then; on the heading after a "Try again" that read the keys, whose button goes with its notice; after Cancel, Escape or a revoking that left the key listed, back on that key's "Revoke"; after a revoking, on the "Revoke" of the key listed after it, or else of the one before it, while the list still has that one and its own question isn't open, and otherwise on the heading.
- **The end-to-end stack's plan for accounts allows two keys** (`deploy/e2e/config/plans.toml`), and its plan for guests none; the shipped files still give accounts none. ADR 0020's revision "a plan says how many API keys its accounts may have" said that the stack's file said nothing of keys: from this revision on, it does.

**Not chosen:**

- **a dialog over the page for the key just made:** one that holds the keyboard is written here or not at all, as ADR 0018 and ADR 0019 found, and the form's place holds the key as well;
- **a box of one line:** in a narrow window the key would scroll sideways inside it, and part of it would be out of sight to whoever copies it by reading;
- **the key that was made put into the list at once:** the list would show a row the server hasn't listed, and a refusal or an answer that never arrived would need the page to work out what to take out again.

**Tests:**

- **the section** (`components/account/api-keys.test.tsx`), through the whole page against the fake API, which answers an account's `GET /api/keys` with no keys and a plan that allows none, as the shipped plans do, and draws each key it makes as the test runs: no section and no reading for a guest, nor before the session is known; the section last, after "Log out"; "Reading your keys…" until they are read; each sentence of what the plan allows, and the form, or the sentence where it stands; a row's words by a clock the test sets, today and another year, in the API's order, which sorting by name or by time would change; a key made, its name sent without its spaces, shown in its box with the keyboard on it and all of it selected, and the keys read again; the key shown while that reading is still under way, and no row the reading doesn't list; the key once in the page as it is written, in its box, and in neither storage, the address, the title nor an attribute, and nowhere after "Done"; where the keyboard goes after "Done", by what the reading said meanwhile; the key not shown again after the place was left; "Copy" with a clipboard, also by a click that puts the keyboard nowhere, without one, and with one that refuses; a name of nothing and of spaces, and the box's length; each refusal under the box; one making however often the button is pressed; a failure in the notice, with the keyboard on the name's box, and a session that ended in one; the key shown though the reading after it failed; the form giving way under the keyboard, to a sentence and to nothing, and leaving the keyboard alone when it is elsewhere; revoking, asked and not, by Cancel and by Escape, which leaves the list over a narrow window where it is; a row kept until the reading says it is gone, and the keyboard after it, on the next, the one before and the heading, also when the next key's own question is open; a 404 said as nothing; another failure, after which the keys are read again, and a key they no longer list taken for revoked; a reading that fails after a revoking, which leaves what was read before, the row with it; a first reading that failed, and "Try again", which leaves the keyboard on the heading; and the next session's keys read anew, with nothing of the last session's shown meanwhile;
- **the rules:** `onDay` (`lib/time.test.ts`), `keyNameProblem` (`lib/account.test.ts`), and the two numbers against the API's description (`tests/contract/limits.test.ts`);
- **end to end** (`e2e/keys.spec.ts`), each test under an account of its own, signed up before any question is asked: the plan's two keys said; a key made, of a key's form, in its box with the keyboard on it and all of it selected; "Copy", with the clipboard granted to the browser, putting that key on it; all of the key in sight in a window 320 px wide with letters half again as large as the browser's own; the key the page showed answered 200 by `GET /api/key` to a request of the test's own, with no cookie, with the key's name and the account's address; the key nowhere in the page after "Done", and the list naming it by its name and its first twelve characters, before and after a reload; and a second key reaching the plan's number, the sentence where the form was, and a key revoked through its question bringing the form back, and answered 401;
- **the stack's plans file** (`apps/api/tests/test_plans.py`): two keys for an account, none for a guest.

**What it leaves:**

- **a key can't be renamed;**
- **nothing says what a key was used for,** beyond when it was last used;
- **making a key asks no password,** as the decision left it: whoever holds a session can make one;
- **where a browser gives the page no clipboard,** as at a plain http address other than localhost, the key is selected for the keyboard to copy: "Copy" can't write it;
- **a key that is on the page when the browser keeps the page in its back/forward cache** is there when the page comes back;
- **the section doesn't name the plan,** which the usage meter does.

**How to reverse it:** `ApiKeys` in `components/account/account.tsx`, with `components/account/api-keys.tsx` and its test; `lib/api-keys.ts`; `listKeys`, `makeKey`, `revokeKey` and their types in `lib/api/client.ts`; `KEY_NAME_MIN`, `KEY_NAME_MAX` and `keyNameProblem` in `lib/account.ts`, and `onDay` in `lib/time.ts`, with their tests; the fake API's answer to `GET /api/keys` and its makers of keys; `e2e/keys.spec.ts`, and `api_keys` in the stack's plans file with its test. The API stays as it is.

#### Measured

Before the build, on 2026-11-28, with the repository's Playwright 1.65, in Chromium, Firefox and WebKit, on a page with a read-only `textarea` of 56 characters and a button:

- **At `http://localhost:8090`, a secure context,** `navigator.clipboard.writeText` from a click wrote in Firefox and WebKit. In headless Chromium it was refused (`NotAllowedError: Write permission denied`), and wrote once the browser's context had been granted `clipboard-read` and `clipboard-write` for the page's origin, after which `navigator.clipboard.readText()` read the text back. Firefox and WebKit don't know those two permissions.
- **At `http://192.168.1.50:8080`,** plain http on a LAN address, as a self-hosted Actio may be opened: `window.isSecureContext` is false, and `navigator.clipboard` is `undefined` in all three.
- **In all three, at both addresses,** `box.focus(); box.select()` gave `selectionStart` 0, `selectionEnd` 56 and the box the keyboard, and a copy by the keyboard (`ControlOrMeta+C`) then put the whole text on the clipboard.

After the build, the same day, with the same Playwright and its three engines.

- **On the stack as `make up` runs it,** in Chromium, as an account made up for it:
    - on the plan for accounts, the section said that the plan allows none, with no form;
    - put on `dev` by `make plan`, and the page loaded again, it said 10 at once. "Log out" stood where it had stood before the keys were read: it had moved by 0 px;
    - a key was made, of 56 characters in the decision's form. Its box had the keyboard, with characters 0 to 56 selected. The key stood once in the page as it is written, and in neither storage, the address nor the title;
    - a copy by the keyboard, pasted into another page of the same browser, was the whole key;
    - a request of the probe's own, with the key as `Authorization: Bearer` and no cookie, was answered 200 by `GET /api/key`, with the key's name, the account's address and the plan `dev`;
    - after "Done" the page's content held the key nowhere, nor after a reload, when its row said "Last used today at 1:08 PM";
    - taken off `dev` with a key left, the section said that the plan allows none now, the key was listed, and `GET /api/key` answered it 403. Once it was revoked, the section said that the plan allows none.
- **On the end-to-end stack, in the three engines,** each under an account signed up for it, with real keys and clicks. Where the keyboard was, in all three:
    - on the name's box after a making whose request never arrived, and on the key's box once it was made, by Enter in the name's box;
    - on the name's box after "Done";
    - on the section's heading after a making that was refused at the plan's number, the second key having been made by another request meanwhile, when the form gave way; and after a "Try again" that read the keys;
    - on "Cancel" when a revoking asked; back on the key's "Revoke" after Escape, which left the list of conversations where it was; on the next key's "Revoke" after a revoking by the keyboard; and on the heading when the last key went.
- **"Copy", by the pointer:** Firefox and WebKit wrote the key and said "Copied.", with the keyboard on the button. Headless Chromium refused, as before the build, and the key was selected, with the other line. Before the page put the keyboard on the button itself, WebKit left it on nothing after that click: it puts the keyboard on no button that is clicked. It also goes to a button by Option and Tab, as Safari does unless it is told otherwise: Tab alone, from "Cancel", went past "Revoke".
- **A revoking whose answer was cut off on its way back,** the key revoked: its row went with the reading after it, and nothing was said.
- **The key's box,** at windows from 1,100 px down to 320 px wide:
    - the key stood in two rows at every width, in all three engines. At 320 px the box's text is 262 px wide, and a letter of the monospace 8.43 px in Chromium and Firefox and 8.65 px in WebKit: 31 and 30 letters a row, of the 28 that two rows take;
    - with the page's letters at 18, 20 and 24 px, for a browser's own 16, the key took a third row and more at 320 px. In a box two rows high it scrolled out of sight: at 20 px, 95 px of text in 70 px;
    - all three engines know `field-sizing: content`, as Playwright 1.65 ships them (Chromium 158, Firefox 159, WebKit 27.2). With it the box was three rows high at 20 px, four at 24 px, and five at 32 px, six in WebKit, with all of the key in sight each time;
    - a name of 64 letters without a space folded into four rows in its row at 320 px, with "Revoke" inside the row, and the page didn't scroll sideways.
- **Seen beside it, and older than the section:** at 320 px with letters at 24 px the page scrolls sideways by 26 to 37 px, a guest's chat too. The header's "New chat" reaches past the window's edge; nothing of the section does.
- **Playwright 1.65's Firefox died, by signal 11,** in each of the 30 runs in which the probe read all of several elements at once (`allInnerTexts`, `allTextContents`, `evaluateAll`) through a section found by its name, on the account's place, after a key had been made in that page. It didn't when the probe read one element, counted, clicked or typed; when a script in the page read every element's text; before a key was made in the page; on a page that only listed a key made through the API; nor on pages that are not Actio's with the same parts. Chromium and WebKit never did. The cause wasn't found. No test of the repository runs Firefox, and the look reads its texts in the page.
- **Mistakes were planted,** one at a time, in a scratch copy of the tree: 94 in the section, what it reads, the name's limits, `onDay`, the account's place and the stack's plans file, against the component tests and the plans' test, and 4 on a stack built from the copy, against the end-to-end spec. The tests of what the review and the look found were written before any planting.
    - Of the 94, three failed nothing. A plan that allows none given a sentence in the form's place was a gap: two tests got an assertion, and it fails both. The form's own guard against a second sending, taken out with its button still disabled while it is sent, is no mistake while the button is: with both taken out, a test fails. And the section not drawn anew for each session is what no test can see, as the rules say.
    - The 4 each fail the spec: a box two rows high whatever is in it, at the check with larger letters, which no other test holds; the key's prefix shown for the key; a plan of one key; and "Done" leaving the key on the page.

### 2026-11-28: the gateway's routes take a key too

"One route takes a key: `GET /api/key`", in the decision, and "a key can do one thing", under "What it leaves", are no longer so. The routes of the developer gateway, `GET /v1/models` and `GET /v1/models/{model}`, take a key too, any key that works, through `CurrentKey` as it is and with `NO_KEY`, and no session ([ADR 0034](0034-the-gateway-answers-in-openais-form.md)). Their refusals are the same 401 and 403, in the same words, raised by the same dependency; under `/v1/` they leave in OpenAI's form, with `code` `invalid_api_key` on a 401. Still no scopes: what one key may do, every key that works may.

### 2026-11-29: a key has a pace of its own at the gateway

"No limit of its own for a key", under "What it leaves", no longer holds for how often a key asks for a chat completion: the plan of its account may say how many one key may ask for in a minute, `key_requests_a_minute`, and each key has a bucket of its own, by its id ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)). The rest of it stands: nothing counts how often keys are made or tried, and a key that doesn't work is refused before anything is counted.

### 2026-11-29: a key has a number under way of its own at the gateway

"No limit of its own for a key", under "What it leaves", no longer holds for how many chat completions a key has under way at once either: the plan of its account may say how many one key may, `key_answers_at_once`, and each key has a set of its own in Valkey, by its id ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). Two keys of one account, of the same name too, each have the whole number. The rest of it stands, as in the revision above.

### 2026-11-29: a key says what it has spent

"Nothing is kept … of what a key was used for beyond when it was last used", under "What it leaves", no longer holds for what it spent ([ADR 0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md)): `api_keys` gains `spent_credits` and `spent_requests` (migration 0017), what the key's chat completions have cost and how many were counted, added in the transaction that writes each one's row of the ledger, which names the key. `GET /api/keys`, `GET /api/key` and the answer of `POST /api/keys` say them as `spent`, and `keys.recognize` reads them with the key, in its one statement. Revoking still deletes the row, and its sums with it: of a revoked key nothing is kept but its id, in the rows of the ledger that name it. The page says nothing of the sums yet.

### 2026-11-29: a revoked key's row is kept, without its hash

"Revoking deletes its row", in the decision, and "nothing is kept of a revoked key", under "What it leaves", no longer hold, nor "Revoking still deletes the row" in the revision above ([ADR 0042](0042-a-revoked-keys-row-is-kept-without-its-hash.md)). Revoking keeps the row, by one statement that dates it, `revoked_at`, and empties its hash, and a check constraint holds the two together (migration 0018): the table, which held no revocation, now holds when each key was revoked. A key is still found by its hash alone, so a revoked one is found by nobody and is answered as a key that never was: the pro of the option chosen under "What revoking is", that nothing more is asked at each use, is kept. The keys that count against the plan's number, and that `keys` lists, are those not revoked; `GET /api/keys` lists the revoked apart, under `revoked`, the one revoked last first, 50 at the most, with what each had spent, and says whether there are more (`more_revoked`). The page lists `keys`, as before.

The same goes for three more places of this record:

- **the rules' "revoking deletes the row, by the key's id and the account's id in the statement itself, and says whether there was one":** it keeps the row. The two ids are still in the statement, with the key not being revoked yet, and it says whether there was such a key;
- **the routes' table:** `GET /api/keys` answers `keys`, oldest first, and `at_most`, and now `revoked` and `more_revoked` too; `DELETE /api/keys/{key_id}` answers 404 for a key that isn't the account's, or isn't there, and now for one revoked already, in words that say so: "You have no API key with this id, or it is revoked already.";
- **"How to reverse it"'s "revoking by a mark is a column and one more condition in `recognize`":** the mark was made with a column, `revoked_at`, and no condition in `recognize`: the revoked key's hash is emptied, and a check constraint holds the two together.

### 2026-11-30: the page says what each key spent, and lists the revoked keys

"The page says nothing of the sums yet", at the end of the revision "a key says what it has spent", and "The page lists `keys`, as before", at the end of "a revoked key's row is kept, without its hash", no longer hold: the account's section of keys says what each key has spent, and lists the keys the account revoked, behind a button. The API didn't change.

**Why now.** `GET /api/keys` has said since those two steps what each key spent (`spent`), and the keys the account revoked, apart (`revoked`, each with its `revoked_at` and its `spent`, and `more_revoked`), and the section read `keys` and `at_most` alone. An owner who wanted either needed `curl` or `/api/docs`, which the revision "an account's keys in its place on the page" had taken away for everything else of the keys.

**The decision: each key's row says what the key has spent, as its last line; and the keys the account revoked are listed last in the section, behind a button, each with when it was revoked and what it had spent.** In `apps/web`: `components/account/api-keys.tsx`, and `spentInWords` in `lib/api-keys.ts`.

- **What a key spent is its row's last line,** after "Last used …" or "Never used", in the same small muted letters, from `spent` as the API said it: the page adds nothing up, compares nothing with the account's usage, and says nothing of what the plan allows of it. Every row has the same lines, whatever its key did: a key never used says "Never used", then "Spent nothing".
- **The words are one function's, `spentInWords`:** "Spent nothing", with no credit and no request counted; "Spent nothing in 3 answered requests", with requests and no credit; and otherwise "Spent 9 credits in 2 answered requests". One credit is "1 credit", one request "1 answered request", and the numbers are grouped as the page groups a whole number, "1,234" (`WHOLE` in `lib/chat/figures.ts`).
- **Why "answered":** the count leaves out every request that was refused, or whose model failed (ADR 0041). An owner whose program sent a hundred requests, of which its pace refused ninety, reads "in 10 answered requests": the ten that were answered, and not the hundred that were sent.
- **The revoked keys are behind a button, "Revoked keys", after the list of keys, the last thing in the section, closed at first.** The API lists up to 50 of them, none can be acted on, and a row is about six lines high: shown, they would be many times as high as the keys that work. Last, nothing below the button moves when it opens.
- **Only where the list read has any** (`revoked` not empty): otherwise nothing of them is on the page, no button and no list, as the picker isn't with one model ([ADR 0032](0032-the-reader-chooses-the-model-that-answers.md)); nor while the keys aren't read yet.
- **The button is written here, as the picker's is:** a `type="button"`, with `aria-expanded` and `aria-controls`, and a sign of which way it is, a point down while it is closed and up while it is open, which a screen reader isn't told of. Its name is the same open and closed, and carries no number: the page counts nothing but what `at_most` says, and the API lists 50 at the most, so a count would be wrong for an account that revoked more.
- **What it shows is on the page from when the button is, and `hidden` while it is closed.** Pressing the button shows it, and pressing it again hides it. The page puts the keyboard on the button at each press, never leaving it to the click, which WebKit puts on no button. The button and what it shows are one child of the section: the section spaces its children, and a hidden last child would leave the button a margin under it.
- **Whether it is open is the section's own state:** closed for each session, since the section is drawn anew for each, and after a reload. A reading of the keys, after a making, a revoking or a return to the window, leaves it as it was.
- **The list, "Your revoked API keys",** is in the API's order, the one revoked last first: never sorted, and a row is never put in or taken out by the page. A key the reader revokes goes from the keys' list, and comes into this one, when the reading after the revoking says so, as before.
- **A revoked key's row** says, in this order: its name; its prefix and `…`, in the monospace; "Made …"; "Last used …" or "Never used"; "Revoked …", each moment through `onDay`, "today at 2:30 PM" or "on Nov 16, 2026"; and what it spent, in the function's words. No button: a revoked key can't be revoked again or brought back. A name of 64 characters without a space folds inside its row, as a key's does.
- **One clock for both lists:** they say "today" by the same reading of it, once a minute, as the keys' list read it alone before.
- **Where the account revoked more keys than are listed** (`more_revoked`), a sentence after the revoked rows, inside what the button shows, in the small muted letters: "The keys you revoked before these aren’t listed." No number in it.
- **The rest of the section is as it was:** what the plan allows, and what stands in the form's place, count `keys` alone; the question before a revoking and its words; and where the keyboard goes after a making, "Done", a revoking and "Try again". After a revoking it goes on the "Revoke" of the next key, of the one before, or on the heading: never into the revoked list or on its button.

**Not chosen:**

- **the revoked rows always shown:** many times the height of the keys that work, for rows nobody can act on;
- **a count on the button:** wrong past the API's 50, and a number the page would count;
- **the browser's own `details`,** in which a thought before an answer folds: the page's controls that show and hide one of its own parts, the picker's menu and the list of conversations, are buttons written here, which a test finds by their role and their state, and which the page puts the keyboard on;
- **the revoked rows drawn only once the button is pressed:** the picker's way keeps what a button controls on the page.

**Tests:**

- **the words** (`lib/api-keys.test.ts`): the three forms; "1 credit" and "1 answered request" beside the plurals; and a sum and a count in the thousands, with their commas;
- **the section** (`components/account/api-keys.test.tsx`), through the whole page against the fake API, whose `keyList` says revoked keys too, and whether there are more, made by `revokedKey`: each row's last line, three rows of one list, of a key that spent nothing, one answered for nothing and one that spent credits, and "Never used" then "Spent nothing"; nothing of the revoked keys where there are none, with keys and without; the button, closed, `type="button"`, with what it controls on the page and hidden, the two the section's last child; pressed, shown with the keyboard on the button, and pressed again, hidden with the keyboard on it, also by a click that puts the keyboard nowhere; the button's sign, which a screen reader isn't told of, a point down while they are hidden and up while they are shown; the revoked rows in the API's order, which sorting by name, by when they were made, by when they were revoked or by their ids, either way, would change; a revoked row's words by a clock the test sets, today, another day and another year, and no button in the list; the sentence where there are more, inside what the button shows and after the rows, and none where there aren't; the button's name without a number, with one revoked key and with several; what the plan allows counting the keys that work alone, the form there with one key of two and three revoked, and "Your plan allows none." with revoked keys and none that works, no form, and the button; a revoking with the revoked keys hidden, the key's row kept until the reading after it says it is gone, then the key first among them once the button is pressed, the keyboard on the next key's "Revoke", and the button closed through the reading; a revoking with them shown, still shown after the reading, with the key; the first key ever revoked, the button coming with the reading that lists it, closed, and the keyboard on the heading; and a reading that fails with them shown, which leaves them as read before;
- **end to end** (`e2e/gateway.spec.ts`), the test that begins "each key says what its chat completions spent": after the two requests of "First", the page, loaded again, says "Spent 9 credits in 2 answered requests" in the row of "First" and "Spent nothing" in the row of "Second", and has no button "Revoked keys"; "First" is revoked through the page's own button and question, and the keys' list then has "Second" alone; the button is there, closed, and pressed, the revoked list has one row, "First", with its prefix, when it was revoked, and the same words of what it spent. When it was revoked is "Revoked today at", or "Revoked on" and the day where midnight came between the page's last look at the clock and the revoking: the test takes either. What the test held before of the API's own answers, `GET /api/keys` and `GET /api/key` before and after the revoking, and the 401, stays.

**What it leaves:**

- **a revoked key past those the API lists can't be read in the page,** which says only that there are more;
- **a revoked key can't be taken off the list,** or brought back;
- **what a key spent is one sum from its first request,** with none by day or by model, and none over the account's keys;
- **a key older than the sums says what it has spent since they began,** and the page doesn't say so;
- **the sums are as the keys were read last,** after a making, a revoking and a return to the window: a request that ends meanwhile shows with the next reading. And not every return reads them: SWR 2.5.1, as its source has it, reads at a return only five seconds after the section was drawn or after the return before it, and takes a reading within two seconds of the last one for that one (below, "Measured");
- **for up to a minute after midnight, a moment of the new day is said by its day,** "on Dec 1, 2026", and not as "today at": the lists look at the clock once a minute. So it was for when a key was made and last used;
- **whether the revoked keys are shown isn't kept over a reload.**

**How to reverse it:** in `components/account/api-keys.tsx`, `RevokedKeys`, `KeyLists` and the state of whether they are shown, with `KeyRows` reading the clock again, and the lines of what a key spent and when it was revoked in `KeyLines`; `spentInWords` in `lib/api-keys.ts`, with `lib/api-keys.test.ts`; `KeySpent` and `RevokedKey` in `lib/api/client.ts`; `ChevronDownIcon` in `components/icons.tsx`; the fake API's `revokedKey` and `keyList`'s last two arguments; the tests named above, and the end-to-end test's part in the page. The API stays as it is.

#### Measured

Nothing was measured before the build. After it, on 2026-11-30, by the supervisor, with the repository's Playwright 1.65 and its three engines.

- **On the end-to-end stack, in Chromium, Firefox and WebKit,** each under an account signed up for it, with real keys, requests and presses, the same in all three unless said:
    - a key just made said "Never used", then "Spent nothing", and nothing of the revoked keys was on the page;
    - the key asked the model that costs a credit a word once, the one that costs nothing once, and a model nobody offers once, which was refused (404). Six seconds later, at a return to the window, for which the look sent the page the two events a browser sends (`visibilitychange` and `focus`), the page read the keys again by itself, and the row said "Spent 9 credits in 2 answered requests", as it did after a reload. A second key, which asked the model that costs nothing once, said "Spent nothing in 1 answered request";
    - in a first run, in Chromium, the return came right after the key was made and had asked, and the page read nothing in the eight seconds the look waited. SWR's two intervals, above, would do that; the look didn't time how long after the last reading the return came;
    - the first key revoked by the keyboard: its row went with the reading after it, the keyboard was on the other key's "Revoke", and the button "Revoked keys" was there, not expanded, with no revoked row in sight;
    - pressed by the pointer, the button showed the key's row, "Revoked today at" and the same sum, and had the keyboard, in WebKit too. Enter and Space each turned it. Pressed by the pointer with the keyboard put on the heading first, it had the keyboard again;
    - after Tab from the button, Option and Tab in WebKit, the keyboard was on nothing in the page, with the revoked keys shown: nothing in their list takes it;
    - the last key that works revoked with the revoked keys shown: they stayed shown, with that key first, the keyboard was on the heading, and the form was back. Both keys were answered 401 at `GET /api/key`;
    - after a reload the button was closed;
    - with 54 keys revoked, the button said "Revoked keys" and no more; pressed, 50 rows, the one revoked last first, and after them "The keys you revoked before these aren’t listed." The second frame after that press came 55 ms after it in Chromium, 73 in Firefox and 83 in WebKit, the tool's own time included;
    - sizes, in a window 1,100 px wide: a key's row 121 px high and a revoked key's 139 px, six lines; the button 136 by 30 px; the section 454 px high with one key and the revoked keys hidden, and 7,295 px with fifty of them shown;
    - in a window 320 px wide, with the revoked keys shown and the root's letters at 16, 20, 24 and 32 px: no element of the section reached past the window's edge, and a revoked key's name of 64 letters folded into three lines in its row. The page scrolled sideways by 26 px at 24 px, as the revision "an account's keys in its place on the page" measured without this, and by 139 px at 32 px, where the button was as wide as the section, 256 px, and 98 px high;
    - no error and no warning on the page, and no whole key in the page's content.
- **On the stack as `make up` runs it,** about 11:23 UTC: the shipped files, the local model (`qwen3.5:4b-q4_K_M`), in Chromium, as the made-up account of the step before's look, which had five revoked keys:
    - put on `dev`: "Your plan allows 10 at once.", and the button, closed. Pressed, the five rows, the one revoked last first, each with "Revoked on Nov 29, 2026": two that spent "25 credits in 1 answered request" and "126 credits in 1 answered request", as that look left them, and three that spent nothing, two of them never used;
    - a key made in the page asked the model for one whole answer, 21 tokens read and 14 written, in 5.3 s, and for a model nobody offers, which was refused. At a return to the window its row said "Spent 20 credits in 1 answered request", which is what `GET /api/keys` said of it, 20 and 1;
    - revoked through its question with the revoked keys shown: first among them, "Revoked today at 2:23 PM", with the same sum, and answered 401 at `GET /api/key`;
    - back on the plan for accounts, and the page loaded again: "Your plan allows none.", no form, the button closed, and six rows when it was pressed.
- **`make e2e`:** 108 tests; and the test of what each key spent, ten times over on that stack, passed each time.
- **Planted mistakes,** in a scratch copy, one at a time, against the two test files:
    - on the build, 48: in the function's words, in a row's lines, in the button, in the revoked list and its order, in the sentence of more, and in what the plan counts. Forty-six failed a test. One, as it was written, didn't compile, and showed nothing: the button and what it shows as two children of the section, which fails its test once planted whole. One failed nothing: the button's sign pointing the other way, which no test looked at. It got a test;
    - on the final tree, 50: those, and with them the sign the same open and closed, and the keyboard put on the heading at a press. Each fails a test;
    - on a stack built from the copy, five, against the end-to-end test: every key that works saying it spent nothing, the button never there, every revoked key saying it spent nothing, a revoked row not saying when it was revoked, and the button there with no revoked key. Each fails it; with nothing planted, its spec passes.
- **The review** found no fault in the source, and two smaller things: a sentence of this revision said that a program reads the page's words, and knows which of its requests were answered; and the end-to-end test's "Revoked today at" failed if midnight came between the page's last look at the clock and the revoking. The sentence is as it is above, and the test takes either form.

### 2026-11-30: the requests a key's row says are the counted ones

"Why "answered"", in the revision above, no longer holds, nor its words "in 2 answered requests": since that day two failures are counted for what their model wrote, a call of a tool required and not made and an answer refused for the model's use of tools ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "an answer its sender can make fail is counted"), and each is one of the requests a key's `spent` counts ([ADR 0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md), revision of the same day). A request that ended in a 502 was not answered. So the row says **"counted"**, the API's own word for them: "Spent nothing in 3 counted requests", "Spent 9 credits in 2 counted requests", one request "1 counted request". Nothing else of `spentInWords` changed, and the reason for a word there at all is the one given above: an owner whose program sent a hundred requests, of which its pace refused ninety, reads the ten that were counted, and not the hundred that were sent. **Tests:** those of the revision above, with the word changed (`lib/api-keys.test.ts`, `components/account/api-keys.test.tsx`, `e2e/gateway.spec.ts`).

### 2026-11-30: a key shown goes when the page is put away, every "Copy" is said, and the heading shows the keyboard

Four things of the section built in the revision "an account's keys in its place on the page" were named and left, and are done in the backlog's first sweep, in which the maintainer asked for every thing named and left to be fixed. The API didn't change.

- **A key shown goes when the page is put away.** "A key that is on the page when the browser keeps the page in its back/forward cache is there when the page comes back", under "What it leaves", no longer holds. While a key is shown, a `pagehide` of the window does what "Done" does, whatever the event's `persisted` says: the key is taken out of the state that holds it, and the keyboard goes where "Done" puts it. It is taken out with `flushSync`, so that it is off the page when the listener returns, before the browser puts the page away: an update left to a later task may run only once the page is back. What it costs: a reader who goes from the page to another site with the key shown, and comes back with the browser's Back, finds the form where the key was, as after "Done"; the key isn't shown again.
- **Every "Copy" is said.** A second press set the status line to the words it held already, "Copied.", and a screen reader, which says what comes into the line, said nothing. A press empties the line at once now, and what became of the copy is said once the browser has painted the empty line (`afterPaint`), called off when the key leaves the page first: every press brings words into an empty line, a copy that worked and one that couldn't be made. The keyboard goes where it went, at once. What it costs: the words come a frame later than they did.
- **The heading shows the keyboard.** It takes the keyboard by the page's doing alone, after "Done", "Try again" and a revoking, and its `outline-none` showed nothing of it. It has an outline of the page's ring colour now, as a button has, where the browser says that the keyboard is to be shown (`:focus-visible`): after a key, and not after a press of the pointer, which is the browser's own rule. The list of conversations and the page's `main` have one of their own the same way (`apps/web/AGENTS.md`).
- **The forms' own guards against a second sending are held.** Under "Measured", "the form's own guard against a second sending, taken out with its button still disabled while it is sent, is no mistake while the button is": no press and no Enter could tell the two apart. A script can, as a browser's extension may: a `submit` sent to the form itself. A test of each of the four forms with such a guard, the key's, logging in, signing up and the password's, holds the first sending's answer, sends the form a second `submit`, lets the answer go, and finds the API asked once.
- **Read again: the four fixes made after the review of the revision "the page says what each key spent, and lists the revoked keys",** which nobody but their writer had read: the test of the button's sign, the end-to-end test's pattern for the day, that revision's "Measured", and the file that keeps Prettier out of what Playwright writes. The supervisor read them, and then this step's reviewer, which had seen none of it. One thing was found. Of the section's two heights under "Measured", "454 px high with one key and the revoked keys hidden, and 7,295 px with fifty of them shown", the second is not of the same state as the first: it was measured after the last key that works had been revoked, with no key's row on the page, as that look's own log says of it, fifty rows in sight, each 139 px high. With one key the section is a key's row and the room after it higher, 121 and 16 px by the rows' own heights, which nobody measured.
- **Tests:** in `components/account/api-keys.test.tsx`, a `pagehide` with a key shown, kept in the back/forward cache or not, looked at in the same task as the event: no box, the key nowhere in the page, the keyboard on the name's box; and one with no key shown, which changes nothing. A second "Copy", the line empty until a frame has come and "Copied." after it, the keyboard on the button before the frame; and "Done" between a press and its frame, the frame called off. The guard of the key's form there, and of the three others in `components/account/account.test.tsx`.
- **Measured** on 2026-11-30, by the supervisor, on the end-to-end stack, before on one built from the last commit and after on one built from this tree, in Playwright 1.65's Chromium, Firefox and WebKit, each under an account signed up for it, with real presses of the keyboard:
    - a key shown, the page left for another address, and come back to by the browser's own history: in a Chromium that keeps pages, the whole browser with the switch left out by which Playwright turns its back/forward cache off, `pageshow` came with `persisted` true. Before, the key was on the page again, with the keyboard on "Copy"; after, no key, the form in its place, and the keyboard on the name's box. Playwright's Firefox and WebKit, and its Chromium as the tests run it, loaded the page anew, before and after: nobody saw a Firefox or a Safari keep the page;
    - three presses of "Copy", the status line watched for every change and the frame it came in: before, one change, at the first press, and nothing at the second and third; after, at the second and the third the line was emptied, and said "Copied." one or two frames later, in all three. Nobody heard it with a screen reader;
    - the heading with the keyboard, after "Done" with as many keys as the plan allows: `:focus-visible` in all three, with no outline before, and after with one of 2 px.

### 2026-11-30: the hooks know a whole key, and `make lint` reads what isn't committed yet

"Measured", "What the commit hooks catch of a key", said that the hooks refused a key after `curl --header "Authorization: Bearer …"`, by gitleaks' rule `curl-auth-header`, and let it through as an assignment in Python, in a JSON answer and after `x-api-key:`; and the decision, that the hooks "refuse a key in some places and not in others" and that "no hook holds all of it". It was left as the repository's own rule, which no hook held. And `make lint`, which says it runs every static check on all files, read no secret that wasn't staged: that was named when the keys were built, and left with no reason given. Both are done in the backlog's first sweep, in which the maintainer asked for every thing named and left to be fixed.

**Measured** on 2026-11-30, with the hooks' own gitleaks, 8.30.1, on a made-up key, in throwaway folders and repositories:

- gitleaks' own rules found the key after `curl --header "Authorization: Bearer …"` and after `curl --header "x-api-key: …"`, by `curl-auth-header`, and not as an assignment in Python, in JSON, or alone on a line;
- with a rule of a key's form added, they found it in each of those, and left alone a prefix, `act_…`, a key's form with a letter before it or after it, and `impact_` with eight letters, `_` and 43 digits. Over the repository's whole history, 356 commits, the rule found nothing, in 0.8 s. gitleaks read the rule from its file by itself, at the path it scanned, with no `--config`: as the commit hook runs it, at the repository's root, and as CI's job runs it, on its checkout;
- in a repository with the same hook, `pre-commit run --all-files` said `Detect hardcoded secrets....Passed` with a key in a tracked file changed and not staged, and in two new files: the hook is `gitleaks git --pre-commit --redact --staged --verbose`, and reads what is staged, whatever files pre-commit names. gitleaks' `dir` mode, the backlog's proposal, reported a file that `.gitignore` names, so here it would read `.env`, with the real keys, and `node_modules`; and it takes one path: given three files, it scanned the whole folder.

**The decision:**

- **A rule of the repository's own,** `actio-api-key`, in `.gitleaks.toml` at the repository's root: `act_`, 8 of `0-9A-Za-z`, `_` and 43 more, between word boundaries, with `act_` as its keyword: gitleaks tries a rule's pattern only on text that holds one of its keywords, as every key holds this one (tried: a rule whose keyword wasn't in a file found no key in it, and found it with the keyword on another line of the file). The file extends gitleaks' own rules, which stay (`useDefault`). No argument of the hook changes, nor CI's command. The key's form is written there a second time, beside `actio.identity.keys`, and a test holds the two alike. So a whole key is refused in each of those places, wherever it stands as a word of its own, in the files gitleaks reads ("What it leaves", below), and "refuse a key in some places and not in others" and "no hook holds all of it", in the decision, no longer hold of one that does; `act_…` and a prefix are let through, as they should be.
- **`make lint` reads what isn't committed yet,** after the other hooks, through `scripts/check-uncommitted.sh`, which pre-commit runs as a second hook of the gitleaks repository, `gitleaks-uncommitted`, in its environment, where `gitleaks` is on the `PATH`. The script copies the index, adds everything to the copy (`git add --all`) and runs gitleaks on it as the commit hook runs it, so that the real index is left as it is: every file changed, staged or not, and every new file git doesn't ignore. And it hands the new files git doesn't know yet to the denylist's script, since the denylist's hook is handed only the files git knows. The hook is of the manual stage, which no commit runs: there the first hook reads exactly what is committed, and a new file that isn't part of the commit would stop it. `make lint` runs it with `--all-files`: without it pre-commit stashes what isn't staged first, and with nothing staged says "(no files to check) Skipped". `make check` and CI get it through `make lint`, and CI's `SKIP: gitleaks` skips both hooks, by their id: its secrets job scans the whole history. In the throwaway repository, before the script was written, the lines it is built on took 0.26 s, found the key in the changed file, in a file added with `--intent-to-add` and in the new files, left the ignored file alone, left `git status --porcelain` as it was, printed the key nowhere, and were skipped by `SKIP=gitleaks`.
- **What it costs:** `git add` into the copy writes the new files' contents into `.git/objects`, as any `git add` does, where they stay until git tidies them. Nothing of it is ever pushed.
- **What it leaves:**
    - **a key that doesn't stand as a word of its own isn't found:** one with a letter, a digit or `_` right before it or after it, as in `token_act_…`. The pattern's two boundaries are what keeps it from finding a key's form inside a longer text;
    - **gitleaks' own rules leave some files unread, and the repository's rule with them,** since it extends them. Tried on 2026-11-30, a key staged in thirteen files, scanned as the commit hook scans: it was found in a `.tsx`, a `.md` and a `.json` file, in `uv.lock` and in `Cargo.lock`, and not in `pnpm-lock.yaml`, `package-lock.json`, `yarn.lock`, `poetry.lock`, `go.sum`, an `.svg`, a `.png`, and a file under `node_modules`. Of those the repository has `pnpm-lock.yaml`, which pnpm writes, and the page's icon, `apps/web/app/icon.svg`. A second scan with the one rule alone would read them, at every commit and in CI, and isn't made: neither is a file a key is pasted into.

**Tests,** in `scripts/tests/test_secrets.py`: the rule, read from the file and run with Python's `re`, finds each of several keys drawn as the test runs, whole, alone, as an assignment, in JSON, after `x-api-key: ` and after `Authorization: Bearer `; and leaves alone a prefix, `act_…`, a key one character short, and a key with a letter or a digit right before it, or a letter right after it; its keyword is `keys.BEGINS`, and the file extends gitleaks' own rules. The script, in a throwaway repository, with a stand-in for gitleaks first on the `PATH`: what gitleaks is shown as staged, a tracked file changed and not staged, a file staged, a new file and a new file in a new folder, and not a file `.gitignore` names; the commit hook's arguments; the real index as it was; gitleaks' status as its own; the copy of the index, under `TMPDIR`, gone afterwards; a repository with no commit yet, with nothing staged, which has no index, and with a file staged; a new file with a private term failing it, named, and a file git knows not handed over; and the hook and `make lint`'s line, read as text.

### 2026-12-03: making a key asks for the account's password, and the password's attempts pace it

Two rows of the backlog, both about who may make a key, and how often. "Making one asks no password", under "What it leaves", and again in the revision "an account's keys in its place on the page", let whoever holds a session of an account, a stolen cookie included, make a key, and a key outlives a log-out everywhere and a change of password (above, and [ADR 0010](0010-accounts-with-a-password.md)'s revision "an API key outlives a change of password"). And "nothing counts how often keys are made or tried", under "What it leaves", let keys be made as fast as requests come, while since [ADR 0042](0042-a-revoked-keys-row-is-kept-without-its-hash.md) every key ever made leaves a row for good.

#### Options considered

1. **The account's password at every making, counted as a password attempt is.** Chosen.
    - Pro: a session alone no longer makes a key. A thief with a cookie can't make one to outlive the session, which a change of password or a log-out everywhere then ends.
    - Pro: the attempt is counted where a login's and a change of password's are: a stolen session can't be used to guess the password, any faster than a login can.
2. **A bucket of its own for makings, beside the password's.**
    - Con: every making asks for the password, so every making is a password attempt already, counted before the work in the bucket that logins and changes of the password share. A second bucket would be a second limit on the same requests, and a second setting, for what that bucket bounds already: ten at once and one every six minutes after by default, so 240 a day for an account, and ten more on a day that begins with a full bucket.
3. **Revoking an account's keys at a change of password or a log-out everywhere.**
    - Con: a program that works as the account would stop at every change of password, made for any reason. With the password asked at a making, a thief with a session can no longer make a key that outlives it; one with the password can do anything the account can, and a change of password ends that.

#### Decision

**`POST /api/keys` takes the account's password, counts the attempt first in the bucket that logins and changes of the password share, and checks the password as the change of password checks the current one.** The page's form asks for it.

- **`MakeKey.password`, required,** a text of 256 characters at the most (`MAX_LENGTH`), with no least length, as at a login: a wrong password is simply wrong, and the bound keeps one request from making the server hash megabytes. Without it the request is the 422, which names `body.password`, and costs no attempt: it is refused for its form, before the route.
- **The order of `make_key`:** the session (401); a guest (403, as it was); a plan that allows none (403, as it was); then the attempt, `limits.make_key(email)`, a new method of `RateLimits` that takes one token of the address's `logins-email` bucket and nothing else, in the change of password's words, "Too many password attempts.", a 429 with `Retry-After` and `retry_after`, or the 503 when Valkey doesn't answer; then the password, by `accounts.has_password`; then `keys.make` and its 409, the commit and the 201, as they were. So a refusal that needs no password, the guest's and the plan's, costs no attempt and no hashing; every attempt that reaches the password counts, right or wrong, before the work; and a refused attempt is never checked, so the right password gets the 429 too, as at a login ([ADR 0010](0010-accounts-with-a-password.md), revision "password attempts are limited").
- **A wrong password is a 403, "The password is wrong.",** whose `errors` names the member, `[{"where": "body.password", "problem": "The password is wrong."}]`, and nothing is made. The route has three 403s, and the page says this one under the password's box and no other there: `errors` is the member by which the API says where a request is wrong, and the page reads it already, whatever the status. `ProblemDocument`'s description says that a 403 may carry it.
- **The check is a rule of `actio.identity.accounts`,** `has_password(db, passwords, *, user_id, password) -> bool`, which never commits: the row read by the account's id, then `Passwords.verify`, so that an account that is gone, and a guest, do the same work and are told no. It replaces no hash made with weaker parameters: a login does that. `change_password` is as it was.
- **No second bucket and no new setting.** Making is paced at what `ACTIO_LIMIT_LOGINS_PER_EMAIL` says, ten at once and then one every six minutes by default.
- **Tries of keys that don't work stay uncounted,** as decided: a key of 256 bits isn't guessed, and a refusal costs a hash and one indexed read.
- **Nothing of the password is logged, stored or repeated,** in an answer, an error's text or the log.
- **The route's `responses`** say the 403, now with the wrong password, the 409, and the 429 and 503 of the count; `make openapi` recorded them, and the web app's types.
- **The page** (`components/account/api-keys.tsx`): the form has a second box, "Password", after "Name", a password's (`type="password"`, `autocomplete="current-password"`, 256 characters at the most), with its "Show" button, and under it "Your account’s password. Making a key asks for it, so that a browser left logged in isn’t enough to make one."; beside it an unseen box of the account's address for a password manager, as the change of password has, which `Account` passes to `ApiKeys`. The password is read from its box at the sending, as the name is, and goes into the request's body and nowhere else: never into the state, SWR's cache, the browser's storage, the address, an attribute or the console (`makeKey(name, password)`). With no name, "Give the key a name."; with no password, "Enter your password."; both said when both are missing, nothing sent, and the keyboard on the first box that needs fixing, the name's before the password's. A 403 whose `errors` names `password` is said in the API's words under the password's box, with the keyboard on it, what was typed left in both boxes; a 422 of the name, in the page's words, and any other 403 and a 409, in the API's, under the name's box, as before; anything else, the 429 of too many attempts among them, in the section's notice, with the keyboard on the name's box, as before. Made, the form is gone with what was typed in it; after "Done" the form is a new one, both boxes empty. The keys are read again after every try, and the form's guard against a second sending stands.

#### What it costs

- **One more box at every making,** and a password to type there.
- **A program that made keys without a password** is answered 422 from now on.
- **One allowance for an address:** makings, logins and changes of the password share the attempts `ACTIO_LIMIT_LOGINS_PER_EMAIL` gives an account, so an owner who makes many keys at once has fewer logins left for the hour, and an installation that loosens the limit loosens all three.

#### What it leaves

- **Revoking a key asks no password:** whoever holds a session can still revoke the account's keys, and list them by their prefixes.
- **Tries of keys that don't work are not counted,** as decided.
- **A key ever made leaves its row,** by the default limit 240 a day for an account, and ten more on a day that begins with a full bucket.
- **A key outlives a change of password,** and a log-out everywhere, as decided.

"Making one asks no password", under "What it leaves", and "making a key asks no password", under the revision "an account's keys in its place on the page", no longer hold; nor, of "no limit of its own for a key: nothing counts how often keys are made or tried", the making. **Tests:**

- **the rule** (`apps/api/tests/test_accounts.py`): the right password yes, a wrong one no, and an account that is gone no after one check against the hasher's decoy, with nothing written; and no hash made with weaker parameters replaced;
- **the route** (`apps/api/tests/test_keys_api.py`): without a password the 422 naming `body.password`, which costs no attempt; a wrong one the 403 with its `errors`, nothing made, nothing of it in the answer or the log, and the right one then a key that works; a guest, and an account whose plan allows none, refused as before whatever password is sent, with nothing checked, by a hasher of the test's own that counts its checks, and no attempt counted, the account's one attempt then logging it in; with the account's attempts spent by a wrong login elsewhere, the right password the 429 with `Retry-After`, unchecked, nothing made; makings spending a login's attempts, and logins and a wrong current password a making's, another account's untouched; right, wrong and right spending three attempts, and the next, right, the 429; Valkey away, the 503, nothing made; at the plan's number, a wrong password the 403 and the right one the 409; a password of 257 characters the 422, unchecked, and one of 256 checked; and the description: `MakeKey.password` required and described, 256 at the most and no least, and the route's 403, 409, 422, 429 and 503. Every other test that makes a key through the route sends the account's password;
- **the page** (`components/account/api-keys.test.tsx`): the password's box, its type, `autocomplete`, length, hint and "Show", and the unseen address beside it; the body with the name without its spaces and the password as it was typed, spaces and all; no password, and neither; a wrong one under its box and not under the name's, the keyboard there, no key shown, the keys read again and what was typed kept; the plan's 403, the 409 and a 422 of the name under the name's box and never under the password's; the password in no box and nothing the browser keeps once the key is made, and both boxes empty after "Done". `tests/contract/limits.test.ts` holds the box's longest password to `MakeKey.password`. The helper that makes a key types the password;
- **end to end** (`e2e/keys.spec.ts`, `e2e/api-keys.ts`): a wrong password makes no key, which the API's list says, and is said under the password's box with the keyboard on it; the right one then makes it. The specs' helper types the account's password, so `e2e/gateway.spec.ts` needed no change of its own.

**Pointers:** [ADR 0010](0010-accounts-with-a-password.md) and [ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md) each have a dated line that points here.

#### Measured

On 2026-12-03, by the supervisor, on the tree as built:

- **The form, in Playwright's Chromium, Firefox and WebKit,** on the end-to-end stack built from this tree, each under an account signed up for it, with the keyboard and the pointer. The same in all three:
    - Tab goes from the name's box to the password's, to "Show the password", to "Make a key";
    - nothing typed, and Enter: both sentences, each under its box, the keyboard on the name's box, nothing sent;
    - a name and no password: "Enter your password." under the password's box, the keyboard on it, nothing sent;
    - a wrong password: the API's 403, "The password is wrong." under the password's box and nothing under the name's, the keyboard on the password's box, no key listed;
    - in a window 320 px wide the form is 288 px wide, inside the window, and the page doesn't scroll sideways;
    - the right password, the button pressed by the pointer: the 201, the key in its box with the keyboard on it, and the password in no box, no text, no storage of the page and not in the address;
    - after "Done": both boxes empty, the keyboard on the name's box, one key listed.
- **Once on the stack of `make up`,** built from this tree with the shipped config, in Chromium, as an account put on `dev`: a wrong password the 403, said under its box with the keyboard on it; the right one a key of a key's form, which `GET /api/key` took; revoked through the page's question, the same key was answered 401.
- **Firefox says a box's `autocomplete` property is empty** for `username` and `current-password`, with the attribute as written: of this form's boxes and of the change of password's alike.
- **Nobody saw a password manager at the form:** Playwright's browsers have none. Whether one takes the name's box for the account's name, despite the unseen address beside the password, was not looked at.
- **Mistakes planted** in a scratch copy, one at a time, each run until a first test failed: 19 in the API's source and 18 in the page's.
    - **The API's 19 each failed a test:** the check's answer not heeded; the attempt not counted, counted after the check, before the plan is asked, or only for a wrong password; the password hashed before the plan is asked; the 403 without its member, as a 401, or saying the password that was sent; the keys counted before the password is checked; a bucket of its own, no count at all, other words for the 429, or a login attempt of the client's address taken too; every password the account's; an account that is gone told no without the work; the password optional, or of any length; and the route not listing its 429 and 503.
    - **Of the page's 18, 17 failed a test:** the request without the password, or with its spaces taken off; a form with no password sent; a wrong password said under the name's box, every 403 under the password's, or the plan's refusal there; the keyboard on the wrong box after a wrong password, or with neither typed; the box no password's, asking a password manager for nothing, or of any length; the unseen address missing, empty, or in sight; and the password kept in the tab's storage, written into an attribute, or in a box whose value the page holds.
    - **The one that failed nothing** is the password put into React's state and drawn nowhere, which `apps/web/AGENTS.md` names among what no test holds.
    - **What the planting and the review changed:** at the first pass, the password written into an attribute of the form failed nothing, while a refused form still stood: the review found the same by reading, and the test of a wrong password now looks at the page's markup, its storage and its address there. The review also found that no test held a making to the account's own attempts alone: a test with one login an hour from an address was added, and the mistake it catches planted. Every other test was written before any planting.
- **On a stack built from that copy with the check's answer not heeded,** `e2e/keys.spec.ts`'s test of a wrong password failed, at the sentence under the box, and the file's two other tests passed.

### 2026-12-03: the counted requests hold a third failure

"…two failures are counted for what their model wrote", in the revision "the requests a key's row says are the counted ones": they are three since this day, a call of a tool by a model that was offered none among them ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "at the gateway too, a call by a model that was offered no tools is counted"). The row's word, "counted", is as it was.

### 2026-12-06: `GET /api/key` says what the key's plan lets it ask

The routes' table says that `GET /api/key` answers "what the key is (its id, name, prefix, `created_at` and `last_used_at`), whose (the account's id and address), and on which plan (its id and title)"; the revision "a key says what it has spent" added `spent`. It says one thing more now, `limits`: the plan's two numbers for a key, `requests_a_minute`, its pace ([ADR 0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)), and `answers_at_once`, how many it may have under way ([ADR 0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)), each `null` where the plan states none, read with the plan at every use ([ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). The route still takes nothing of the pace, and asks nothing of Valkey. **Tests:** in `apps/api/tests/test_keys_api.py`, both numbers, the new plan's after a change of plan, both `null` on a plan that states neither, and the description.

### 2026-12-09: a key's answers at the gateway say its account's usage

"a key reads nothing of its account but what it is;", under "What it leaves", says less than a key reads since [ADR 0049](0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md), beside what the revisions "a key says what it has spent" and "`GET /api/key` says what the key's plan lets it ask" add to `GET /api/key`. Every answer of `POST /v1/chat/completions` and `POST /v1/messages` from the hold on the account's credits on says each window of the account's plan as it stands when the answer's headers are written, its limit, what is left and when it starts over (`x-usage-session-…`, `x-usage-week-…`), and every such answer whose request had ended with its record by then says what it was counted for (`x-usage-cost`); so does a response of `POST /v1/responses`, which is asked as a chat completion is ([ADR 0052](0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md)). None of it is said by an answer before the hold, by the count of a message's tokens, by `GET /v1/models` or by `GET /api/key`; and the headers of the key's pace on the same answers are the key's own, not the account's ([ADR 0048](0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). The rest of the sentence holds: a key reads nothing else of its account, not its other keys, its conversations or its usage outside such an answer, which `GET /api/keys`, the conversations' routes and `GET /api/usage` say to a session alone.

### 2026-12-24: a password is checked with no connection held

Under "making a key asks for the account's password", `accounts.has_password` "never commits" no longer holds: it ends the read that found the account's hash before it checks the password, reads the account again after it, and holds its row until the key is made. And between the count of the attempt and the check there is one more refusal, a 503 when too many passwords wait. Why, and what was measured: [ADR 0010](0010-accounts-with-a-password.md), revision of the same day.
