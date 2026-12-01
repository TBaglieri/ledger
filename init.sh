#!/usr/bin/env bash
# Ledger dev environment bootstrap. Safe to run repeatedly (idempotent).
#  1. starts Postgres (Docker Compose if available, else a project-local Postgres cluster in .pgdata/)
#  2. installs Python (uv) and web (npm) dependencies
#  3. runs migrations on the dev database
#  4. loads fixtures into the dev database (once the ingest CLI exists)
#  5. runs the smoke test
set -euo pipefail
cd "$(dirname "$0")"

PGPORT="${PGPORT:-54329}"
PGUSER_="ledger"
export PGPASSWORD="${PGPASSWORD:-ledger}"  # dev-only password (Docker image); local fallback uses trust auth
export DATABASE_URL="${DATABASE_URL:-postgresql://ledger:ledger@localhost:${PGPORT}/ledger}"

log() { printf '\n==> %s\n' "$*"; }

# ---------- 1. Postgres ----------
export PATH="$PATH:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 && [ -f docker-compose.yml ]; then
  # Docker is the primary path (D-01). Stop the fallback local cluster if it is holding the port.
  if [ -f .pgdata/postmaster.pid ] && command -v pg_ctl >/dev/null 2>&1; then
    log "Stopping fallback local Postgres cluster so Docker can use port ${PGPORT}"
    pg_ctl -D .pgdata -m fast stop >/dev/null 2>&1 || true
  fi
  log "Starting Postgres with Docker Compose (port ${PGPORT})"
  # Several agents may run init.sh at once; a racing "container name in use" error is harmless, so retry.
  for attempt in 1 2 3 4 5; do
    docker compose up -d --wait && break
    [ "$attempt" = 5 ] && { echo "docker compose up failed"; exit 1; }
    sleep 3
  done
else
  log "Docker unavailable: using project-local Postgres cluster in .pgdata/ (port ${PGPORT})"
  PGBIN=""
  for d in /opt/homebrew/opt/postgresql@17/bin /usr/local/opt/postgresql@17/bin /usr/lib/postgresql/17/bin; do
    [ -x "$d/pg_ctl" ] && PGBIN="$d" && break
  done
  [ -z "$PGBIN" ] && PGBIN="$(dirname "$(command -v pg_ctl)")"
  if [ ! -f .pgdata/PG_VERSION ]; then
    "$PGBIN/initdb" -D .pgdata -U "$PGUSER_" --auth=trust -E UTF8 --locale=C >/dev/null
  fi
  if ! "$PGBIN/pg_ctl" -D .pgdata status >/dev/null 2>&1; then
    "$PGBIN/pg_ctl" -D .pgdata -l .pgdata/server.log -o "-p ${PGPORT} -k /tmp" -w start >/dev/null
  fi
fi

for _ in $(seq 1 30); do
  pg_isready -h localhost -p "$PGPORT" >/dev/null 2>&1 && break
  sleep 1
done
pg_isready -h localhost -p "$PGPORT"

for db in ledger ledger_test; do
  if ! psql -h localhost -p "$PGPORT" -U "$PGUSER_" -d postgres -tAc "select 1 from pg_database where datname='$db'" | grep -q 1; then
    psql -h localhost -p "$PGPORT" -U "$PGUSER_" -d postgres -c "create database $db" >/dev/null
  fi
done

# ---------- 2. Dependencies ----------
log "Installing Python dependencies (uv sync)"
uv sync --quiet

if [ -f web/package.json ]; then
  log "Installing web dependencies"
  if [ -f web/package-lock.json ]; then (cd web && npm ci --silent); else (cd web && npm install --silent); fi
fi

# Encryption key for linked-account secrets (D-44). init.sh never writes .env itself.
if ! grep -q '^LEDGER_ENCRYPTION_KEY=' .env 2>/dev/null && [ -z "${LEDGER_ENCRYPTION_KEY:-}" ]; then
  log "NOTE: LEDGER_ENCRYPTION_KEY is not set, so SnapTrade linking is disabled. To enable it:"
  echo '  echo "LEDGER_ENCRYPTION_KEY=$(uv run python -c '"'"'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"'"')" >> .env'
fi

# ---------- 3. Migrations ----------
if [ -f alembic.ini ]; then
  log "Running migrations"
  uv run alembic upgrade head
else
  log "No alembic.ini yet: skipping migrations"
fi

# ---------- 4. Load fixtures ----------
if [ -f alembic.ini ] && [ -f ledger/ingest/__main__.py ]; then
  log "Loading fixtures into the dev database"
  uv run python -m ledger.ingest load fixtures/ || echo "WARNING: fixture load failed (see output above)"
  # Self-run only (the app listens on localhost): a known password for the demo user.
  uv run python -m ledger.users set-password demo@ledger.local --password demo-password >/dev/null \
    && DEMO_LOGIN="demo@ledger.local / demo-password"
else
  log "Ingest CLI not built yet: skipping fixture load"
fi

# ---------- 5. Smoke test ----------
log "Smoke test"
uv run pytest tests/test_smoke.py -q
log "init.sh done"
if [ -n "${DEMO_LOGIN:-}" ]; then echo "Demo login: $DEMO_LOGIN"; fi
