#!/usr/bin/env bash
# Local-dev wrapper for aito-company-ai.
#
# Most commands take an optional <config> that selects the dotenv file
# .env.<config> (and thus the Aito instance + port). e.g. `./do dev aito`
# uses .env.aito. With no <config>, .env.local is used when present, else
# .env. The port comes from COMPANY_AI_PORT in the chosen file (else 8770),
# so an instance's endpoint and port travel together; the PORT env var still
# overrides. Each instance is managed on its own port independently.
#
#   ./do install              uv sync + npm install (one-time)
#   ./do build                build the React frontend (vite → src/company_ai/web_dist)
#   ./do seed [config]        create schema + load every table from data/seed
#   ./do seed-tiny [config]   same, from data/seed_tiny (cold-start dataset)
#   ./do migrate [config]     diagnose + apply the non-destructive schema migration
#   ./do doctor [config]      read-only schema/drift + build report
#   ./do start [config]       start the dashboard in the background (PID-managed)
#   ./do stop [config]        stop the background dashboard
#   ./do restart [config]     rebuild + restart the background dashboard
#   ./do status [config]      is the dashboard up? which instance, which port
#   ./do serve [config]       run the dashboard in the foreground (logs to terminal)
#   ./do dev [config]         vite dev (:5173, hot reload) + backend on its port
#   ./do logs [config]        tail the background dashboard log
#   ./do test [sel]           run the booktest suite (book/), or a selector
#   ./do test-ui              run the frontend unit tests (vitest)
#   ./do mcp [config]         run the MCP server in the foreground (stdio)
#   ./do image                build the deployable container (app + synthetic seed)
#   ./do smoke [config]       build + boot the image locally, check it serves
#   ./do reindex [config]     rebuild the search index (+ embeddings if configured)
#   ./do validate [dir]       check a data dir, report ALL problems at once (no instance needed)
#   ./do import-engagements <csv> [config] [--apply] [--email-only]
#                             check + import an engagements CSV (docs/34); plans unless --apply
#   ./do maintenance <s> [cfg]  run .ai/maintenance/<s>.py against an instance
#   ./do clean                wipe build artifacts and PID/log files
#
# Examples:
#   ./do dev                  hot-reload dev on the default/local instance
#   ./do dev aito             dev against .env.aito (its own endpoint + port)
#   ./do start aito           background dashboard for the aito instance

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

die() { echo "✗ $*" >&2; exit 1; }
say() { echo "→ $*"; }

# resolve <config>: choose the dotenv file (COMPANY_AI_ENV) and the port, then
# derive the per-port PID/log/health so instances don't collide. A given
# <config> wins; else a pre-set COMPANY_AI_ENV; else .env.local if present;
# else .env. PORT (env) > COMPANY_AI_PORT in the file > 8770.
resolve() {
  local cfg="${1:-}"
  if [ -n "$cfg" ]; then
    [ -f ".env.$cfg" ] || die ".env.$cfg not found (configs: $(ls .env.* 2>/dev/null | sed 's/^.env.//' | grep -v example | tr '\n' ' '))"
    export COMPANY_AI_ENV=".env.$cfg"
  elif [ -z "${COMPANY_AI_ENV:-}" ] && [ -f .env.local ]; then
    export COMPANY_AI_ENV=.env.local
  fi
  local file="${COMPANY_AI_ENV:-.env}"
  if [ -z "${PORT:-}" ]; then
    # COMPANY_AI_PORT from the chosen file (digits only; missing is fine)
    local p=""
    [ -f "$file" ] && p=$(sed -n 's/^COMPANY_AI_PORT=//p' "$file" | tr -dc '0-9')
    PORT="${p:-8770}"
  fi
  PIDFILE=".dashboard.${PORT}.pid"
  LOGFILE=".dashboard.${PORT}.log"
  # The reckoning date of the dataset last seeded into THIS instance (keyed by
  # port, like the pidfile). A seed carries the date it is about; without it a
  # fixed demo rots until every deal reads as stalled. An explicit
  # COMPANY_AI_AS_OF always wins, and loading a directory with no anchor clears
  # it, so real data never inherits a sample's date. The dashboard says so in a
  # banner whenever it is in effect (clock.py).
  ASOF_FILE=".seeded-as-of.${PORT}"
  if [ -z "${COMPANY_AI_AS_OF:-}" ] && [ -f "$ASOF_FILE" ]; then
    export COMPANY_AI_AS_OF="$(tr -dc '0-9-' < "$ASOF_FILE")"
  fi
  HEALTH="http://127.0.0.1:${PORT}/api/score-options"  # static, needs no Aito
}

