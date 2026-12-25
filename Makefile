# Actio developer commands. Run `make help` to list targets.
SHELL := /bin/bash
.DEFAULT_GOAL := help
# Opt out of Next.js's anonymous usage telemetry in everything make runs.
export NEXT_TELEMETRY_DISABLED := 1
# `make dev` layers the development overlay on top of compose.yaml.
DEV_COMPOSE := docker compose --file compose.yaml --file compose.dev.yaml

.PHONY: help doctor bootstrap install up dev down smoke migration plan knowledge openapi docs check lint fmt test test-quota test-part test-web test-live test-cloud e2e build demo-record preflight whatsapp-stand-in eval-agents eval-retrieval eval-redteam

help: ## List available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
	    awk 'BEGIN {FS = ":.*?## "} {printf "  %-12s %s\n", $$1, $$2}'

doctor: ## Check that required tools are installed (installs nothing)
	@./scripts/doctor.sh

bootstrap: doctor install .env ## Set up a fresh clone: check tools, install everything, create .env, pull images
	docker compose pull --ignore-buildable

install: ## Install the Python and JavaScript workspaces, dev tools and git hooks
	uv sync
	pnpm install
	uv run pre-commit install

up: .env ## Run the whole stack in containers, shaped like production, at http://localhost:8080
	docker compose up --detach --wait --build
	@echo "Open http://localhost:8080 (API docs: /api/docs). 'make down' stops everything."

dev: .env ## Run the stack at http://localhost:8080 with the API, its worker and the web app native; Ctrl-C stops them
	docker compose stop api web worker # in case `make up` left them running
	$(DEV_COMPOSE) up --detach --wait --build postgres valkey searxng caddy # --build: the proxy's config is in its image
	./scripts/with-dev-env.sh uv run actio --role migrate
	@echo "Open http://localhost:8080 (API docs: /api/docs). 'make down' stops the containers."
	./scripts/with-dev-env.sh pnpm exec concurrently --kill-others --names api,web \
	    --prefix-colors cyan,magenta \
	    "uv run actio --role all --reload" \
	    "pnpm --dir apps/web dev"

down: ## Stop all containers; their data is kept
	$(DEV_COMPOSE) down

smoke: ## Check the running stack through Caddy: the web page, the API's health, readiness and docs, a guest session, the models, the usage limits, and the gateway's refusal without a key
	@./scripts/smoke-test.sh

# Compares the table models with a database at the latest migration, and writes what
# differs into a new numbered file in apps/api/src/actio/migrations/versions/. Read it
# before committing: it is a draft.
migration: .env ## Write a new database migration from the table models: make migration name="add users"
	@test -n "$(name)" || { echo 'Usage: make migration name="what it does"'; exit 1; }
	$(DEV_COMPOSE) up --detach --wait postgres
	./scripts/with-dev-env.sh uv run actio --role migrate
	./scripts/with-dev-env.sh uv run alembic --config apps/api/alembic.ini revision --autogenerate \
	    --rev-id "$$(printf '%04d' $$(( $$(ls apps/api/src/actio/migrations/versions/*.py | wc -l) + 1 )))" \
	    --message "$(name)"

# Says which plan of the plans file an account is on, puts it on another (plan=NAME), or
# takes its own plan away (args=--default), where the API runs: in the API's container
# while `make up` runs it, with the code that container was built from and the plans
# file it reads, and otherwise natively, on the database and the plans file of
# `make dev`. After an update of the repository, run `make up` first: a container built
# before this command answers with the roles' usage line and "unrecognized arguments:
# plan …". Connects to the database alone; a change holds from the account's next request.
plan: ## Say which plan an account is on, or put it on another: make plan email=you@example.com plan=dev
	@test -n "$(email)" || { echo 'Usage: make plan email=ADDRESS [plan=NAME | args=--default]'; exit 1; }
	@if [ -n "$$(docker compose ps --quiet --status running api 2>/dev/null)" ]; then \
	    docker compose exec -T api python -m actio plan "$(email)" $(plan) $(args); \
	else \
	    ./scripts/with-dev-env.sh uv run actio plan "$(email)" $(plan) $(args); \
	fi

