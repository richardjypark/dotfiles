#!/usr/bin/env bash
set -euo pipefail

if [ "$(uname -s)" = Darwin ]; then
    launchctl bootout "gui/$(id -u)/com.dotfiles.czclean" >/dev/null 2>&1 || true
elif command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now dotfiles-storage-cleanup.timer >/dev/null 2>&1 || true
fi
