# 0102. Who may ask each route is on one list, and every route is asked as each asker

- **Status:** accepted
- **Date:** 2026-12-31

## Context

The API decides who may ask a route in the route: it takes a session (`CurrentPrincipal`, [ADR 0009](0009-sessions-in-the-database.md)), an API key (`CurrentKey`, [ADR 0033](0033-api-keys-kept-as-their-hashes.md)), a session whose plan has the inbox (`InboxReader`, [ADR 0086](0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md)), or nothing, and what belongs to an account is looked up with the account's id in the query itself. The tests of each feature ask its own routes as a stranger. Nothing said it of all of them in one place, and nothing failed when a route was added with nobody's word on who may ask it.

Read and measured on 2026-12-31, on `8068e02`, with FastAPI 0.162.0 and Starlette 1.10.0:

- **The app held 53 operations,** a method and a path each: 47 of its own on 39 paths, of which the description, `apps/api/openapi.json`, has 46 and leaves out `GET /metrics` ([ADR 0051](0051-the-api-counts-what-it-answers-and-says-it-at-metrics.md)); and six of three plain routes that the framework adds, `/api/openapi.json`, `/api/docs` and `/docs/oauth2-redirect`, each for `GET` and `HEAD`.
- **One of them nobody had decided:** `/docs/oauth2-redirect`, a page for a sign-in by OAuth to come back to, which the framework adds unless it is told not to (`swagger_ui_oauth2_redirect_url`). The API has no such sign-in, no file of the repository named the page, and the proxy never sends its path to the API. It answered 200 to whoever reached the API's own port.
- **Each of the 47 was asked** with made-up ids as nobody, a guest, an account, an account on a plan with keys, one on a plan with the inbox, an API key and a made-up key, but `DELETE /api/sessions`, which the look reached once it had ended its askers' sessions, and so asked without a session alone. None let in a stranger. But an id that nobody has says nothing of whose row a route would give: a route that forgot the account in its query answers 404 there too.
- **Where an app keeps its routes is the framework's own business.** `app.routes` holds one object for each router that was included, whose routes are behind it, and the files of a page (`APIRouter.frontend`) are kept apart from both.

## Options considered

1. **The tests of each feature alone,** as before.
    - Con: a new route's test is as easily forgotten as its check, and whoever wants to know who may ask what reads twelve modules.
2. **A list made from the API's description.**
    - Con: the description leaves out `/metrics` and the framework's own routes. It would have missed the one route that was found.
3. **What each route depends on, read from the app:** a test that every route takes a session, a key or a place on a list of exceptions.
    - Pro: quick, with no request asked.
    - Con: that a route takes a session says that one is needed, and not that its query names the account.
4. **A word beside each route in the source,** which its check is made from.
    - Con: a mistake in the word is then a mistake in the check, and nothing disagrees with either.
5. **A list in one test file, held to the app's own routes, and every operation on it asked for real as each asker** (chosen).
    - Pro: the list says what is meant and the routes what is done, each written by itself, and a test fails where the two differ.
    - Con: every route has a request to write that is right in everything but who asks it.

## Decision

**One list, in `apps/api/tests/test_authorization.py`, says of every operation the API's app holds who may ask it, by one of eight words. A test fails at a route that isn't on it, and every operation is asked for real as each of nine askers, each answer held to the word.**

- **The list is held to the app's own routes, never to its description,** since what the description leaves out is what nobody looks at. The walk goes through the routers the app includes, however deep, and fails at a route of a kind it doesn't know, a mount, a websocket, a host or the files of a page, rather than pass it over. And the walk is itself held to the description: every operation described is one it found, and what it found beyond them is exactly what the list says is left out. So a framework that keeps its routes elsewhere one day fails that test, where the walk would otherwise find nothing unlisted.
- **Every route is asked, and not only read,** with the ids of rows that are there and are somebody else's: that alone shows that a query names the account.
    - **The request is right in everything but who asks it.** Whoever may ask is answered a success for the very same one, last, after every refusal: so a refusal was for who asked, and none before it took away what the request names.
    - **A refusal is held by its form and its words,** a problem document, or under `/v1/` OpenAI's error or Anthropic's ([ADR 0034](0034-the-gateway-answers-in-openais-form.md), [ADR 0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md)). Someone else's row is a 404 with the very body that the same asker gets for an id nobody has.
    - **A path with two ids is asked across accounts too:** another account names a conversation of its own, and the owner's message or turn.
