# 0005. Container images and the production-shaped stack

- **Status:** accepted
- **Date:** 2026-11-09

## Context

[ADR 0004](0004-local-development-stack.md) runs the API and the web app natively during development. Three other situations need them in containers:

- production;
- CI, which should prove that the README's quickstart works on a clean Linux machine;
- anyone who wants to try Actio without installing Python or Node.js.

The images must be small, reproducible and locked down. The stack around them should already follow the rules production will.

## Options considered

**The API image:**

1. **The official Python image, with a virtual environment built by uv.**
    - Pro: a widely known base that gets regular security updates.
    - Pro: uv installs exactly what `uv.lock` pins.
2. **A plain Debian image with the same uv-managed CPython as development.**
    - Pro: byte-for-byte the interpreter we test with locally.
    - Con: we would maintain the Python layer ourselves.
3. **A distroless image.**
    - Pro: the smallest attack surface.
    - Con: no shell for debugging, and an extra moving part early on.

**The web image:**

1. **Next.js's standalone output on the official Node.js image.**
    - Pro: a 40 MB server with only the files it uses.
2. **The full `node_modules` and `next start`.**
    - Con: hundreds of MB, mostly build tools the server never runs.

## Decision

We chose option 1 for both images.

- **Built in two stages.** The first stage installs dependencies in their own layer, which is reused until the lockfile changes, then builds the app. The final stage holds only the result:
    - for the API, a virtual environment with the `actio` package and its locked dependencies, with bytecode compiled at build time;
    - for the web app, the standalone server and its static assets.
- **Same versions as development.** Python 3.13.18 and Node.js 26.13.0, matching uv's and pnpm's pins. Every base image is pinned by digest.
- **Locked-down containers:**
    - each runs as a non-root user;
    - the root filesystem is read-only, with small in-memory scratch space only where needed;
    - all Linux capabilities are dropped and privilege escalation is blocked;
    - each has a memory limit and a health check.
- **Two networks.**
    - `edge` joins Caddy, the web app and the API.
    - `backend` joins the API with Postgres and Valkey. It is `internal`, with no route out, so only the API can reach the data, and the data services can't reach the internet.
    - Only Caddy publishes a port, on 127.0.0.1.
- **Rules as tests.** `deploy/tests/test_compose_policy.py` checks every rule above against the configuration Compose resolves. The `make dev` overlay is checked for what it changes: its extra ports listen on 127.0.0.1 only.
- **CI runs the quickstart.** A job runs `make up` and the smoke test on a fresh Linux runner that has only Docker, `make` and `openssl`.

## Consequences

- **Easier:**
    - `make up` works on any machine with Docker;
    - CI proves the README on every change;
    - weakening the setup, for example by publishing Postgres or running as root, fails a test.
- **Harder:**
    - the first build downloads every dependency inside Docker, which takes minutes on a slow connection;
    - updating a base image means updating its digest. We'll automate this with Renovate later.
- **How to reverse it:**
    - a base image is one `FROM` line;
    - the images are standard OCI images, usable outside Compose;
    - a rule changes deliberately, by changing its test and saying why in an ADR.

## Revisions

### 2026-11-14: a third image, for tests only

The end-to-end tests run this stack with a fake model as one more container ([ADR 0017](0017-end-to-end-tests-on-the-real-stack.md)). Its image, `packages/fakellm/Dockerfile`, is built like the API's, and its container follows every rule above: the same test checks the two compose files together. No installation ships it.

### 2026-11-18: a fourth image, the proxy with its config

Caddy's config now holds a limit that protects the API: the size of a request ([ADR 0023](0023-answers-that-wait-their-turn.md)). On a stack that was running, `make up` left that limit off, and nothing said so.

