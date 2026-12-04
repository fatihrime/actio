#!/usr/bin/env bash
# Checks a running stack (`make dev` or `make up`) through Caddy: the web page, the API's
# health and readiness, the API docs, a guest session, the models and the usage limits,
# and that the developer gateway refuses a request without an API key, in OpenAI's form
# and on its messages' paths in Anthropic's.
# Retries for up to a minute while the stack starts.
# Usage: scripts/smoke-test.sh [base URL]    (default: http://localhost:8080)
set -uo pipefail

base="${1:-http://localhost:${ACTIO_HTTP_PORT:-8080}}"
failures=0

# check NAME PATH TEXT: passes when GET PATH succeeds and the body contains TEXT.
check() {
  local name=$1 path=$2 expected=$3 body
  if body="$(curl --silent --show-error --fail --max-time 5 \
    --retry 30 --retry-delay 2 --retry-all-errors "$base$path")" &&
    [[ $body == *"$expected"* ]]; then
    printf '  ✓ %s\n' "$name"
  else
    printf '  ✗ %s: GET %s did not answer with: %s\n' "$name" "$base$path" "$expected"
    failures=$((failures + 1))
  fi
}

echo "Smoke test against $base"
check "web page" / '>Actio</h1>'
check "API health" /api/healthz '"status":"ok"'
# Ready means: the database is reachable and migrated, and Valkey answers. Under
# `make dev`, where the worker runs inside the API's process, also that the worker works.
check "API readiness" /api/readyz '"status":"ready"'
check "API docs" /api/docs 'swagger-ui'

# A guest session, through the proxy: start one, read it back with its cookie, ask for
# the models and the usage with it, end it. Those two answers are kept for the checks
# after this one.
models=""
usage=""
session_round_trip() {
  local jar started me
  jar="$(mktemp)"
  started="$(curl --silent --max-time 5 --cookie-jar "$jar" --request POST "$base/api/session/guest")"
  me="$(curl --silent --max-time 5 --cookie "$jar" "$base/api/me")"
  models="$(curl --silent --max-time 10 --cookie "$jar" "$base/api/models")"
  usage="$(curl --silent --max-time 5 --cookie "$jar" "$base/api/usage")"
  curl --silent --max-time 5 --cookie "$jar" --request DELETE "$base/api/session" >/dev/null
  rm -f "$jar"
  [[ $started == *'"is_guest":true'* && $me == "$started" ]]
}
if session_round_trip; then
  printf '  ✓ %s\n' "guest session"
elif [[ "$(curl --silent --max-time 5 --request POST "$base/api/session/guest")" == *'"status":429'* ]]; then
  # Each run creates one guest, and they are limited per address (30 an hour by default).
  printf '  ✗ %s: too many new guests from this address for now; wait, or raise ACTIO_LIMIT_GUESTS_PER_ADDRESS in .env\n' "guest session"
  failures=$((failures + 1))
else
  printf '  ✗ %s: starting a guest session and reading it back did not work\n' "guest session"
  failures=$((failures + 1))
fi

# The API read its models file and can say what it offers. Whether a model can answer
# right now is not checked here: that needs Ollama, which a build server doesn't have.
if [[ $models == *'"default":"'*'"models":[{'* ]]; then
  printf '  ✓ %s\n' "models on offer"
  case $models in
  *'"status":"ready"'*) ;;
  *'"status":"missing"'*) echo "    note: a model isn't on its server yet. See /api/models, and docs/getting-started.md" ;;
  *) echo "    note: no model's server answers. Is Ollama running? See docs/getting-started.md" ;;
  esac
else
  printf '  ✗ %s: GET /api/models did not list any model\n' "models on offer"
  failures=$((failures + 1))
fi

# The API read its plans file, and can say what a new guest may use: that takes the
# counters in Valkey and, for an account it hasn't counted for yet, the ledger.
if [[ $usage == *'"plan":{"id":"'*'"windows":['* ]]; then
  printf '  ✓ %s\n' "usage limits"
else
  printf '  ✗ %s: GET /api/usage did not answer with a plan and its limits\n' "usage limits"
  failures=$((failures + 1))
fi

# The developer gateway, through the proxy, which sends /v1/* to the API: it takes an API
# key, and without one it answers 401 in OpenAI's form. Written apart from `check`, which
# fails at any status that isn't a success.
gateway="$(curl --silent --max-time 5 --write-out '%{http_code}' "$base/v1/models")"
if [[ ${gateway: -3} == 401 && $gateway == *'"code":"invalid_api_key"'* ]]; then
  printf '  ✓ %s\n' "gateway refuses a request without a key"
else
  printf '  ✗ %s: GET /v1/models without a key did not answer 401 with "code":"invalid_api_key"\n' "gateway refuses a request without a key"
  failures=$((failures + 1))
fi

# Its messages' paths, beside it, answer in Anthropic's form: the count of a request's
# tokens, without a key, is 401 with that form's kind of error.
messages="$(curl --silent --max-time 5 --write-out '%{http_code}' --request POST \
  --header 'Content-Type: application/json' \
  --data '{"model": "standard", "messages": [{"role": "user", "content": "Hi"}]}' \
  "$base/v1/messages/count_tokens")"
if [[ ${messages: -3} == 401 && $messages == *'"type":"authentication_error"'* ]]; then
  printf '  ✓ %s\n' "gateway refuses a count without a key, in Anthropic's form"
else
  printf '  ✗ %s: POST /v1/messages/count_tokens without a key did not answer 401 with "type":"authentication_error"\n' "gateway refuses a count without a key, in Anthropic's form"
  failures=$((failures + 1))
fi

if [ "$failures" -eq 0 ]; then
  echo "All checks passed."
else
  echo "$failures check(s) failed."
  exit 1
fi
