#!/usr/bin/env bash
# Runs a command with the settings a natively running API needs in `make dev`: the
# addresses of the Postgres, Valkey and SearXNG containers, which compose.dev.yaml
# publishes on 127.0.0.1, with the passwords from .env.
# Usage: scripts/with-dev-env.sh COMMAND [ARGS...]
set -euo pipefail

cd "$(dirname "$0")/.."
if [ ! -f .env ]; then
  echo "No .env yet: run 'make bootstrap' first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091  # .env is created by make and never committed
. ./.env
set +a

export ACTIO_DATABASE_URL="postgresql://actio:${POSTGRES_PASSWORD}@127.0.0.1:${ACTIO_POSTGRES_PORT:-5432}/actio"
export ACTIO_VALKEY_URL="valkey://:${VALKEY_PASSWORD}@127.0.0.1:${ACTIO_VALKEY_PORT:-6379}/0"
# The web search the chat's tool asks.
export ACTIO_SEARXNG_URL="http://127.0.0.1:${ACTIO_SEARXNG_PORT:-8088}"
# The address the browser uses, through Caddy.
export ACTIO_PUBLIC_URL="http://localhost:${ACTIO_HTTP_PORT:-8080}"
# The Telegram bot's token, as compose.yaml gives it to the API: empty, there is no bot.
export ACTIO_TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN:-}"
# The WhatsApp number's four settings, as compose.yaml gives them: any of them empty, the
# channel is off.
export ACTIO_WHATSAPP_ACCESS_TOKEN="${WHATSAPP_ACCESS_TOKEN:-}"
export ACTIO_WHATSAPP_PHONE_NUMBER_ID="${WHATSAPP_PHONE_NUMBER_ID:-}"
export ACTIO_WHATSAPP_APP_SECRET="${WHATSAPP_APP_SECRET:-}"
export ACTIO_WHATSAPP_VERIFY_TOKEN="${WHATSAPP_VERIFY_TOKEN:-}"
# And where its texts and read receipts are sent in the place of Meta's, as compose.yaml
# gives it: empty, Meta's own.
export ACTIO_WHATSAPP_API_URL="${WHATSAPP_API_URL:-}"
exec "$@"
