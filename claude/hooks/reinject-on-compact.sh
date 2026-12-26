#!/usr/bin/env bash
# SessionStart hook, two notes for Claude (reinject-on-compact.py has the detail):
#   - after a compaction, that path-scoped rules don't reliably survive it;
#   - on every start, any hook in settings.json that this harness does not own
#     (another app's program running in every session, as on 2026-12-26).
# Silent when there is nothing to say. Always exits 0.
INPUT=$(cat)
DIR="$(dirname "${BASH_SOURCE[0]}")"
RESOLVER="$DIR/_resolve-python.sh"
[ -f "$RESOLVER" ] || exit 0
. "$RESOLVER"
[ -n "$INPUT" ] || exit 0
resolve_hook_python || exit 0
SCRIPT="$DIR/reinject-on-compact.py"
[ -f "$SCRIPT" ] || exit 0
printf '%s' "$INPUT" | "$HOOK_PY" $HOOK_PYARGS "$SCRIPT"
exit 0