- **Why.** The proxy ran the pinned Caddy image, with the Caddyfile mounted into it as one file. An editor or git replaces a file with a new one, which a mount of the old file never shows: the container no longer found its Caddyfile at all. And Compose doesn't recreate a container because a file it mounts has changed, whether the file is a bind mount or one of Compose's `configs:` (tried on Compose 5.7.0). The proxy went on with the config it had started with.
- **Now the config is part of an image,** built from `deploy/caddy/Dockerfile`: the same pinned Caddy image, with the Caddyfile copied in, as the API's and the web app's code are copied into theirs. A change to the file is a new image, and `make up` or `make dev` recreates the proxy from it; `make dev` builds it too now. Nothing is mounted into the proxy.
- **The build checks the config** (`caddy validate`): a mistake in it stops the build, and the proxy that is running goes on as it was.
- **Watching the file was tried first,** with the folder mounted and Caddy started with `--watch`. Caddy's documentation says that the feature "is intended for use only in local development environments!", and a watcher can catch a file half-written. So it was dropped for the image.
- **The rules above hold for it,** as for the other images: its base is pinned by digest, and its container runs read-only, as a non-root user, without capabilities, with its two folders in memory. A test in `deploy/tests/` holds it to being built from `deploy/caddy/`, with nothing mounted, and to a build that checks the config.

### 2026-11-19: the worker, a container with a restart policy and a file for its health

`make up` runs one more container from the API's image: the worker, which runs the background jobs ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md), revision of the same day). The rules above hold for it, and the tests in `deploy/tests/` check them as for every other container. Three things are new.

- **A container that nothing reaches.** It sits on `backend` alone, beside Postgres and Valkey, and publishes no port. "Only the API can reach the data", above, was already untrue of the migration job ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md)); the worker reaches it too. The three containers on `edge` are still Caddy, the web app and the API.
- **The first health check that is a file.** With no port to probe, the worker touches a file on its own tmpfs every five seconds while it works, and its health check, `python -m actio.core.alive`, says whether the file was touched within the last twenty.
- **The first restart policy other than `no`.** The worker ends when it can't go on, and `restart: on-failure` starts it again then, and not when it ended well. So it stays down with the rest of the stack after Docker itself was restarted, since Docker stops it first and it ends well; one that Docker couldn't stop comes back alone ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md) has what was measured). It is the only one: a test fails if another container gets a policy.

It is also given 25 seconds to stop, longer than its grace for the job in hand, and an init process in front of it, as the web app has.

### 2026-11-20: a third network, the way out to the models' servers

The worker asks a model for a conversation's title ([ADR 0025](0025-titles-written-by-a-model.md)), and the model's server is outside the stack: Ollama runs on the machine itself. From `backend` alone, which is internal, the worker couldn't reach it.

- **`models`,** a network that isn't internal, joins the API and the worker. The worker stays off `edge` and publishes no port: nothing reaches it still, and `models` is its one way out. The data services stay on `backend` alone, and can't reach the internet.
- **The rules above hold,** and the tests in `deploy/tests/` check them as for every container. The ones about the worker's networks changed on purpose; what changed, and why, is in [ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md), revision of the same day.

### 2026-11-30: the proxy's two folders in memory are its user's own

The revision "a fourth image, the proxy with its config" runs the proxy as a non-root user, "with its two folders in memory". It could write in neither, and every start of it said three lines:

- a warning, of the logger `tls`: `unable to get instance ID; storage clean stamps will be incomplete`, `mkdir /data/caddy: permission denied`;
- an error, of the logger `tls`: `could not clean default/global storage`, `unable to acquire storage_clean lock: creating lock file: open /data/caddy/locks/storage_clean.lock: no such file or directory`;
- an error: `unable to create folder for config autosave`, `mkdir /config/caddy: permission denied`.

**Why.** The two `tmpfs` mounts, `/config` and `/data`, were root's, mode 755, and they hid the image's own `/config/caddy` and `/data/caddy`, which are mode 1777: the proxy's user, 1000:1000, could write in neither. Measured on 2026-11-30, on the running stack and in throwaway containers of its image, Caddy 2.11.9.

