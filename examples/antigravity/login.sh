#!/bin/sh
# Signs in to Antigravity in a home folder of its own, so runs never load your rules or settings.
# Usage: login.sh [agy login options]
set -eu
export HOME="$HOME/.local/share/splitpoint/antigravity-home"
mkdir -p "$HOME"
chmod 700 "$HOME"
cd "$HOME"
# Without the Keychain tool, agy keeps the login in this folder. With it, macOS would complain that
# this home has no keychain.
exec /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny process-exec (literal "/usr/bin/security"))' \
  "${AGY:-/opt/homebrew/bin/agy}" login "$@"
