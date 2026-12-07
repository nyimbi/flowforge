#!/usr/bin/env bash
# Ratchet: generated code must not contain unresolved generator markers.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$REPO_ROOT"

matches=$(git grep --untracked -n -E 'TODO\(jtbd\)|TODO\(generated\)|FIXME\(jtbd\)' -- 'examples/*/generated' 2>/dev/null || true)
if [[ -n "$matches" ]]; then
    while IFS= read -r line; do
        echo "no_generated_todo: unresolved generator marker at $line"
    done <<< "$matches"
    echo "[FAIL] ratchet no_generated_todo.sh"
    exit 1
fi
echo "[PASS] ratchet no_generated_todo.sh"
