#!/usr/bin/env bash
set -euo pipefail
. "$HOME/.local/lib/chezmoi-helpers.sh"

SOURCE="${CHEZMOI_SOURCE_DIR:-$HOME/.local/share/chezmoi}"

address="$(git -C "$SOURCE" config --get remote.origin.url 2>/dev/null || true)"
if [[ ! "$address" =~ (^|[/:])richardjypark/dotfiles(\.git)?/?$ ]]; then
    vecho "Publication guard: $SOURCE is not a clone of the public dotfiles repo; skipping"
    exit 0
fi

set_value() {
    if [ "$(git -C "$SOURCE" config --local --get-all "$1" || true)" != "$2" ]; then
        git -C "$SOURCE" config --local --replace-all "$1" "$2"
        eecho "Publication guard: set $1 to $2 in $SOURCE"
    fi
}

set_value core.hooksPath .githooks
set_value remote.origin.pushurl file:///use-dotfiles-push