env_label() { echo "${COMPANY_AI_ENV:-.env}"; }

ensure_built() {
  [ -f src/company_ai/web_dist/index.html ] || cmd_build
}

running() {
  [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null
}

cmd_install() {
  command -v uv >/dev/null 2>&1 || die "uv not found (see https://docs.astral.sh/uv/)"
  command -v npm >/dev/null 2>&1 || die "npm not found"
  say "uv sync"
  uv sync
  say "npm install (frontend)"
  ( cd frontend && npm install --no-audit --no-fund )
}

cmd_build() {
  [ -d frontend/node_modules ] || ( cd frontend && npm install --no-audit --no-fund )
  ( cd frontend && npm run build )
  say "web_dist ready"
}

IMAGE="${COMPANY_AI_IMAGE:-aito-company-ai:local}"

# Build the deployable container (app + synthetic seed only; see Dockerfile).
cmd_image() {
  say "building image $IMAGE"
  docker build -t "$IMAGE" .
  say "built $IMAGE"
}

# Boot the image locally and check it serves — the reversible pre-deploy smoke.
# Points at whatever Aito your chosen .env names (dashboard reads it at runtime).
cmd_smoke() {
  cmd_image
  local port="${SMOKE_PORT:-8899}"
  say "running $IMAGE on :$port (Ctrl-C stops)"
  docker rm -f company-ai-smoke >/dev/null 2>&1 || true
  # liveness/SPA don't call Aito; a placeholder URL just gets the app past its
  # config assert. Set AITO_INSTANCE_URL/AITO_API_KEY to exercise data too.
  docker run -d --name company-ai-smoke -p "$port:8770" \
    -e "AITO_INSTANCE_URL=${AITO_INSTANCE_URL:-http://placeholder:9005}" \
    -e "AITO_API_KEY=${AITO_API_KEY:-smoke}" "$IMAGE" >/dev/null
  sleep 3
  if curl -fsS "http://localhost:$port/api/health" >/dev/null; then
    say "health OK; SPA: $(curl -fsS -o /dev/null -w '%{http_code}' http://localhost:$port/)"
  else
    say "health FAILED — logs:"; docker logs company-ai-smoke | tail -20
  fi
  say "stop with: docker rm -f company-ai-smoke"
}

cmd_seed() {
  resolve "${1:-}"
  local dir="${SEED_DIR:-data/seed}"
  say "seeding via $(env_label) from $dir"
  uv run company-ai create-schema
  # load-all walks loaders.LOAD_ORDER (companies first as the link target, then
  # every table whose CSV is present). Deriving the list there instead of
  # repeating it here is the point: the hand-maintained list this replaced had
  # drifted and silently skipped routines + users, so those shipped empty in the
  # public demo even though data/seed carries both.
  uv run company-ai load-all --dir "$dir"
  if [ -f "$dir/AS_OF" ]; then
    cp "$dir/AS_OF" "$ASOF_FILE"
    say "this dataset is about $(cat "$dir/AS_OF") — the dashboard will reckon from that date"
  else
    rm -f "$ASOF_FILE"
  fi
}

cmd_seed_tiny() { SEED_DIR=data/seed_tiny cmd_seed "${1:-}"; }

cmd_doctor() { resolve "${1:-}"; uv run company-ai doctor; }

# rebuild the search index (and its embeddings, when configured)
cmd_reindex() { resolve "${1:-}"; uv run company-ai reindex-search; }

# check a data directory before loading it: every problem at once, grouped, and
# no Aito instance required — the first thing to run on your own export.
cmd_validate() { uv run company-ai validate "$@"; }

# Run a one-off operator script against a configured instance:
#     ./do maintenance apply aito
# Scripts live in .ai/maintenance/ — untracked, operator-local, and usually
# one-shot (a data repair, a board write, a probe against a live instance).
# They are run THROUGH here rather than by hand so the instance is selected the
# same way every other verb selects it, instead of each script growing its own
# idea of which dotenv it meant.
cmd_import_engagements() {
  local file="${1:-}"
  [ -n "$file" ] || die "usage: ./do import-engagements <csv> [config] [--apply] [--email-only]"
  shift
  local cfg="" apply="" email_only=""
  for a in "$@"; do
    case "$a" in
      --apply) apply="--apply" ;;
      --email-only) email_only="--email-only" ;;
      *) cfg="$a" ;;
    esac
  done
  resolve "$cfg"
  say "engagements import via $(env_label)${apply:+  (APPLY)}${email_only:+  (email columns only on held touches)}"
  uv run company-ai import-engagements "$file" $apply $email_only
}

