#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
. "$REPO_ROOT/tests/lib/temp.sh"
new_test_temp_dir fixture
trap 'remove_test_temp_dir "$fixture"' EXIT

PRUNE="$REPO_ROOT/dot_local/bin/executable_quickshell-log-prune"
runtime="$fixture/run"
qs_root="$runtime/quickshell"
mkdir -p "$fixture/bin" "$fixture/home/.local/lib"

cat > "$fixture/bin/qs" <<'EOF'
#!/usr/bin/env bash
[ "$*" = 'list --all --json' ] || exit 64
[ "${TEST_QS_STATUS:-0}" = 0 ] || exit "$TEST_QS_STATUS"
printf '%s\n' "${TEST_QS_JSON:-[]}"
EOF
chmod +x "$fixture/bin/qs"

make_instance() {
    local id="$1" age_seconds="$2"
    mkdir -p "$qs_root/by-id/$id" "$qs_root/by-pid" "$qs_root/by-shell/shell"
    printf 'log\n' > "$qs_root/by-id/$id/log.qslog"
    ln -sfn "$qs_root/by-id/$id" "$qs_root/by-pid/$id"
    ln -sfn "$qs_root/by-id/$id" "$qs_root/by-shell/shell/$id"
    python3 -c 'import os, sys, time; t = time.time() - int(sys.argv[1]); os.utime(sys.argv[2], (t, t))' \
        "$age_seconds" "$qs_root/by-id/$id"
}

reset_fixture() {
    rm -rf -- "$qs_root"
    make_instance live 7200
    make_instance dead 7200
    make_instance fresh 60
}

run_prune() {
    XDG_RUNTIME_DIR="$runtime" PATH="$fixture/bin:$PATH" bash "$PRUNE"
}

reset_fixture
TEST_QS_JSON='[{"id":"live","pid":1}]' run_prune > "$fixture/out"
test -d "$qs_root/by-id/live"
test ! -e "$qs_root/by-id/dead"
test -d "$qs_root/by-id/fresh"
test -L "$qs_root/by-pid/live"
test ! -L "$qs_root/by-pid/dead"
test ! -L "$qs_root/by-shell/shell/dead"
grep -Fq 'Removed 1 ' "$fixture/out"
printf '[PASS] removes old stopped instances and keeps live and new ones\n'

reset_fixture
TEST_QS_JSON='[]' run_prune > /dev/null
test ! -e "$qs_root/by-id/live"
test -d "$qs_root/by-id/fresh"
printf '[PASS] an empty live list removes every old instance\n'

for failure in 'status' 'not-json' 'object' 'missing-id'; do
    reset_fixture
    case "$failure" in
        status) env_args=(TEST_QS_STATUS=3) ;;
        not-json) env_args=(TEST_QS_JSON='oops') ;;
        object) env_args=(TEST_QS_JSON='{"id":"live"}') ;;
        missing-id) env_args=(TEST_QS_JSON='[{"pid":1}]') ;;
    esac
    if env "${env_args[@]}" XDG_RUNTIME_DIR="$runtime" PATH="$fixture/bin:$PATH" \
        bash "$PRUNE" > /dev/null 2>&1; then
        exit 1
    fi
    test -d "$qs_root/by-id/dead"
done
printf '[PASS] a failed or unexpected qs list removes nothing\n'

rm -rf -- "$qs_root"
run_prune > /dev/null
printf '[PASS] a missing Quickshell runtime directory is a no-op\n'

if QUICKSHELL_LOG_PRUNE_MIN_AGE=x run_prune > /dev/null 2>&1; then exit 1; fi
printf '[PASS] a non-numeric minimum age is rejected\n'

cat > "$fixture/home/.local/lib/chezmoi-helpers.sh" <<'EOF'
eecho() { printf '%s\n' "$*"; }
vecho() { :; }
EOF
cat > "$fixture/bin/uname" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "${TEST_OS:-Linux}"
EOF
cat > "$fixture/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${TEST_CALLS:?}"
case "$*" in
    '--user show-environment') exit "${TEST_MANAGER_STATUS:-0}" ;;
    '--user is-enabled quickshell-log-prune.timer') exit "${TEST_ENABLED_STATUS:-1}" ;;
esac
EOF
chmod +x "$fixture/bin/uname" "$fixture/bin/systemctl"

run_setup() {
    local role="$1" profile="$2"
    : > "$fixture/calls"
    CHEZMOI_ROLE="$role" CHEZMOI_PROFILE="$profile" \
        chezmoi --source "$REPO_ROOT" execute-template \
        < "$REPO_ROOT/.chezmoiscripts/run_onchange_after_94-setup-quickshell-log-prune.sh.tmpl" \
        > "$fixture/setup.sh"
    HOME="$fixture/home" PATH="$fixture/bin:$PATH" TEST_CALLS="$fixture/calls" \
        bash "$fixture/setup.sh"
}

run_setup workstation omarchy
grep -Fq -- '--user enable --now quickshell-log-prune.timer' "$fixture/calls"
printf '[PASS] Omarchy workstation setup enables the prune timer\n'

for settings in 'server omarchy' 'workstation standard'; do
    read -r role profile <<< "$settings"
    TEST_ENABLED_STATUS=0 run_setup "$role" "$profile"
    grep -Fq -- '--user disable --now quickshell-log-prune.timer' "$fixture/calls"
    if grep -Fq -- '--user enable --now' "$fixture/calls"; then exit 1; fi
done
printf '[PASS] server and standard profiles disable an existing prune timer\n'

TEST_MANAGER_STATUS=1 run_setup workstation omarchy
if grep -Fq -- '--user enable --now' "$fixture/calls"; then exit 1; fi
printf '[PASS] an unavailable user manager does not enable the prune timer\n'

TEST_OS=Darwin run_setup workstation omarchy
test ! -s "$fixture/calls"
printf '[PASS] non-Linux setup skips systemd\n'

for settings in 'workstation omarchy' 'server omarchy' 'workstation standard'; do
    read -r role profile <<< "$settings"
    CHEZMOI_ROLE="$role" CHEZMOI_PROFILE="$profile" \
        chezmoi --source "$REPO_ROOT" execute-template < "$REPO_ROOT/.chezmoiignore" \
        > "$fixture/ignore"
    for target in '\.local/bin/quickshell-log-prune' '\.config/systemd/user/quickshell-log-prune\.timer'; do
        if [ "$role/$profile/$(uname -s)" = workstation/omarchy/Linux ]; then
            if grep -q "^$target\$" "$fixture/ignore"; then exit 1; fi
        else
            grep -q "^$target\$" "$fixture/ignore"
        fi
    done
done
printf '[PASS] prune targets use the Linux Omarchy workstation path gate\n'
