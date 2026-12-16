#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# shellcheck disable=SC1091
. "$REPO_ROOT/tests/lib/temp.sh"
new_test_temp_dir fixture
trap 'remove_test_temp_dir "$fixture"' EXIT

mkdir -p "$fixture/bin" "$fixture/home/.local/lib" "$fixture/home/Library/LaunchAgents"
cat > "$fixture/home/.local/lib/chezmoi-helpers.sh" <<'EOF'
eecho() { printf '%s\n' "$*"; }
vecho() { printf '%s\n' "$*"; }
EOF
cat > "$fixture/bin/uname" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "${TEST_OS:-Linux}"
EOF
cat > "$fixture/bin/id" <<'EOF'
#!/usr/bin/env bash
printf '501\n'
EOF
cat > "$fixture/bin/launchctl" <<'EOF'
#!/usr/bin/env bash
printf 'launchctl %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "${1:-}" = bootstrap ]; then
    exit "${TEST_BOOTSTRAP_STATUS:-0}"
fi
exit 0
EOF
cat > "$fixture/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
printf 'systemctl %s\n' "$*" >> "${TEST_CALLS:?}"
case "$*" in
    '--user show-environment') exit "${TEST_MANAGER_STATUS:-0}" ;;
    '--user is-enabled dotfiles-storage-cleanup.timer') exit "${TEST_ENABLED_STATUS:-1}" ;;
esac
EOF
chmod +x "$fixture/bin/uname" "$fixture/bin/id" "$fixture/bin/launchctl" "$fixture/bin/systemctl"

chezmoi --source "$REPO_ROOT" execute-template \
    < "$REPO_ROOT/private_Library/LaunchAgents/com.dotfiles.czclean.plist.tmpl" \
    > "$fixture/com.dotfiles.czclean.plist"
grep -Fq '<string>com.dotfiles.czclean</string>' "$fixture/com.dotfiles.czclean.plist"
grep -Fq '/.local/bin/czclean</string>' "$fixture/com.dotfiles.czclean.plist"
grep -Fq '<string>--yes</string>' "$fixture/com.dotfiles.czclean.plist"
if command -v plutil >/dev/null 2>&1; then
    plutil -lint "$fixture/com.dotfiles.czclean.plist" >/dev/null
fi
printf '[PASS] LaunchAgent plist renders cleanly\n'

run_setup() {
    local role="$1"
    : > "$fixture/calls"
    CHEZMOI_ROLE="$role" \
        chezmoi --source "$REPO_ROOT" execute-template \
        < "$REPO_ROOT/.chezmoiscripts/run_onchange_after_96-setup-storage-cleanup.sh.tmpl" \
        > "$fixture/setup.sh"
    HOME="$fixture/home" PATH="$fixture/bin:$PATH" TEST_CALLS="$fixture/calls" \
        bash "$fixture/setup.sh" > "$fixture/out" 2>&1
}

cp "$fixture/com.dotfiles.czclean.plist" "$fixture/home/Library/LaunchAgents/com.dotfiles.czclean.plist"
TEST_OS=Darwin run_setup workstation
test -d "$fixture/home/.local/state/chezmoi-maintenance"
grep -Fq -- 'launchctl bootout gui/501/com.dotfiles.czclean' "$fixture/calls"
grep -Fq -- "launchctl bootstrap gui/501 $fixture/home/Library/LaunchAgents/com.dotfiles.czclean.plist" "$fixture/calls"
printf '[PASS] macOS workstation setup creates state dir and bootstraps LaunchAgent\n'

TEST_OS=Darwin TEST_BOOTSTRAP_STATUS=1 run_setup workstation
grep -Fq 'launchd GUI session is unavailable' "$fixture/out"
printf '[PASS] macOS unavailable GUI launchd session warns without failing\n'

TEST_OS=Darwin run_setup server
grep -Fq -- 'launchctl bootout gui/501/com.dotfiles.czclean' "$fixture/calls"
if grep -Fq -- 'launchctl bootstrap' "$fixture/calls"; then exit 1; fi
printf '[PASS] macOS server role boots out existing LaunchAgent\n'

TEST_OS=Linux run_setup workstation
grep -Fq -- 'systemctl --user daemon-reload' "$fixture/calls"
grep -Fq -- 'systemctl --user enable --now dotfiles-storage-cleanup.timer' "$fixture/calls"
printf '[PASS] Linux workstation setup enables storage cleanup timer\n'

TEST_OS=Linux TEST_ENABLED_STATUS=0 run_setup server
grep -Fq -- 'systemctl --user disable --now dotfiles-storage-cleanup.timer' "$fixture/calls"
if grep -Fq -- 'systemctl --user enable --now' "$fixture/calls"; then exit 1; fi
printf '[PASS] Linux server role disables existing storage cleanup timer\n'

TEST_OS=Linux TEST_MANAGER_STATUS=1 run_setup workstation
if grep -Fq -- 'systemctl --user enable --now' "$fixture/calls"; then exit 1; fi
printf '[PASS] unavailable Linux user manager skips enabling cleanup timer\n'

for combo in 'darwin workstation' 'darwin server' 'linux workstation' 'linux server'; do
    read -r os role <<< "$combo"
    CHEZMOI_ROLE="$role" chezmoi --source "$REPO_ROOT" \
        --override-data "{\"chezmoi\":{\"os\":\"$os\"}}" \
        execute-template < "$REPO_ROOT/.chezmoiignore" > "$fixture/ignore"
    if [ "$os/$role" = darwin/workstation ]; then
        if grep -qx 'Library/' "$fixture/ignore"; then exit 1; fi
        grep -qx '\.config/systemd/user/dotfiles-storage-cleanup\.timer' "$fixture/ignore"
    elif [ "$os/$role" = linux/workstation ]; then
        grep -qx 'Library/' "$fixture/ignore"
        if grep -qx '\.config/systemd/user/dotfiles-storage-cleanup\.timer' "$fixture/ignore"; then exit 1; fi
    else
        grep -qx 'Library/' "$fixture/ignore"
        grep -qx '\.config/systemd/user/dotfiles-storage-cleanup\.timer' "$fixture/ignore"
    fi
done
printf '[PASS] .chezmoiignore gates LaunchAgent and systemd cleanup units by OS and role\n'
