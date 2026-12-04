#!/usr/bin/env bash
# scripts/ci/ratchets/_roots.sh
#
# Shared resolver for the runtime source roots scanned by the grep ratchets.
#
# History: the tree used to live under `framework/python` + `backend/app`.
# The monorepo now keeps Python under `python/`. Four ratchets kept the old
# hardcoded roots, `git grep` matched nothing against a nonexistent path, and
# every gate reported PASS while scanning zero files.
#
# This resolver:
#   * includes every layout that actually exists in the checkout,
#   * fails closed (non-zero, message on stderr) when none exists, so a
#     misconfigured ratchet can never be silently green.
#
# Usage:
#   source "$SCRIPT_DIR/_roots.sh"
#   SEARCH_ROOTS=()
#   while IFS= read -r root; do SEARCH_ROOTS+=("$root"); done < <(ratchet_search_roots) || exit 1
#   (( ${#SEARCH_ROOTS[@]} > 0 )) || exit 1

ratchet_search_roots() {
	local -a roots=()
	if [[ -d "$REPO_ROOT/python" ]]; then
		roots+=("python")
	fi
	if [[ -d "$REPO_ROOT/framework/python" ]]; then
		roots+=("framework/python")
	fi
	if [[ -d "$REPO_ROOT/backend/app" ]]; then
		roots+=("backend/app")
	fi
	if (( ${#roots[@]} == 0 )); then
		echo "ratchet: no runtime source root under $REPO_ROOT (looked for python/, framework/python/, backend/app/)" >&2
		return 1
	fi
	printf '%s\n' "${roots[@]}"
}
