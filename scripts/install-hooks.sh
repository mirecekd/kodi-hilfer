#!/bin/sh
# scripts/install-hooks.sh - copy the versioned pre-commit hook into .git/hooks (safe to run repeatedly)
set -e
root=$(git rev-parse --show-toplevel)
hooks=$(git rev-parse --git-path hooks)
mkdir -p "$hooks"
cp "$root/scripts/pre-commit" "$hooks/pre-commit"
chmod +x "$hooks/pre-commit"
echo "installed $hooks/pre-commit"