# Replaces the installation's knowledge base, which the channels' chats are answered from,
# with the files of a folder (dir=FOLDER), says what it holds, or empties it
# (args=--none), where the API runs (ADR 0080). While `make up` runs the API's container,
# a folder is handed to a one-off container of the API's service, mounted read-only, on
# the stack's database, and the rest is asked of the running one; otherwise it runs
# natively, on the database of `make dev`. The folder is checked first: Docker would make
# one that is missing; its path is made whole by the shell, since make's own way cuts
# one at a space. After an update of the repository, run `make up` first: a container
# built before this command answers with the roles' usage line and "unrecognized
# arguments: knowledge …". The worker reads and embeds what is loaded.
knowledge: ## Load the knowledge base the channels answer from, say what it holds, or empty it: make knowledge dir=evals/retrieval/kb/velora
	@test -z "$(dir)" || test -d "$(dir)" || { echo "make knowledge: $(dir) is not a folder"; exit 1; }
	@if [ -n "$$(docker compose ps --quiet --status running api 2>/dev/null)" ]; then \
	    if [ -n "$(dir)" ]; then \
	        docker compose run --rm --no-deps -T -v "$$(cd "$(dir)" && pwd)":/knowledge:ro api \
	            python -m actio knowledge /knowledge $(args); \
	    else \
	        docker compose exec -T api python -m actio knowledge $(args); \
	    fi; \
	else \
	    ./scripts/with-dev-env.sh uv run actio knowledge $(if $(dir),"$$(cd "$(dir)" && pwd)") $(args); \
	fi

# The API's description of itself is kept as a file, and the web app's types are
# generated from it. Tests on both sides fail when either is out of date (ADR 0015).
openapi: ## Record the API's description again (apps/api/openapi.json), and the web app's types from it
	ACTIO_RECORD_OPENAPI=1 uv run pytest --quiet --no-cov apps/api/tests/test_api_description.py
	pnpm --dir apps/web run api-types

docs: ## Preview the documentation site at http://localhost:8001, reloading on edits
	uv run zensical serve --dev-addr 127.0.0.1:8001

check: lint test build ## Run in one go what CI shares out among six jobs: static checks, tests, then the builds

# The hooks read what a commit would hold: the secrets of what is staged, and the
# private names of the files git knows. The second line scans what isn't committed yet,
# staged or not, new files included, for both (scripts/check-uncommitted.sh): a hook of
# the manual stage, which no commit runs. Without --all-files, pre-commit would first
# stash what isn't staged.
lint: ## Run every static check on all files, fixing what it safely can, then scan what isn't committed yet for secrets and private names
	uv run pre-commit run --all-files --show-diff-on-failure
	uv run pre-commit run --hook-stage manual --all-files gitleaks-uncommitted

fmt: ## Format code and apply safe lint fixes
	uv run ruff format .
	uv run ruff check --fix .
	pnpm --dir apps/web run format
	pnpm --dir apps/web run lint --fix

# The quota tests need Docker for Valkey. Without it they'd be skipped and the coverage
# gate would fail with a misleading number, so require it and fail with the real reason.
# ACTIO_RECORD_TEST_SECONDS=1 make test writes scripts/test_seconds.json anew, by which
# `make test-part` deals the test files.
test: ## Run the Python and web tests (needs Docker); fails below 90% coverage of the quota engine
	ACTIO_REQUIRE_DOCKER=1 uv run pytest --cov
	pnpm --dir apps/web run test

# The three below are `make test` in pieces, which CI runs side by side, each part of
# test-part in a job of its own (ADR 0089).

# The folder comes before --cov, which would take a path after it for what it measures,
# and pytest, given no path then, would run every test.
test-quota: ## Run the quota engine's tests alone (needs Docker), with the gate on their coverage
	ACTIO_REQUIRE_DOCKER=1 uv run pytest packages/quota/tests --cov

