# 0010. Lasting accounts with an email address and a password

- **Status:** accepted
- **Date:** 2026-11-10

## Context

A guest is gone after a day ([ADR 0009](0009-sessions-in-the-database.md)). To keep conversations, and later to link a chat bot or create an API key, a person needs an account that lasts, and a way to prove it is theirs.

- **Actio is self-hosted.** It can't assume that the machine it runs on can send email, or reach the internet at all.
- **A password table is the most valuable thing to steal.** People reuse passwords, so a leak here would open accounts elsewhere.
- **A guest who decides to stay** shouldn't lose what they already have.

## Options considered

**How a person proves who they are:**

1. **An email address and a password.**
    - Pro: works offline, with nothing to configure.
    - Con: passwords are reused, guessed and forgotten, and Actio has to store something derived from them.
2. **A link or a code sent by email,** with no password.
    - Pro: nothing to steal from the database.
    - Con: every installation would need a mail server before anyone could log in.
3. **Logging in through GitHub or Google.**
    - Pro: no passwords at all, and two-factor login comes with the provider.
    - Con: needs the internet, and an application registered with each provider.
4. **Passkeys.**
    - Pro: the strongest of the four, and nothing reusable is stored.
    - Con: browsers allow them only on HTTPS or localhost, and they need more interface than a form.

**How the password is stored:**

1. **Argon2id.** Built to make each guess expensive in memory as well as in time, which blunts graphics cards.
2. **bcrypt.** Proven, but it ignores everything after the 72nd byte of a password, and costs an attacker little memory.
3. **PBKDF2.** Everywhere, but cheap to run on graphics cards.

## Decision

We chose **an email address and a password, stored as an Argon2id hash.** The other ways to log in can be added beside it later; none of them can be the only one on a machine with no mail and no internet.

- **Argon2id with the library's default parameters,** which are RFC 9106's second recommended profile: 64 MiB of memory and three passes. One check takes about 60 ms inside the API's container.
    - Hashing blocks, so it runs in a worker thread, and at most two run at once. Each takes 64 MiB, and a burst of logins must not exhaust the container's memory.
    - A hash names its own parameters. When they are raised, each account's hash is replaced the next time its owner logs in.
- **Passwords are 10 to 256 characters,** with no rules about which characters. Length is what makes a password hard to guess; the upper bound keeps one request from making the server hash megabytes.
- **One address is one account, however it is typed.** Addresses are stored in lower case, and the database refuses a second account with the same one.
- **A guest who signs up becomes the account.** It is the same row, so everything the guest owns stays theirs.
- **A new session whenever what its holder may do changes:** after signing up, logging in and changing the password. The token the browser held before stops working.
- **Changing the password logs every other browser out.** If the old password had leaked, whoever used it is out.
- **A wrong password and an unknown address get the same answer, after the same work.** Measured through the proxy: 61.1 ms and 61.3 ms, both `401` with the same text. So a login form can't be used to find out who has an account.
    - Signing up does reveal it: a second sign-up with the same address is refused. Without email there is no way to hide that and still tell the person why.
- **An account's session ends after 30 days without a request,** and each use renews it. The cookie itself lasts 400 days, the longest browsers allow, so it always outlives the session it carries.
- **The database keeps the two kinds apart.** A check constraint requires each row to be wholly a guest (it expires; no address, no password) or wholly an account (both, and no expiry), whatever code writes it.

**No email is sent.** So an address is not confirmed, and there is no "forgot my password" link.

## Consequences

- **Easier:**
    - a stolen copy of the database gives neither sessions (only token hashes) nor passwords (only Argon2id hashes);
    - Actio works on a machine with no network;
    - other ways to log in can be added without touching sessions: each ends by starting one.
- **Harder:**
    - a forgotten password can only be replaced by whoever runs the installation. A tool for that comes with the admin pages;
    - an address is a label, not proof that its owner signed up.
- **Not done yet:**
    - **nothing slows repeated login attempts.** Each one costs the server 60 ms and 64 MiB, which also makes the login route a cheap way to load it. Rate limits are the next step;
    - a second factor, passkeys, and logging in through another provider.
- **How to reverse it:** routes depend on a `Principal`, and every way of logging in ends in the same function that starts a session. Replacing passwords by another method changes `actio.identity.accounts` and its three routes.

## Revisions

### 2026-11-11: password attempts are limited

"Not done yet" above said that nothing slowed repeated login attempts. [ADR 0011](0011-rate-limits-as-token-buckets-in-valkey.md) adds the limits:

- **Password attempts for one email address are limited,** 10 an hour by default, wherever they come from. Changing the password counts too, because it asks for the current one.
- **Login and sign-up attempts are limited per client address** as well.
- **A refused attempt is never checked.** It costs 3 ms instead of 61 ms, and no memory for hashing. The price: while an account is being guessed at, the right password is refused too.

Signing up still says whether an address is registered. The limit on sign-ups per address bounds how many addresses can be asked about.

### 2026-11-11: a guest who logs in keeps their conversations

Logging in from a browser that holds a guest session ends that session, which deletes the guest. Until now a guest owned nothing, so nothing was lost. With conversations ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)) there is something to lose: someone tries Actio as a guest, then remembers they have an account.

- **The guest's conversations move to the account** they log in to, before the guest is deleted.
- Logging in from one account to another moves nothing: each account keeps its own.