- **Now each is that user's own:** `tmpfs` with `uid=1000,gid=1000,mode=700`. With everything else as the service has it, read-only, without capabilities, with `no-new-privileges` and as user 1000:1000, none of the three lines was said, and Caddy wrote its instance's id, its storage's locks and a copy of its config there: `/config/caddy/autosave.json`, `/data/caddy/instance.uuid`, `/data/caddy/last_clean.json` and `/data/caddy/locks/`. Nothing of it is worth keeping. Compose 5.7.1 takes the short form with options, and hands it on as written.
- **Not the other way that worked,** the two mounts at `/config/caddy` and `/data/caddy`: it rests on the modes the image happens to give those folders.
- **Five warnings stay, on purpose:** `admin endpoint disabled`, and for each of the two listeners, `:8080` and `127.0.0.1:2020`, `HTTP/2 skipped because it requires TLS` and `HTTP/3 skipped because it requires TLS`. Each says a choice of the config: `admin off`, and no TLS (`auto_https off`). The servers' option `protocols h1` in the global options took the four of HTTP away (tried). It isn't taken: an installation that puts TLS on this Caddyfile would be kept to HTTP/1.1 by a line it didn't write, without a word. A comment at the Caddyfile's global options says so.
- **Why only now.** The lines were named at Phase 1's end as "two harmless errors", and never looked at. They were harmless: Caddy serves without its storage and its autosave. They are fixed in the backlog's first sweep, in which the maintainer asked for every thing named and left to be fixed.
- **Tests:** in `deploy/tests/test_compose_policy.py`, the proxy's two folders in memory and its user's own: for each of `/config` and `/data`, one `tmpfs` entry, whose options state the `uid` and the `gid` of the service's `user`, and `mode=700`. The end-to-end stack's proxy is held to be this one already.

### 2026-12-24: slow connections can't end the proxy

Caddy bounds no number of connections. It ends a request of which nothing comes for a minute, but one that drips on had no limit at all, and its container had 128 MB.

- Before: 3,500 connections from one machine, each a POST that says 1.9 MB and sends 20 kB of it, and the kernel killed the proxy within 6 s (`OOMKilled`, exit 137), and the whole site with it. More memory alone moves the point: with 6,000 connections 256 MB were gone, and with 9,000 512 MB.
- After: 6,000 such connections at once took it to 175 MB, and 6,000 with 480 header lines each to 431 MB. It lived, others were answered again by themselves once the two minutes were over, and sooner after the first kind.

**Three settings, which belong together:**

- **2,048 open files for its container** (`ulimits`). Out of files, Caddy takes no new connection until one is closed, and dies of nothing; a request it had taken already, and can't pass on for want of a second file, may meet its 502. A request that is passed on holds two, so that is 1,024 of them at once.
- **512 MB** (`mem_limit`), room for that many. One costs 110 kB with an ordinary header and a long body, and up to 430 kB with nearly 500 header lines, the most Caddy takes; a header over some 30 kB it refuses by itself, with a 431, which a test holds for the next version. With 4,096 files the ordinary ones took 231 MB, but those of 480 header lines had the proxy killed at 384 MB, and at 768 MB; with 2,048 and 512 MB it was at 433 MB at the most, whichever were sent.
- **10 seconds for a header and 2 minutes for all of a request** (`timeouts`, in the Caddyfile), so that its files come back. In 2 minutes a document of 10 MB comes through a line of 0.7 Mbit/s. An answer may last as long as it takes. How long a connection is kept that nothing is asked on stays Caddy's own 5 minutes: a tunnel or a proxy in front keeps its own for a minute or two, and has to be the one that closes first.

**A request that is cut off is answered 504 by the proxy itself,** in the three forms of its 502 ([ADR 0004](0004-local-development-stack.md), revision of 2026-12-03). Caddy says so only about three times in four: the read that fails also tells it that the client has gone, and when it hears that first it answers 499, with no body and past every error route. An `intercept` on the API's routes made that the 504 too, and was left out: Caddy calls it experimental, and every answer, a stream's included, would have gone through it for the words of a rare failure.

**What is left:** whoever keeps opening more connections than that keeps everybody else out for as long as they do. A CDN or a tunnel in front takes that away.
