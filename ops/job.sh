#!/usr/bin/env bash
# Run one scheduled job (docs/21).
#
#   ops/job.sh <name> <command...>
#
# Gives the job a budget of seconds to wait for a lost network, in all
# (src/company_ai/net.py). Output and exit code are the command's own.
set -euo pipefail

name="${1:?usage: job.sh <name> <command...>}"
shift
export COMPANY_AI_CONNECT_WAIT_S="${COMPANY_AI_CONNECT_WAIT_S:-300}"
exec "$@"