cmd_maintenance() {
  local name="${1:-}"
  [ -n "$name" ] || die "usage: ./do maintenance <script> [config]  (available: $(ls .ai/maintenance/*.py 2>/dev/null | xargs -n1 basename 2>/dev/null | sed 's/\.py$//' | tr '\n' ' '))"
  shift
  local script=".ai/maintenance/${name%.py}.py"
  [ -f "$script" ] || die "no such maintenance script: $script"
  resolve "${1:-}"
  # `--apply` is how a maintenance script is told to write. Scripts default to a
  # dry run and check APPLY, so the destructive step is always a separate,
  # visible word on the command line rather than an env var set out of sight.
  local apply=""
  for a in "$@"; do [ "$a" = "--apply" ] && apply=1; done
  [ -n "$apply" ] && export APPLY=1
  say "running $script via $(env_label)${apply:+  (APPLY)}"
  uv run python "$script"
}

# bring an instance's schema up to the code, non-destructively: diagnose,
# add any missing tables/columns (create-schema; never drops data), re-check.
cmd_migrate() {
  resolve "${1:-}"
  say "migrating $(env_label) — diagnosing first"
  uv run company-ai doctor
  echo
  uv run company-ai create-schema
  echo
  say "after migration:"
  uv run company-ai doctor
}

cmd_start() {
  resolve "${1:-}"
  ensure_built
  if running; then say "already running (pid $(cat "$PIDFILE")) on :$PORT"; return; fi
  say "starting dashboard on :$PORT via $(env_label)"
  nohup uv run company-ai dashboard --port "$PORT" >"$LOGFILE" 2>&1 &
  echo $! >"$PIDFILE"
  for _ in $(seq 1 30); do
    if curl -sf -o /dev/null "$HEALTH"; then
      say "up → http://localhost:${PORT}  (logs: ./do logs, stop: ./do stop)"
      return
    fi
    sleep 0.5
  done
  die "did not come up in 15s — see $LOGFILE"
}

cmd_stop() {
  resolve "${1:-}"
  if running; then
    kill "$(cat "$PIDFILE")" 2>/dev/null || true
  fi
  # also sweep any stragglers from this repo's dashboard on this port
  pkill -f "company-ai dashboard --port ${PORT}" 2>/dev/null || true
  rm -f "$PIDFILE"
  say "stopped (:$PORT)"
}

cmd_restart() { cmd_stop "${1:-}"; cmd_build; cmd_start "${1:-}"; }

cmd_status() {
  resolve "${1:-}"
  if running && curl -sf -o /dev/null "$HEALTH"; then
    say "running: pid $(cat "$PIDFILE"), http://localhost:${PORT}, instance $(env_label)"
  elif running; then
    say "process up (pid $(cat "$PIDFILE")) but not answering on :$PORT — see ./do logs"
  else
    say "not running (:$PORT, $(env_label))"
  fi
}

cmd_serve() {
  resolve "${1:-}"
  ensure_built
  say "serving on :$PORT via $(env_label) (Ctrl-C to stop)"
  exec uv run company-ai dashboard --port "$PORT"
}

