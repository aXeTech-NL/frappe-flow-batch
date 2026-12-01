#!/usr/bin/env bash
# Run from the Bench root. Never changes a site, starts jobs or restarts services.
set -euo pipefail
mode=${1:---check}
if [[ $# -gt 1 || ( $mode != --check && $mode != --apply && $mode != --build ) ]]; then
  echo "Usage (from Bench root): $0 [--check|--apply|--build]" >&2; exit 2
fi
src=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$PWD/apps/frappe
if [[ ! -f $repo/flow/frontend/src/router.js ]] || ! git -C "$repo" rev-parse --verify HEAD >/dev/null; then
  echo 'Expected a Bench root with a compatible apps/frappe checkout and native Flow.' >&2; exit 1
fi
page=$repo/flow/frontend/src/pages/BatchPage.vue
if [[ -L $page || ( -e $page && ! -f $page ) ]] || { [[ -f $page ]] && ! cmp -s "$src/BatchPage.vue" "$page"; }; then
  echo "Existing $page differs. Review and move it aside before updating; nothing changed." >&2; exit 1
fi
# Check every hunk before writing anything. Recognize an already integrated checkout.
apply=()
for patch in "$src/flow-trigger-events.patch" "$src/flow-batch-page.patch"; do
  if git -C "$repo" apply --reverse --check "$patch" 2>/dev/null; then continue; fi
  git -C "$repo" apply --check "$patch" || { echo "Unsupported or conflicting checkout; no changes made: $patch" >&2; exit 1; }
  apply+=("$patch")
done
if [[ $mode == --check ]]; then echo 'Flow source compatible (no files changed).'; exit 0; fi
if ((${#apply[@]})); then git -C "$repo" apply "${apply[@]}"; fi
if [[ ! -e $page ]]; then cp -- "$src/BatchPage.vue" "$page"; fi
if [[ $mode == --build ]]; then (cd "$repo/flow" && yarn install --frozen-lockfile && yarn build); fi