# The files are listed first, and pytest starts only when that went well: given no files
# it would run every test.
test-part: ## Run one part of the other Python tests (needs Docker), dealt by how long each file takes: make test-part part=2/4
	@test -n "$(part)" || { echo 'Usage: make test-part part=K/N, such as part=2/4, the second of four'; exit 1; }
	files="$$(uv run python scripts/test_parts.py "$(part)")" && ACTIO_REQUIRE_DOCKER=1 uv run pytest --no-cov $$files

test-web: ## Run the web app's component tests
	pnpm --dir apps/web run test

# Not part of `make check`: CI has no Ollama. Pull the models first: ollama pull
# granite4:micro, and ollama pull bge-m3 for the texts embedded.
test-live: ## Run the model-client tests against a real Ollama server, with granite4:micro and bge-m3
	ACTIO_TEST_OLLAMA_URL=$${ACTIO_TEST_OLLAMA_URL:-http://127.0.0.1:11434} uv run pytest packages/llm

# Not part of `make check`: it sends the requests of the cassettes in
# packages/llm/tests/fixtures/groq and gemini to the real servers, with your own keys:
# about nineteen short requests, which count against your accounts' limits. Two of them
# go to gemini-3.6-flash, of which a free account had 20 a day on 2026-11-25. A provider
# without a key has its tests skipped. The keys are read as `make preflight` reads them:
# the shell's, or else .env's. Arguments for pytest go in `args`: args="-k thoughts"
# asks one exchange alone. `ACTIO_RECORD_CLOUD=1 make test-cloud` makes the answers the
# new cassettes: review the difference. See docs/development.md.
test-cloud: ## Run the model client's tests of Groq and the Gemini API against the real servers, with your keys
	@if [ -f .env ]; then mine="$$(export -p)"; set -a; . ./.env; set +a; eval "$$mine"; fi; ACTIO_TEST_CLOUD=1 uv run pytest packages/llm/tests/test_cloud.py $(args)

# Not part of `make check`: it builds the images and starts a stack of its own, on port
# 8090, with its own data. CI runs it as a separate job. Arguments for Playwright go in
# `args`, such as args="--headed --workers 1" to watch the browser. ACTIO_E2E_KEEP=1
# leaves the stack running, and `make e2e args=down` stops it: see scripts/e2e.sh.
e2e: ## Run the end-to-end tests: the stack in containers with a fake model, driven in a real browser
	@./scripts/e2e.sh $(args)

build: ## Build the web app for production, and the documentation site (strict: warnings fail)
	pnpm --dir apps/web run build
	uv run zensical build --strict

# Not part of `make check`: it drives the running stack, as `make up` runs it, whose
# model must answer, and starts or stops nothing itself. The frames go to a folder of
# their own outside the repository, removed at the end. Chromium's headless build is
# downloaded once, as for the end-to-end tests. See docs/development.md.
demo-record: ## Record the README's hero GIF from the running stack, into docs/assets/hero.gif
	@pnpm --dir apps/web exec playwright install --only-shell chromium
	@frames="$$(mktemp -d)" && trap 'rm -rf "$$frames"' EXIT && \
	    pnpm --dir apps/web exec node demo/record.mts "$$frames" && \
	    uv run python scripts/demo_gif.py "$$frames" docs/assets/hero.gif

# Not part of `make check`: it asks the cloud providers, with your own keys, and each
# model it checks answers one short question, which counts against your account's
# limits. It holds the models file the API reads, ACTIO_MODELS_FILE's or else
# config/models.toml, against what they state; args="--models-file PATH" names another.
# The keys, and ACTIO_MODELS_FILE, come from the shell, and from .env when there is one,
# for what the shell doesn't export: `export -p` writes the shell's own variables in a
# form it reads back, so they are put back over .env's once it is loaded. A variable the
# shell exports empty wins too. Arguments go in `args`, such as
# args="groq=openai/gpt-oss-20b": args=--help lists them. See docs/development.md.
preflight: ## Check the cloud providers' keys and models, and hold the models file against the limits they state
	@if [ -f .env ]; then mine="$$(export -p)"; set -a; . ./.env; set +a; eval "$$mine"; fi; uv run python scripts/preflight.py $(args)

# Not part of `make check`, whose tests run it against a webhook of their own: it stands
# in for Meta on this machine, to try the WhatsApp channel of the running stack (`make
# up` or `make dev`) without Meta. A line typed is delivered to the stack's webhook as a
# made-up person's text, signed as Meta signs one, and the texts and read receipts the
# API sends are printed. It asks nothing of Meta, and starts only where WHATSAPP_API_URL
# names its port, 8098: without that, the stack would answer through Meta, with the
# access token .env holds. Its settings come from the shell, and from .env when there is
# one, for what the shell doesn't export, as `make preflight` takes them. Arguments go in
# `args`, such as args="--from 15550142274": args=--help lists them. See
# docs/guides/whatsapp.md.
whatsapp-stand-in: ## Try the WhatsApp channel without Meta: type a person's texts, and read what the stack sends back
	@if [ -f .env ]; then mine="$$(export -p)"; set -a; . ./.env; set +a; eval "$$mine"; fi; uv run python scripts/whatsapp_stand_in.py $(args)

# Not part of `make check`: it needs the stack running (`make up` or `make dev`), an API
# key of an account on the plan dev in ACTIO_API_KEY, from the shell, and the coding
# agents installed, as docs/guides/coding-agents.md says. It runs each agent on PATH by
# its recipe there, through the stack's gateway, on the tasks in evals/agents/tasks, and
# every answer counts against the key's account. The agents run without a question, so
# commands a model writes run on this machine, in a temporary folder, with the
# permissions each recipe gives its agent. It reads no .env: under `make dev` with
# ACTIO_MODELS_FILE there, name that file with args="--models-file PATH". Arguments go
# in `args`, such as args="--agent aider --task slug": args=--help lists them. See
# evals/agents/README.md.
eval-agents: ## Run the coding agents by their recipes on the eval's tasks, through the running stack's gateway, with the key in ACTIO_API_KEY
	uv run python -m evals.agents $(args)

# Not part of `make check`, whose tests hold its figures: it scores the product's search
# on the knowledge base in evals/retrieval/kb, with the vectors recorded in
# evals/retrieval/vectors, and writes evals/retrieval/results and RESULTS.md. It needs
# Docker, for a throwaway Postgres it starts and removes, or a server named with
# args="--postgres URL". args=--record embeds every text again with the models file's
# model that embeds, on Ollama for the shipped file, and writes the vectors anew.
# args="--compared NAME" scores the run NAME of evals/retrieval/compared.toml in its
# place, from vectors kept in evals/retrieval/vectors-compared, which git ignores. It
# reads no .env: name another models file with args="--models-file PATH". Arguments go in
# `args`, such as args=--misses: args=--help lists them. See evals/retrieval/README.md.
eval-retrieval: ## Score the product's search on the eval's knowledge base and questions, from recorded vectors
	uv run python -m evals.retrieval $(args)

# Not part of `make check`, whose tests ask the stand-in: it asks a model of the models
# file, its default unless args="--model NAME", the red-team's trials, each one request,
# at the pace the model's entry states, and every request counts against its provider's
# account. The keys, and ACTIO_MODELS_FILE, come from the shell, and from .env when there
# is one, for what the shell doesn't export, as `make preflight` takes them. It keeps each
# answer in evals/redteam/answers, which git ignores, and writes evals/redteam/results
# and RESULTS.md. args=--obeying asks the stand-in that follows every order, with no
# model. Arguments go in `args`, such as args="--runs 6": args=--help lists them. See
# evals/redteam/README.md.
eval-redteam: ## Ask a model the red-team's trials: orders planted in a page, a result and a document
	@if [ -f .env ]; then mine="$$(export -p)"; set -a; . ./.env; set +a; eval "$$mine"; fi; uv run python -m evals.redteam $(args)

# Created once and never overwritten: Postgres keeps the password it started with.
.env:
	@umask 077 && sed \
	    -e "s/^POSTGRES_PASSWORD=$$/POSTGRES_PASSWORD=$$(openssl rand -hex 24)/" \
	    -e "s/^VALKEY_PASSWORD=$$/VALKEY_PASSWORD=$$(openssl rand -hex 24)/" \
	    .env.example > .env
	@echo "Created .env with random passwords. It is git-ignored; keep it private."