### 2026-11-14: the forms

Until now accounts could only be used through the API. The web app's forms for signing up, logging in, changing the password and logging out are their own decision: [ADR 0019](0019-accounts-in-the-one-screen.md). Nothing above changed for them.

- **The login form asks nothing about the form of an address or a password,** so that it gives away no more than the API does.
- **The sign-up form says that no email is sent,** next to the password: a forgotten one can't be reset by its owner.

### 2026-11-28: an account's row names its own plan

An account's row can now name a plan of the plans file that the account is on of its own, which `actio plan` sets ([ADR 0020](0020-usage-limits-on-turns.md), revision "an account has a plan of its own"). Beside the constraint above, which keeps each row wholly a guest or wholly an account, a second one keeps the plan empty for a guest. A guest who signs up becomes an account with no plan of its own.

### 2026-11-28: an API key outlives a change of password

An account can now make API keys ([ADR 0033](0033-api-keys-kept-as-their-hashes.md)). "Whoever used it is out", above, is about browsers: changing the password ends every other session, and leaves the account's keys as they are, and so does logging out everywhere. Each key is revoked by itself, with `DELETE /api/keys/{key_id}`.

- **After a change made for a password that leaked,** whoever had it could have made a key meanwhile: `GET /api/keys` lists the account's keys, each with when it was made and when it was last used, to revoke those that aren't its owner's.
- **Making a key asks for no password:** whoever holds a session of the account can make one.

### 2026-12-03: making a key asks for the password

"Making a key asks for no password", in the revision above, no longer holds: `POST /api/keys` takes the account's password, and each making is a password attempt, counted before the work with the logins and the changes of the password, right or wrong. Whoever holds only a session can no longer make a key to outlive it. See [ADR 0033](0033-api-keys-kept-as-their-hashes.md)'s revision "making a key asks for the account's password, and the password's attempts pace it".

### 2026-12-24: a password is checked with no database connection held

Two passwords are checked at once, and the others wait. A login, a change of the password and the making of an API key waited inside the transaction that had read the account, each with one of the pool's ten connections, which are every request's.

- Before: 30 logins at once, as many as one network address may send, each with a wrong password, took 3.1 s, and a guest's request for their conversations, 10 to 25 ms when it is quiet, waited up to 2.2 s meanwhile.
- After: the same 30 took as long, and that request waited at most 0.15 s.

**The account is read twice now.** The first read ends before the password is checked, and a new hash is made before the second, which holds the account's row until the login, the change or the key is written. It goes on only if the hash is still the one that was checked. If it is another one, the password is checked against that too, once: two logins at once may both replace a hash made with weaker parameters.

**So "Changing the password logs every other browser out" holds for a login under way too.** Nothing held the account between the check and the new session, and a login with the old password that overlapped the change kept its session. Now whichever is second sees the other: the login is a wrong password, or its session ends with the others.

**At most 32 wait** (`WAITING_AT_MOST` in `actio.identity.passwords`), sign-ups among them. One more is answered 503 with `Retry-After: 1`, "Too many people are logging in right now. Try again in a moment.", with nothing hashed. An unknown address waits and is refused as any other.

**What is left:**

- a password still waits for those before it, whoever sent them: with 32 waiting, about as long as the 30 logins above took;
- an attempt refused with that 503 was counted already, since the limits are asked first.

### 2026-12-27: thirty logins at once, measured again on the development machine

The revision before this one doesn't say where its figures were measured. It was another machine than the development machine. The figures below are the development machine's: an Apple M1 Pro with 16 GB, whose Docker had 4 CPUs and 6.2 GB on 2026-12-27.

**How it was tried.** 30 logins at once, each to an account of its own, with a wrong password. Beside them a guest read their list of conversations on one kept connection, again as soon as the answer before came. Six rounds a build, in turns, and two more with the right password. "Before" is the build of `v0.4.0`, and "after" the tree of 2026-12-26.

| | Before | After | The revision before this one |
|---|---|---|---|
| The 30 logins, together | 2.40 to 2.54 s | 2.44 to 2.76 s | 3.1 s before, and as long after |
| The guest's read, its longest wait in each round | 1,169, 1,783, 1,769, 1,733, 1,807 and 1,778 ms | 122, 44, 51, 39, 48 and 76 ms | up to 2.2 s before, at most 0.15 s after |
| With the right password: together; the read's longest wait | 2.51 and 2.52 s; 1,713 and 1,795 ms | 2.57 and 2.62 s; 57 and 65 ms | |
| The API's memory at its most | 272 MiB | 281 MiB | |

So the figures hold in kind: the logins take as long as they did, and nobody else waits for them. [The performance page](../performance.md) holds a read beside thirty logins to 250 ms now.

**Seen, not traced.** Of 300 logins at once, each with a body of 31 kB, the tree of 2026-12-26 refuses 254 to 258 with the 503 above and answers 44 to 46 with a 401, in 3.9 to 4.1 s, where `v0.4.0` hashed all 300, in 23.3 to 24.1 s. A health check beside them waited once 843 to 1,154 ms, where it waited once 478 to 601 on `v0.4.0`, and which part of a login holds the thread wasn't looked for.

**Not tried here:** a change of the password and the making of an API key, which wait in the same line.
