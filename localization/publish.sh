#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
case "$1" in
  editorial-live|new-popular|platforms-live|general-new-live|animation-live|decades-live) ;;
  *) exit 1 ;;
esac
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git pull --ff-only origin main
npm ci --prefix localization --no-audit --no-fund
node localization/build.cjs "$1"
git add -- "localized/$1"
if ! git diff --cached --quiet; then
  git commit -m "Refresh Turkish labels for $1"
  git push origin HEAD:main
fi