- **The words** are `anyone`, `signed`, `session`, `account`, `keys`, `owner`, `inbox` and `program`; the [architecture page](../architecture.md#who-may-ask-what) says what each means. A route whose answer to some asker is its own, and not its word's, says it on its line: a second sign-up in an account's session is a 409, a guest that changes its password is too, and a first visit is a 201 where a session that is there is a 200.
- **Nine askers:** nobody; a guest; an account on the accounts' plan; the owner, an account on a plan that allows API keys, whose rows the request names; an account on a plan with the inbox; an API key alone; the cookie of a session after its log-out; a revoked key, alone; and a page of another site, which sends the request of whoever may ask, cookie and all. The first eight are the ways there are to say who one is, with the two that ended, and the plans that open a route. The ninth is answered by one rule whatever the word: 403 at an operation under `/api/` that may change something, and elsewhere as the one whose request it sends.
- **The owner is an account.** That a guest owns its conversations and its documents as an account does, the tests of each feature hold, most of which ask as a guest.
- **`/docs/oauth2-redirect` is turned off,** by `swagger_ui_oauth2_redirect_url=None` in `create_app`: it served a sign-in that doesn't exist, at a path outside `/api` and `/v1`. `/api/docs` answers as before.
- **People read the list in the docs,** in the [architecture page's table](../architecture.md#who-may-ask-what), and a test holds the table to the list, line by line and in its order.

The app under test is an installation with everything on: documents kept, a plan with API keys and one with the inbox, and a WhatsApp number whose Meta is a stand-in. So no answer is that of something switched off, as the webhook's 404 is without a number ([ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md)).

## Consequences

- **Easier:**
    - who may ask what is read in one table, which can't go stale;
    - a route that is added without a word on who may ask it fails a test, whoever adds it, the framework among them.
- **Harder:**
    - a new route needs its line, its request where it names or is sent anything, and its row in the docs' table before the tests pass. It is written once, with the route;
    - a change to a refusal's words, where the code has no constant for them, changes them in this file too;
    - the walk reads three of the framework's own names, `original_router`, `include_context` and `_low_priority_routes`, which an upgrade may change. A test fails then. `routes_of` in `test_unstorable.py` reads the first of them too, for the classes of the requests' bodies, and is held to the description as this walk is: such an upgrade mends both.

### Known, and left

- **An id named in a request's body is held by its own tests, and not here:** a question's documents (`test_turns_documents_api.py`), the message a branch is shown through (`test_conversations_api.py`), and the answer a question follows (`test_turns_api.py`).
- **That a list holds its asker's own rows alone is held by its own tests too.** An operation with the word `session` names no row, so here it is seen to answer every session and not what it says: `GET /api/conversations`, their search, `GET /api/documents`, `GET /api/keys`, `GET /api/instructions` and `GET /api/usage` have a test each, with another account's rows beside. The usage had none until the review of this change asked for it: `test_usage_api.py` got one with it.
- **A refusal that did the work first is seen here only where that takes away the owner's success:** a delete, a revoke, a stopped answer, a chat taken over or handed back. A stranger's rename, feedback, branch or line to a chat that was kept and then answered 404 would pass, since the owner's own request is still a success after it. No route is written so: who asks is settled in a dependency, or in the statement that reads the row, before anything is written. What a route changes is held by its own tests.
- **A word says who may ask, and not how much.** What a plan allows refuses apart from it, and the askers here are on plans that allow it: an upload on a plan that keeps no documents is a 403 (`test_documents_api.py`), and the credits, the pace and the answers under way at once are refused by their own limits, each with its tests.
- **A first question under the id of someone else's conversation is a 409,** "This id is already in use. Choose another.", where one under an id nobody has begins a conversation: whoever asks chooses the id, and it can't be two conversations'. So here a turn is asked with a question that follows an answer, which is a 404 in both cases. The 409 is held by `test_turns_api.py`.
- **A guest that owns what it asks for** isn't among the askers, as said above.
- **A key of an account whose plan no longer allows any,** 403, is held by the tests of the keys and of the gateway.
- **What the proxy adds is not here:** which paths reach the API, how large a body may be, and what it answers itself are held by `deploy/tests/`.

### How to reverse it

Take out `apps/api/tests/test_authorization.py`, "Who may ask what" of the architecture page and the rule in `conventions/api/routes.md` with its line in `apps/api/AGENTS.md`. Nothing in the API stands on them. To have the framework's page back, take the argument out of `create_app`.

## Measured

On 2026-12-31, on the development machine, on the tree of `8068e02` with this change:

- **The list has 51 lines:** 12 `session`, 12 `owner`, 11 `anyone`, 7 `program`, 5 `inbox`, 2 `signed`, 1 `account` and 1 `keys`. Four of the eleven are the framework's two pages, each for `GET` and `HEAD`.
- **Every asker was answered as the list says,** at the first run, with no change to a route: 509 requests in 54 tests, beside those that make the askers.
- **The file's 64 tests take 18 s** with nothing beside them, its throwaway servers' start among them. The cases that read along with an answer and stop one, run 15 times over beside the API's whole suite, passed each time.
- **What the tests held before, asked.** A recorder in the app of a scratch copy of `8068e02` wrote down every request of the API's 7,266 tests, 10,063 of them. Each of the 38 operations that take a session, the inbox's plan or a key was asked without any and answered 401, at least twice and 35 of them three times or more. That an operation was asked says nothing of whether its answer was required: one of those tests goes through the description and requires a 401 of none (`test_a_route_that_needs_a_session_says_it_answers_401_without_one`). A key where a session is taken, or a session where a key is, was asked of 6 of the 38.
- **What the tests held before, by mistakes.** Sixteen of the mistakes below were planted at once in that copy, each in another check, and the API's tests of that day run on it: they noticed fourteen. The tests of each feature did hold their own routes. (That run was stopped where a test hung, below, after 6,483 tests. The webhook's two mistakes, whose tests it hadn't reached, and the two that nothing in it had noticed were then each planted alone, and the tests of its part run.)
    - The two they missed: a turn found by its id alone, under any conversation of the asker's, which the older test asked only under a conversation that didn't exist; and one path left out of the check of another site's page, which was held on the paths its own tests ask.
    - And one older test hung where it should have failed: with a stranger let in to a conversation, `test_only_its_own_reader_reads_along_with_a_turn` read along with an answer that was held, in four requests without a time limit. It has one with this change, and fails in 6 s on that mistake.
- **Forty-two mistakes were planted in a copy of the tree, one at a time, and each fails a test:**
    - a route nobody listed: one in an included router, one added to the app itself, a mount, a websocket, one more method of a listed path, a listed route gone, and the framework's page back (7);
    - a session: none answered 403, none refused in other words, the list of models read without one, a route for anyone that refuses whoever has none, and a log-out that leaves its session alive (5);
    - whose row it is: a conversation, a document read and one deleted, a passage and a key's revoking by their ids alone, a turn and an answer found under any conversation of the asker's, someone else's conversation told apart from one that doesn't exist, and the conversation again for the older test that hung (9);
    - a plan: the inbox's and the keys' refusal of a guest in the plan's words, each open to any plan, and the guest's 409 at the password as a 403 (5);
    - a key: a revoking that answers 204 and revokes nothing, and an unknown key answered 403 (2). A revoked key that keeps its hash, planted first, never reached a request: the keys' table refuses it;
    - another site's page: the check on another prefix, and one path left out of it (2);
    - the webhook: a delivery that isn't signed taken in, and a verification without Meta's token answered (2);
    - the usage read of one fixed account, for the test the review asked for (1);
    - the docs' tables: another word, a row gone, two rows in another order, a word gone (4);
    - the list and its walk: a word of the list wrong, twice, and the walk passing over the routes the framework keeps apart, a kind it doesn't know, and the routers the app includes (5).
- **A set-up that fails in its first moments** shut the app down while its WhatsApp number was still reading what waited for it, in a task of its own, and the half-made connection held the drop of the test's database up for a minute, in every test of the file (60.8 s where the askers couldn't be made). The app's set-up here waits for that task first: 2.9 s on the same mistake.
