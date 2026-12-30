#!/usr/bin/env bash
# Scheduler entry point: a scheduled job that is failing gets a board ticket
# (docs/21, "When a job fails"). Kept tiny and self-locating like compact.sh.
#
#   ops/jobs-check.sh            # keep the tickets in step
#   ops/jobs-check.sh --dry-run  # only say what it would do
#   ops/jobs-check.sh --setup    # once per machine: pin the instance, add the routine
set -euo pipefail

export PATH="/run/current-system/sw/bin:${PATH:-}"
export NIX_PATH="${NIX_PATH:-nixpkgs=flake:nixpkgs:/nix/var/nix/profiles/per-user/root/channels}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export COMPANY_AI_ENV="${COMPANY_AI_ENV:-.env.aito}"

cd "$REPO"
case "${1:-}" in
  --dry-run) exec nix-shell "$REPO/shell.nix" --run "uv run company-ai jobs-check" ;;
  --setup)   exec nix-shell "$REPO/shell.nix" --run "uv run company-ai jobs-check --setup" ;;
  "") ;;
  *) echo "usage: jobs-check.sh [--dry-run | --setup]" >&2; exit 2 ;;
esac
# the timer skips 08:00-10:00, but one missed in sleep fires on waking
case "$(date +%H)" in 08|09) echo "08:00-10:00: the board isn't written to"; exit 0 ;; esac
exec "$REPO/ops/job.sh" jobs-check nix-shell "$REPO/shell.nix" --run "uv run company-ai jobs-check --apply"
