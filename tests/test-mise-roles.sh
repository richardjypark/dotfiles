#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
. "$REPO_ROOT/tests/lib/temp.sh"
new_test_temp_dir TEST_DIR
trap 'remove_test_temp_dir "$TEST_DIR"' EXIT
export HOME="$TEST_DIR/home"
mkdir -p "$HOME"

grep -Fq '"CHEZMOI_ROLE=server"' "$REPO_ROOT/bootstrap-vps.sh"

if ! command -v chezmoi >/dev/null 2>&1; then
    printf 'chezmoi is not installed; mise role checks skipped\n'
    exit 77
fi

render_ignore() {
    env "$@" chezmoi --source "$REPO_ROOT" execute-template < "$REPO_ROOT/.chezmoiignore"
}

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

workstation="$(render_ignore CHEZMOI_ROLE=workstation CHEZMOI_PROFILE=standard)"
[[ "$workstation" != *'.config/mise/conf.d/workstation.toml'* ]] || fail 'workstations must get the workstation tools'
[[ "$workstation" == *'.config/mise/conf.d/omarchy.toml'* ]] || fail 'only Omarchy disables the mise Starship'
[[ "$workstation" != *'setup-mise'* ]] || fail 'every role must run the mise setup'

server="$(render_ignore CHEZMOI_ROLE=server CHEZMOI_PROFILE=standard)"
[[ "$server" == *'.config/mise/conf.d/workstation.toml'* ]] || fail 'servers must skip the workstation tools'
[[ "$server" != *'.config/mise/conf.d/dotfiles.toml'* ]] || fail 'servers must get the base tools'

mkdir -p "$HOME/.config/dotfiles"
touch "$HOME/.config/dotfiles/hermes-agent.enabled"
opted_in="$(render_ignore CHEZMOI_ROLE=server CHEZMOI_PROFILE=standard)"
[[ "$opted_in" != *'.config/mise/conf.d/workstation.toml'* ]] || fail 'an agent marker must give a server the Node tools'

omarchy="$(render_ignore CHEZMOI_ROLE=workstation CHEZMOI_PROFILE=omarchy)"
[[ "$omarchy" != *'.config/mise/conf.d/omarchy.toml'* ]] || fail 'Omarchy must keep its own Starship'

script="$(chezmoi --source "$REPO_ROOT" execute-template < "$REPO_ROOT/.chezmoiscripts/run_onchange_after_11-setup-mise.sh.tmpl")"
lock_hash="$(shasum -a 256 "$REPO_ROOT/private_dot_config/mise/mise.lock" | awk '{print $1}')"
[[ "$script" == *"$lock_hash"* ]] || fail 'the mise setup must run again when mise.lock changes'

printf 'mise role checks passed\n'