cmd_dev() {
  resolve "${1:-}"
  [ -d frontend/node_modules ] || cmd_install
  # you always open PORT (as in prod); the dev backend sits at PORT+1, so an
  # instance keeps to its own slice of the port range (2000 → UI 2000, API 2001).
  local backend=$((PORT + 1))
  say "frontend → http://localhost:${PORT} (vite dev, hot reload)"
  say "backend  → http://localhost:${backend} (uvicorn, via $(env_label))"
  ( uv run company-ai dashboard --port "$backend" ) &
  local back=$!
  trap 'kill $back 2>/dev/null || true' EXIT INT TERM
  ( cd frontend && VITE_PORT="$PORT" VITE_API_PORT="$backend" npm run dev )
}

cmd_logs() { resolve "${1:-}"; tail -f "$LOGFILE"; }

# A run that executed no test is an error, not a green: booktest itself exits
# 0 on "0/0" (td-20260926220026663014). Interactive review runs (-i, -w) keep
# the terminal to themselves and skip the check.
# One run at a time per checkout: runs share books/.out, and two at once
# corrupt it and can report a clean count after running nothing
# (td-20260926220026663014). The lock is held for the whole run, the
# interactive exec included, and released when the process ends.
TEST_LOCK="books/.out/.run-lock"

cmd_test() {
  mkdir -p books/.out
  exec 9>"$TEST_LOCK"
  flock -n 9 || die "another ./do test is running in this checkout (lock $TEST_LOCK). Runs share books/.out and corrupt each other; wait for it to finish."
  local arg
  for arg in "$@"; do
    case "$arg" in -i|-w|--interactive|--review|-[a-z]*[iw]*) exec uv run booktest "$@" ;; esac
  done
  local out rc=0
  out=$(mktemp)
  uv run booktest "${@:-book}" 2>&1 | tee "$out" || rc=$?
  if [ "$rc" -eq 0 ]; then uv run python scripts/booktest_ran.py "$out" || rc=$?; fi
  rm -f "$out"
  return "$rc"
}

cmd_test_ui() {
  [ -d frontend/node_modules ] || ( cd frontend && npm install --no-audit --no-fund )
  ( cd frontend && exec npm test )
}

cmd_mcp() { resolve "${1:-}"; exec uv run company-ai-mcp; }

cmd_clean() {
  cmd_stop 2>/dev/null || true
  rm -rf src/company_ai/web_dist frontend/.vite "$PIDFILE" "$LOGFILE"
  find . -type d -name __pycache__ -not -path './.venv/*' -prune -exec rm -rf {} + 2>/dev/null || true
  say "cleaned"
}

cmd_help() { sed -n '2,/^set -/p' "$0" | sed -n '/^#/p' | sed 's/^# \{0,1\}//'; }

case "${1:-help}" in
  install)        shift; cmd_install "$@" ;;
  build)          shift; cmd_build "$@" ;;
  seed)           shift; cmd_seed "$@" ;;
  seed-tiny)      shift; cmd_seed_tiny "$@" ;;
  migrate)        shift; cmd_migrate "$@" ;;
  doctor)         shift; cmd_doctor "$@" ;;
  reindex)        shift; cmd_reindex "$@" ;;
  validate)       shift; cmd_validate "$@" ;;
  maintenance)    shift; cmd_maintenance "$@" ;;
  import-engagements) shift; cmd_import_engagements "$@" ;;
  start)          shift; cmd_start "$@" ;;
  stop)           shift; cmd_stop "$@" ;;
  restart)        shift; cmd_restart "$@" ;;
  status)         shift; cmd_status "$@" ;;
  serve)          shift; cmd_serve "$@" ;;
  dev)            shift; cmd_dev "$@" ;;
  logs)           shift; cmd_logs "$@" ;;
  test)           shift; cmd_test "$@" ;;
  test-ui)        shift; cmd_test_ui "$@" ;;
  mcp)            shift; cmd_mcp "$@" ;;
  image)          shift; cmd_image "$@" ;;
  smoke)          shift; cmd_smoke "$@" ;;
  clean)          shift; cmd_clean "$@" ;;
  help|-h|--help) cmd_help ;;
  *) die "unknown command: $1 (run './do help')" ;;
esac
