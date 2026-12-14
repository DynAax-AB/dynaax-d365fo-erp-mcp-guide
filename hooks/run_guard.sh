#!/usr/bin/env bash
# Runs erp_write_guard.py with the first Python 3.8+ that works.
#
# Fails closed. Unless a hook says otherwise, Claude Code lets a call through
# when the hook fails with any exit code but 2. So if no Python runs, or the
# guard fails in an unexpected way, this exits 2 and the call is blocked.
# "onFailure": "block" in hooks.json covers what this script can't: a
# timeout, or bash itself missing (Claude Code 2.1.295 or later).
#
# With --session-start it only adds context at the start of a session, so
# it never blocks and always exits 0.

here="$(cd "$(dirname "$0")" && pwd)"
input="$(cat)"
mode="$1"

for py in python3 python py; do
  if command -v "$py" >/dev/null 2>&1 &&
     "$py" -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
    printf '%s' "$input" | "$py" "$here/erp_write_guard.py" "$@"
    code=$?
    if [ "$code" -eq 0 ] || [ "$mode" = "--session-start" ]; then
      exit 0
    fi
    exit 2
  fi
done

if [ "$mode" = "--session-start" ]; then
  exit 0
fi
echo "ERP guard: no working Python 3.8 or later was found, so this ERP MCP call is blocked." >&2
exit 2
