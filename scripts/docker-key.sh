#!/usr/bin/env bash
# Issue API keys inside the running app container and save each to var/<team>.key.
# The key values are never printed. Usage: scripts/docker-key.sh general hr finance
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p var
if [ "$#" -eq 0 ]; then
  echo "usage: $0 <team> [<team> ...]   (teams: general, hr, finance)" >&2
  exit 2
fi
for team in "$@"; do
  case "$team" in
    general|hr|finance) ;;
    *) echo "unknown team: $team" >&2; exit 2 ;;
  esac
  tmp="var/.${team}.key.tmp"
  docker compose exec -T app python -m app.keys issue --team "$team" | tr -d '\r\n' > "$tmp"
  [ -s "$tmp" ] || { rm -f "$tmp"; echo "failed to issue key for $team" >&2; exit 1; }
  chmod 600 "$tmp" 2>/dev/null || true
  mv -f "$tmp" "var/${team}.key"
  echo "issued ${team} key -> var/${team}.key"
done
