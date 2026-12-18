#!/usr/bin/env bash
# Keep both processes on the same Render disk and restart together on exit.
set -eu
: "${STIG_DB:?Set STIG_DB on a persistent disk}"
: "${1:?Pass the existing web start command and arguments}"
python -m nba_mcp_server.shooting_jobs &
worker=$!
"$@" &
web=$!
trap 'kill "$worker" "$web" 2>/dev/null || true' EXIT
trap 'exit 143' TERM INT
wait -n "$worker" "$web" || exit $?
exit 1
