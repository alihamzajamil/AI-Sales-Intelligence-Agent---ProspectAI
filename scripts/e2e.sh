#!/usr/bin/env bash
# Runs the Playwright end-to-end suite against a throwaway Docker Compose stack.
#
# The stack is its own Compose project with separate ports, network and volumes, and it
# reads a generated env file instead of your .env, so it never touches the development
# database. It runs without an AI provider on purpose: E2E covers the deterministic paths,
# and real model calls have their own live tests.
#
# Usage:
#   scripts/e2e.sh [--keep] [playwright args...]
#     --keep   leave the stack running afterwards (for debugging or screenshots)
#
# CI runs this same script, so a local run is the equivalent of the CI e2e job.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="prospectai-e2e"
KEEP=false
if [[ "${1:-}" == "--keep" ]]; then
  KEEP=true
  shift
fi

WEB_PORT="${E2E_WEB_PORT:-8180}"
STATE_DIR="$ROOT/frontend/e2e/.stack"
mkdir -p "$STATE_DIR"
ENV_FILE="$STATE_DIR/stack.env"

random_secret() { python3 -c 'import secrets; print(secrets.token_urlsafe(32))'; }

# Fresh secrets each run; the demo password is handed to Playwright below.
DEMO_PASSWORD="$(random_secret)"
cat >"$ENV_FILE" <<EOF
ENVIRONMENT=development
JWT_SECRET_KEY=$(random_secret)$(random_secret)
SEED_DEMO_PASSWORD=$DEMO_PASSWORD
POSTGRES_PASSWORD=$(random_secret)
POSTGRES_HOST_PORT=${E2E_POSTGRES_PORT:-5435}
REDIS_HOST_PORT=${E2E_REDIS_PORT:-6380}
API_HOST_PORT=${E2E_API_PORT:-8100}
WEB_HOST_PORT=$WEB_PORT
EDGE_SUBNET=172.30.251.0/24
WEB_PROXY_IP=172.30.251.10
LLM_API_KEY=
LOGIN_ATTEMPTS_PER_EMAIL=500
LOGIN_ATTEMPTS_PER_IP=500
EOF

# Compose prefers shell variables over --env-file, so a SEED_DEMO_PASSWORD (or any other
# key above) exported in your shell would silently replace the generated value. Unset them.
# shellcheck disable=SC2046  # keys are plain identifiers; word splitting is intended
compose() {
  env $(sed -n 's/^\([A-Z_][A-Z0-9_]*\)=.*/-u \1/p' "$ENV_FILE") \
    docker compose --project-directory "$ROOT" -p "$PROJECT" --env-file "$ENV_FILE" "$@"
}

cleanup() {
  local status=$?
  if [[ $status -ne 0 ]]; then
    echo "--- stack logs (last 80 lines per service) ---"
    compose logs --tail=80 || true
  fi
  if [[ "$KEEP" == true ]]; then
    echo "Stack left running at http://localhost:$WEB_PORT (stop: docker compose -p $PROJECT down -v)"
  else
    compose down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi
  exit $status
}
trap cleanup EXIT

# Always start clean: a kept stack from an earlier run has data and a Postgres volume
# initialised with that run's password.
compose down --volumes --remove-orphans >/dev/null 2>&1 || true

echo "Starting the $PROJECT stack..."
compose up --build --detach --wait --wait-timeout 240

echo "Loading demo data and the rules-only evaluation run..."
compose exec -T api python -m app.db.seed --reset
compose exec -T api python -m evaluation.run --dataset datasets/leads.json --suite scoring --strategies rules >/dev/null

cd "$ROOT/frontend"
E2E_BASE_URL="http://localhost:$WEB_PORT" E2E_PASSWORD="$DEMO_PASSWORD" npx playwright test "$@"
