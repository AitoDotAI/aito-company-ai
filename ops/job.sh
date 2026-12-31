#!/usr/bin/env bash
# Run one scheduled job and record the run on this machine (docs/21).
#
#   ops/job.sh <name> <command...>
#
# Gives the job a budget of seconds to wait for a lost network, in all
# (src/company_ai/net.py). Output and exit code are the command's own.
#
# The record is .jobs/<name>.log, one line per start, success or failure: time,
# event, and for a failure the exit code, the error's class and an HTTP status.
# Never the output itself: it can hold a key or customer data, and the record
# ends up in a ticket. .jobs/<name>.ok holds the last success, which the short
# log would lose in a long outage. `company-ai jobs-check` reads both.
# Only runs against the default instance are recorded; COMPANY_AI_JOBS_DIR
# records anywhere (the booktest).
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
name="${1:?usage: job.sh <name> <command...>}"
shift
export COMPANY_AI_CONNECT_WAIT_S="${COMPANY_AI_CONNECT_WAIT_S:-300}"

if [ -z "${COMPANY_AI_JOBS_DIR:-}" ] && [ "${COMPANY_AI_ENV:-.env.aito}" != ".env.aito" ]; then
  exec "$@"
fi
dir="${COMPANY_AI_JOBS_DIR:-$REPO/.jobs}"
mkdir -p "$dir"
record="$dir/$name.log"

note() {
  local at
  at="$(date -Iseconds)"
  (
    flock 9
    printf '%s\t%s\t%s\n' "$at" "$1" "${2:-}" >> "$record"
    tail -n 200 "$record" > "$record.new" && mv "$record.new" "$record"
    if [ "$1" = ok ]; then
      printf '%s\n' "$at" > "$dir/$name.ok.new" && mv "$dir/$name.ok.new" "$dir/$name.ok"
    fi
  ) 9> "$dir/$name.lock"
}

ERROR='[A-Za-z]*(Error|Exception|Timeout|Unavailable|Locked)'

# ", ConnectionError, NameResolutionError, HTTP 400" from the last line that
# names an error: a traceback's own last line or our "✗ ..." first, since the
# output can go on after it (an answer printed over several lines)
cause() {
  local line status
  line="$(grep -aE "^([A-Za-z_]+\.)*$ERROR\b|^✗" "$1" | tail -n 1)"
  [ -n "$line" ] || line="$(grep -aE "\b$ERROR\b" "$1" | tail -n 1)"
  grep -oE "\b[A-Z]$ERROR\b" <<< "$line" | awk '!seen[$0]++' | head -n 3 | sed 's/^/, /' | tr -d '\n'
  status="$(grep -oE '(-> |HTTP |status )[1-5][0-9]{2}\b' <<< "$line" | head -n 1 | grep -oE '[0-9]{3}$')"
  [ -z "$status" ] || printf ', HTTP %s' "$status"
}

output="$(mktemp)"
trap 'rm -f "$output"' EXIT
note start
"$@" 2>&1 | tee "$output"
code="${PIPESTATUS[0]}"
if [ "$code" -eq 0 ]; then
  note ok
else
  note fail "exit $code$(cause "$output")"
fi
exit "$code"
