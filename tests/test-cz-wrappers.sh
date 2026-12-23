#!/usr/bin/env bash
set -u

SCRIPT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
. "$SCRIPT_ROOT/tests/lib/temp.sh"
ORIGINAL_PATH="$PATH"

PASS_COUNT=0
FAIL_COUNT=0
LAST_STATUS=0
LAST_SOURCE=""
LAST_CALLS=""
LAST_OUT=""
TEST_FIXTURE_ROOT=""

pass() {
    PASS_COUNT=$((PASS_COUNT + 1))
    printf '[PASS] %s\n' "$1"
}

fail() {
    FAIL_COUNT=$((FAIL_COUNT + 1))
    printf '[FAIL] %s\n' "$1"
    return 1
}

assert_eq() {
    local actual="$1"
    local expected="$2"
    local msg="$3"
    if [ "$actual" = "$expected" ]; then
        pass "$msg"
        return 0
    fi
    fail "$msg (got=$actual expected=$expected)"
}

assert_ne() {
    local actual="$1"
    local expected="$2"
    local msg="$3"
    if [ "$actual" != "$expected" ]; then
        pass "$msg"
        return 0
    fi
    fail "$msg (unexpectedly = $actual)"
}

assert_contains() {
    local file="$1"
    local pattern="$2"
    local msg="$3"
    if [ -f "$file" ] && grep -Fq -- "$pattern" "$file"; then
        pass "$msg"
        return 0
    fi
    fail "$msg"
}

assert_not_contains() {
    local file="$1"
    local pattern="$2"
    local msg="$3"
    if [ -f "$file" ] && ! grep -Fq -- "$pattern" "$file"; then
        pass "$msg"
        return 0
    fi
    fail "$msg"
}

assert_call_count_ge() {
    local file="$1"
    local pattern="$2"
    local minimum="$3"
    local msg="$4"
    local count

    count="$(grep -F -- "$pattern" "$file" | wc -l | tr -d ' ')"
    if [ "$count" -ge "$minimum" ]; then
        pass "$msg (count=$count)"
        return 0
    fi
    fail "$msg (count=$count minimum=$minimum)"
}

assert_order() {
    local file="$1"
    local first="$2"
    local second="$3"
    local msg="$4"
    local first_line second_line

    first_line="$(grep -nF -- "$first" "$file" | head -n1 | cut -d: -f1)"
    second_line="$(grep -nF -- "$second" "$file" | head -n1 | cut -d: -f1)"

    if [ -n "$first_line" ] && [ -n "$second_line" ] && [ "$first_line" -lt "$second_line" ]; then
        pass "$msg"
        return 0
    fi
    fail "$msg"
}

reset_test_state() {
    export BREW_CLEANUP_FAIL="0"
    export CZCLEAN_FAIL="0"
    export CHECK_UPDATES_OUTPUT=""
    export CHECK_UPDATES_STATUS="0"
    export PACMAN_QUERY_STATUS="0"
    export HOMEBREW_NO_AUTO_UPDATE=""
    export EXPECT_VERBOSE="0"
    export OMARCHY_UPDATE_STATUS="0"
    export MISE_STATUS="0"
    export GITHUB_SCAN_STATUS="0"
    unset WRAPPER_TOOL_PATH
}

create_fixture() {
    local root="$1"
    local source="$root/source"

    mkdir -p "$source/.jj" "$source/scripts" "$root/.local/lib" "$root/bin"
    : > "$root/calls.log"

    printf '%s\n' "[chezmoi]" > "$source/.chezmoidata.toml"
    printf '%s\n' "[external]" > "$source/.chezmoiexternal.toml.tmpl"

    cp "$SCRIPT_ROOT/dot_local/private_lib/chezmoi-update-helpers.sh" "$root/.local/lib/chezmoi-update-helpers.sh"

    cat > "$source/scripts/scan-github-text.py" <<'EOF'
import os
import sys

with open(os.environ["TEST_CALL_LOG"], "a") as log:
    log.write("CMD|scan-github-text|args=" + " ".join(sys.argv[1:]) + "\n")
sys.exit(int(os.environ["GITHUB_SCAN_STATUS"]))
EOF

    cat > "$root/bin/chezmoi" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"

log_call() {
    printf 'CMD|chezmoi|args=%s|CHEZMOI_SOURCE_DIR=%s|CHEZMOI_DIR=%s|VERBOSE=%s|CHEZMOI_MACOS_MAINTENANCE_MODE=%s\n' \
        "$*" "${CHEZMOI_SOURCE_DIR-<unset>}" "${CHEZMOI_DIR-<unset>}" "${VERBOSE-<unset>}" "${CHEZMOI_MACOS_MAINTENANCE_MODE-<unset>}" >> "$log_file"
}

log_call "$@"

if [ "${1-}" = "source-path" ]; then
    printf '%s\n' "${CHEZMOI_STUB_SOURCE:-$HOME/.local/share/chezmoi}"
    exit "${CHEZMOI_SOURCE_PATH_STATUS:-0}"
fi

if [ "${1-}" = "diff" ]; then
    printf '%s\n' "${CHEZMOI_DIFF_OUTPUT:-}"
    exit 0
fi

if [ "${1-}" = "apply" ]; then
    if [ "${EXPECT_CHEZMOI_SOURCE_ARG:-0}" = "1" ] && [ "${CHEZMOI_DIR-}" = "" ]; then
        echo "expected CHEZMOI_DIR for selected source" >&2
        exit 3
    fi
fi

exit "${CHEZMOI_STATUS:-0}"
EOF
    chmod +x "$root/bin/chezmoi"

    cat > "$root/bin/jj" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"
diff_index_file="${JJ_DIFF_INDEX_FILE:-${TEST_CALL_LOG}.jj.diff-index}"

has_root=0
has_diff=0
has_summary=0
for arg in "$@"; do
    case "$arg" in
        root) has_root=1 ;;
        diff) has_diff=1 ;;
        --summary) has_summary=1 ;;
    esac
done

printf 'CMD|jj|args=%s\n' "$*" >> "$log_file"

if [ "$has_root" -eq 1 ] && [ "$has_diff" -eq 0 ]; then
    printf '%s\n' "${JJ_STUB_ROOT:-$HOME/.local/share/chezmoi}"
    exit "${JJ_STUB_ROOT_STATUS:-0}"
fi

if [ "$has_diff" -eq 1 ] && [ "$has_summary" -eq 1 ]; then
    count="$(cat "$diff_index_file" 2>/dev/null || true)"
    count="${count:-0}"
    count=$((count + 1))
    printf '%s' "$count" > "$diff_index_file"

    if [ "$count" -eq 1 ]; then
        printf '%s\n' "${JJ_DIFF_SUMMARY_PRE:-${JJ_DIFF_SUMMARY:-}}"
    else
        printf '%s\n' "${JJ_DIFF_SUMMARY_POST:-${JJ_DIFF_SUMMARY:-}}"
    fi
    exit "${JJ_DIFF_STATUS:-0}"
fi

exit "${JJ_STUB_STATUS:-0}"
EOF
    chmod +x "$root/bin/jj"

    cat > "$root/bin/jj-sync-trunk" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"

if [ "${EXPECT_VERBOSE:-0}" = "1" ] && [ "${VERBOSE:-false}" != "true" ]; then
    printf 'CMD|jj-sync-trunk|args=%s|VERBOSE=%s|blocking=1\n' "$*" "${VERBOSE-<unset>}" >> "$log_file"
    exit 72
fi

printf 'CMD|jj-sync-trunk|args=%s|VERBOSE=%s\n' "$*" "${VERBOSE-<unset>}" >> "$log_file"
exit "${JJ_SYNC_STATUS:-0}"
EOF
    chmod +x "$root/bin/jj-sync-trunk"

    cat > "$root/bin/czuf" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"
printf 'CMD|czuf|args=%s|VERBOSE=%s|CHEZMOI_MACOS_MAINTENANCE_MODE=%s\n' \
    "$*" "${VERBOSE-<unset>}" "${CHEZMOI_MACOS_MAINTENANCE_MODE-<unset>}" >> "$log_file"
exit "${CZUF_STATUS:-0}"
EOF
    chmod +x "$root/bin/czuf"

    cat > "$root/bin/sudo" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"
printf 'CMD|sudo|args=%s\n' "$*" >> "$log_file"
if [ "${SUDO_STATUS:-0}" -ne 0 ]; then
    exit "$SUDO_STATUS"
fi
if [ "${1:-}" = "-v" ]; then
    exit 0
fi
exec "$@"
EOF
    chmod +x "$root/bin/sudo"

    cat > "$root/bin/pacman" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"
cmd="$1"
printf 'CMD|pacman|args=%s\n' "$*" >> "$log_file"

if [ "$cmd" = "-Syu" ] && [ "${PACMAN_UPDATE_FAIL:-0}" = "1" ]; then
    exit 1
fi

if [ "$cmd" = "-Syu" ] || [ "$cmd" = "-Qu" ]; then
    printf '%s\n' "${PACMAN_OUT:-}"
fi
if [ "$cmd" = "-Qu" ]; then
    exit "${PACMAN_QUERY_STATUS:-0}"
fi
exit 0
EOF
    chmod +x "$root/bin/pacman"

    cat > "$root/bin/omarchy" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf 'CMD|omarchy|args=%s|MISE_QUIET=%s\n' "$*" "${MISE_QUIET-<unset>}" >> "${TEST_CALL_LOG:?}"
exit "${OMARCHY_UPDATE_STATUS:-0}"
EOF
    chmod +x "$root/bin/omarchy"

    cat > "$root/bin/checkupdates" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"
printf 'CMD|checkupdates|args=%s\n' "$*" >> "$log_file"
printf '%s\n' "${CHECK_UPDATES_OUTPUT:-}"
exit "${CHECK_UPDATES_STATUS:-0}"
EOF
    chmod +x "$root/bin/checkupdates"

    cat > "$root/bin/brew" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
log_file="${TEST_CALL_LOG:?missing TEST_CALL_LOG}"
printf 'CMD|brew|args=%s|HOMEBREW_NO_AUTO_UPDATE=%s\n' "$*" "${HOMEBREW_NO_AUTO_UPDATE-<unset>}" >> "$log_file"

case "$1" in
    outdated)
        printf '%s\n' "${BREW_OUTDATED_OUTPUT:-}"
        ;;
    cleanup)
        if [ "${BREW_CLEANUP_FAIL:-0}" = "1" ]; then
            echo "brew cleanup simulated failure" >&2
            exit 1
        fi
        ;;
    *)
        ;;
esac

exit 0
EOF
    chmod +x "$root/bin/brew"

    cat > "$root/bin/mise" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf 'CMD|mise|args=%s|PWD=%s|MISE_QUIET=%s\n' "$*" "$PWD" "${MISE_QUIET-<unset>}" >> "${TEST_CALL_LOG:?}"
exit "${MISE_STATUS:-0}"
EOF
    chmod +x "$root/bin/mise"

    cat > "$root/bin/czclean" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf 'CMD|czclean|args=%s\n' "$*" >> "${TEST_CALL_LOG:?}"
if [ "${CZCLEAN_FAIL:-0}" = "1" ]; then
    echo "czclean simulated failure" >&2
    exit 1
fi
exit 0
EOF
    chmod +x "$root/bin/czclean"
}

run_wrapper() {
    local fixture="$1"
    local wrapper="$2"
    local ostype="$3"
    shift 3
    local args=("$@")

    LAST_SOURCE="$fixture/source"
    LAST_OUT="$fixture/${wrapper}.out"
    LAST_CALLS="$fixture/calls.log"

    : > "$LAST_OUT"
    : > "$LAST_CALLS"

    if (
        export HOME="$fixture"
        export PATH="$fixture/bin:${WRAPPER_TOOL_PATH:-$ORIGINAL_PATH}"
        export OSTYPE="$ostype"
        export TEST_CALL_LOG="$LAST_CALLS"
        export TEST_SOURCE_DIR="$LAST_SOURCE"
        export CHEZMOI_SOURCE_DIR=""
        export CHEZMOI_DIR=""
        export CHEZMOI_STUB_SOURCE="$LAST_SOURCE"
        unset MISE_QUIET
        export MISE_STATUS="${MISE_STATUS:-0}"
        export BREW_CLEANUP_FAIL="${BREW_CLEANUP_FAIL:-0}"
        export CZCLEAN_FAIL="${CZCLEAN_FAIL:-0}"
        export HOMEBREW_NO_AUTO_UPDATE="${HOMEBREW_NO_AUTO_UPDATE:-}"
        export EXPECT_VERBOSE="${EXPECT_VERBOSE:-0}"
        export CHECK_UPDATES_OUTPUT="${CHECK_UPDATES_OUTPUT:-}"
        export CHECK_UPDATES_STATUS="${CHECK_UPDATES_STATUS:-0}"
        export PACMAN_QUERY_STATUS="${PACMAN_QUERY_STATUS:-0}"
        export JJ_STUB_ROOT="$LAST_SOURCE"
        if [ "${#args[@]}" -eq 0 ]; then
            bash "${SCRIPT_ROOT}/dot_local/bin/executable_${wrapper}"
        else
            bash "${SCRIPT_ROOT}/dot_local/bin/executable_${wrapper}" "${args[@]}"
        fi
    ) > "$LAST_OUT" 2>&1; then
        LAST_STATUS=0
    else
        LAST_STATUS=$?
    fi
}

assert_czl_full_sequence() {
    local calls="$1"

    assert_contains "$calls" "CMD|chezmoi|args=source-path" "czl resolves selected source through helper"
    assert_contains "$calls" "CMD|sudo|args=-v" "czl refreshes sudo credentials"
    assert_contains "$calls" "CMD|czuf|args=" "czl runs czuf"
    assert_contains "$calls" "CMD|mise|args=install|PWD=$(dirname "$calls")|MISE_QUIET=<unset>" "czl installs the locked mise tools from home without MISE_QUIET"
    assert_contains "$calls" "CMD|omarchy|args=update|MISE_QUIET=1" "czl silences omarchy-update-mise range notices during Omarchy update"
    assert_contains "$calls" "CMD|czclean|args=--yes" "czl runs safe storage cleanup after updates"
    assert_not_contains "$calls" "CMD|pacman|args=-Syu" "czl avoids direct pacman upgrades on Omarchy"
    assert_not_contains "$calls" " apply" "czl leaves the apply to czuf"
    assert_order "$calls" "CMD|czuf|args=" "CMD|mise|args=install" "czl applies the source before mise installs"
    assert_order "$calls" "CMD|mise|args=install" "CMD|omarchy|args=update" "czl installs mise tools before system updates"
    assert_order "$calls" "CMD|omarchy|args=update" "CMD|czclean|args=--yes" "czl runs storage cleanup after system updates"
    assert_order "$calls" "CMD|czclean|args=--yes" "CMD|scan-github-text|args=--private-names --weekly" "czl checks GitHub text last"
}

assert_czm_full_shape() {
    local calls="$1"

    assert_contains "$calls" "CMD|chezmoi|args=source-path" "czm resolves selected source through helper"
    assert_contains "$calls" "CMD|czuf|args=" "czm runs czuf"
    assert_contains "$calls" "CHEZMOI_MACOS_MAINTENANCE_MODE=1" "czm sets mac maintenance mode for czuf"
    assert_contains "$calls" "CMD|mise|args=install|PWD=$(dirname "$calls")" "czm installs the locked mise tools from home"
    assert_contains "$calls" "CMD|brew|args=update" "czm checks brew update"
    assert_contains "$calls" "CMD|brew|args=upgrade --cask --greedy --yes|" "czm upgrades greedy casks without a confirmation prompt"
    assert_contains "$calls" "CMD|brew|args=upgrade --formula --yes|" "czm upgrades formulae without a confirmation prompt"
    assert_contains "$calls" "CMD|czclean|args=--yes" "czm runs safe storage cleanup after Homebrew upgrades"
    assert_order "$calls" "CMD|czuf|args=" "CMD|mise|args=install" "czm applies the source before mise installs"
    assert_order "$calls" "CMD|brew|args=update" "CMD|brew|args=upgrade --cask --greedy --yes|" "czm updates Homebrew before cask upgrades"
    assert_order "$calls" "CMD|brew|args=upgrade --cask --greedy --yes|" "CMD|brew|args=upgrade --formula --yes|" "czm upgrades casks before formulae"
    assert_order "$calls" "CMD|brew|args=upgrade --formula --yes|" "CMD|czclean|args=--yes" "czm runs storage cleanup after formula upgrades"
    assert_order "$calls" "CMD|czclean|args=--yes" "CMD|scan-github-text|args=--private-names --weekly" "czm checks GitHub text last"
    assert_not_contains "$calls" " apply" "czm leaves the apply to czuf"
}

assert_plan_calls() {
    local calls="$1"

    assert_contains "$calls" "CMD|jj-sync-trunk|args=--dry-run --no-fetch" "plan invokes dry-run trunk sync"
    assert_contains "$calls" " diff" "plan asks for chezmoi diff"
    assert_not_contains "$calls" "CMD|mise|" "plan does not install mise tools"
    assert_not_contains "$calls" "CMD|czuf|args=" "plan does not run czuf"
    assert_not_contains "$calls" "CMD|sudo|" "plan does not refresh sudo"
    assert_not_contains "$calls" "CMD|pacman|args=-Syu" "plan does not perform pacman upgrade"
    assert_not_contains "$calls" "CMD|brew|args=update" "plan does not run brew update"
    assert_not_contains "$calls" "CMD|brew|args=upgrade" "plan does not run brew upgrade"
    assert_not_contains "$calls" "CMD|brew|args=cleanup" "plan does not run brew cleanup"
    assert_not_contains "$calls" "CMD|czclean|" "plan does not run czclean"
    assert_not_contains "$calls" "CMD|scan-github-text|" "plan does not check GitHub text"
    assert_not_contains "$calls" " apply" "plan does not apply"
}

run_test() {
    local test_name="$1"
    local test_fn="$2"
    local before_failures="$FAIL_COUNT"

    printf '\n[TEST] %s\n' "$test_name"
    if "$test_fn"; then
        pass "$test_name"
    else
        if [ "$FAIL_COUNT" -eq "$before_failures" ]; then
            fail "$test_name"
        fi
    fi
    if [ -n "$TEST_FIXTURE_ROOT" ] && [ -d "$TEST_FIXTURE_ROOT" ]; then
        remove_test_temp_dir "$TEST_FIXTURE_ROOT" || FAIL_COUNT=$((FAIL_COUNT + 1))
    fi
    TEST_FIXTURE_ROOT=""
}


test_czl_full_run() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state

    run_wrapper "$fixture" czl "linux-gnu"
    assert_eq "$LAST_STATUS" "0" "czl exits successfully"
    assert_czl_full_sequence "$LAST_CALLS"
}

test_retired_and_unknown_flags() {
    local fixture wrapper ostype flag
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state

    for wrapper in czl czm; do
        ostype=linux-gnu
        [ "$wrapper" = czl ] || ostype=darwin
        for flag in --bogus --system-only --bump-pins; do
            run_wrapper "$fixture" "$wrapper" "$ostype" "$flag"
            assert_eq "$LAST_STATUS" "2" "$wrapper $flag exits with code 2"
            assert_eq "$(cat "$LAST_CALLS")" "" "$wrapper $flag fails before any command"
        done
    done
}

test_mise_failure_stops_followup() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state
    export CZL_PACMAN_LOCK="$fixture/no-lock"
    export MISE_STATUS=9

    run_wrapper "$fixture" czl "linux-gnu"
    assert_eq "$LAST_STATUS" "9" "czl stops when mise install fails"
    assert_not_contains "$LAST_CALLS" "CMD|omarchy|" "failed mise install skips the Omarchy update"

    run_wrapper "$fixture" czm "darwin"
    assert_eq "$LAST_STATUS" "9" "czm stops when mise install fails"
    assert_not_contains "$LAST_CALLS" "CMD|brew|args=update" "failed mise install skips Homebrew"
}

test_czl_omarchy_failure_stops_followup() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state
    export CZL_PACMAN_LOCK="$fixture/no-lock"
    export OMARCHY_UPDATE_STATUS=23

    run_wrapper "$fixture" czl "linux-gnu"
    assert_eq "$LAST_STATUS" "23" "Omarchy failure preserves its status"
    assert_not_contains "$LAST_CALLS" "CMD|pacman|args=-Syu" "failed Omarchy update does not fall back to pacman"
    assert_not_contains "$LAST_CALLS" "CMD|czclean|" "failed Omarchy update skips storage cleanup"
}

test_czl_plain_arch_fallback() {
    local fixture tool
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state
    export CZL_PACMAN_LOCK="$fixture/no-lock"
    rm "$fixture/bin/omarchy"
    for tool in bash cat python3; do
        ln -s "$(command -v "$tool")" "$fixture/bin/$tool"
    done
    export WRAPPER_TOOL_PATH="$fixture/bin"

    run_wrapper "$fixture" czl "linux-gnu"
    assert_eq "$LAST_STATUS" "0" "plain Arch maintenance still succeeds"
    assert_contains "$LAST_CALLS" "CMD|pacman|args=-Syu --noconfirm" "plain Arch keeps its native updater"
    assert_not_contains "$LAST_CALLS" "CMD|omarchy|" "plain Arch does not call Omarchy"
}

test_czl_plan_mode_nonmutating() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state

    run_wrapper "$fixture" czl "linux-gnu" --plan
    assert_eq "$LAST_STATUS" "0" "czl --plan succeeds"
    assert_plan_calls "$LAST_CALLS"
    if grep -Fq -- "CMD|checkupdates|" "$LAST_CALLS" || grep -Fq -- "CMD|pacman|args=-Qu" "$LAST_CALLS"; then
        pass "plan checks available Arch updates"
    else
        fail "plan checks available Arch updates"
    fi
}

test_czl_plan_handles_checkupdates_statuses() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state

    CHECK_UPDATES_STATUS="2"
    run_wrapper "$fixture" czl "linux-gnu" --plan
    assert_eq "$LAST_STATUS" "0" "checkupdates no-update status 2 is nonfatal"

    CHECK_UPDATES_STATUS="5"
    run_wrapper "$fixture" czl "linux-gnu" --plan
    assert_eq "$LAST_STATUS" "5" "unexpected checkupdates failure propagates"
}

test_czl_plan_handles_pacman_query_statuses() {
    local fixture saved_original_path
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state

    rm -f "$fixture/bin/checkupdates"
    mkdir -p "$fixture/system-bin"
    ln -s "$(command -v bash)" "$fixture/system-bin/bash"
    saved_original_path="$ORIGINAL_PATH"
    ORIGINAL_PATH="$fixture/system-bin"

    PACMAN_QUERY_STATUS="1"
    run_wrapper "$fixture" czl "linux-gnu" --plan
    assert_eq "$LAST_STATUS" "0" "pacman -Qu no-update status 1 is nonfatal"

    PACMAN_QUERY_STATUS="5"
    run_wrapper "$fixture" czl "linux-gnu" --plan
    assert_eq "$LAST_STATUS" "5" "unexpected pacman -Qu failure propagates"

    ORIGINAL_PATH="$saved_original_path"
}

test_czm_full_run() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state

    run_wrapper "$fixture" czm "darwin"
    assert_eq "$LAST_STATUS" "0" "czm exits successfully"
    assert_czm_full_shape "$LAST_CALLS"
}

test_czm_plan_mode_nonmutating() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state

    run_wrapper "$fixture" czm "darwin" --plan
    assert_eq "$LAST_STATUS" "0" "czm --plan succeeds"
    assert_plan_calls "$LAST_CALLS"
    assert_contains "$LAST_CALLS" "CMD|brew|args=outdated --formula|HOMEBREW_NO_AUTO_UPDATE=1" "darwin plan calls brew outdated formula"
    assert_contains "$LAST_CALLS" "CMD|brew|args=outdated --cask --greedy|HOMEBREW_NO_AUTO_UPDATE=1" "darwin plan reports the greedy casks that full mode upgrades"
}

test_czm_cleanup_warning_nonfatal() {
    local fixture tool
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state
    CZCLEAN_FAIL="1"

    run_wrapper "$fixture" czm "darwin"
    assert_eq "$LAST_STATUS" "0" "czm ignores non-fatal czclean failure"
    assert_contains "$LAST_CALLS" "CMD|czclean|args=--yes" "czclean is attempted"
    assert_contains "$LAST_OUT" "warning" "czclean warning is emitted to output"

    reset_test_state
    rm -f "$fixture/bin/czclean"
    for tool in bash cat python3; do
        ln -s "$(command -v "$tool")" "$fixture/bin/$tool"
    done
    export WRAPPER_TOOL_PATH="$fixture/bin"
    BREW_CLEANUP_FAIL="1"

    run_wrapper "$fixture" czm "darwin"
    assert_eq "$LAST_STATUS" "0" "czm ignores non-fatal fallback brew cleanup failure"
    assert_contains "$LAST_CALLS" "CMD|brew|args=cleanup --prune=14|" "fallback 14-day brew cleanup is attempted"
    assert_contains "$LAST_OUT" "warning" "fallback brew cleanup warning is emitted to output"
}

test_czl_cleanup_warning_nonfatal() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state
    CZCLEAN_FAIL="1"

    run_wrapper "$fixture" czl "linux-gnu"
    assert_eq "$LAST_STATUS" "0" "czl ignores non-fatal czclean failure"
    assert_contains "$LAST_CALLS" "CMD|czclean|args=--yes" "czl attempts czclean"
    assert_contains "$LAST_OUT" "warning" "czl emits warning on czclean failure"
}

test_github_text_warning_nonfatal() {
    local fixture wrapper ostype
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state
    export CZL_PACMAN_LOCK="$fixture/no-lock"
    GITHUB_SCAN_STATUS="1"

    for wrapper in czl czm; do
        ostype=linux-gnu
        [ "$wrapper" = czl ] || ostype=darwin
        run_wrapper "$fixture" "$wrapper" "$ostype"
        assert_eq "$LAST_STATUS" "0" "$wrapper continues after a finding in GitHub text"
        assert_contains "$LAST_OUT" "$wrapper: warning: the weekly check of GitHub text" "$wrapper reports the finding as a warning"
        assert_contains "$LAST_OUT" "==> $wrapper complete." "$wrapper completes after the warning"
    done

    rm "$fixture/source/scripts/scan-github-text.py"
    run_wrapper "$fixture" czm "darwin"
    assert_eq "$LAST_STATUS" "0" "czm works with a source that does not have the check"
    assert_not_contains "$LAST_OUT" "warning: the weekly check" "a source without the check gives no warning"
}

test_verbose_sets_verbosity_context() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"
    reset_test_state
    EXPECT_VERBOSE="1"

    run_wrapper "$fixture" czl "linux-gnu" --plan --verbose
    assert_eq "$LAST_STATUS" "0" "czl --plan --verbose succeeds"
    assert_contains "$LAST_CALLS" "--remote origin|VERBOSE=true" "verbose sets VERBOSE=true for sync and trace output"

    run_wrapper "$fixture" czm "darwin" --plan --verbose
    assert_eq "$LAST_STATUS" "0" "czm --plan --verbose succeeds"
    assert_contains "$LAST_CALLS" "--remote origin|VERBOSE=true" "verbose sets VERBOSE=true for darwin plan"
}

run_test "czl full run" test_czl_full_run
run_test "retired and unknown flags" test_retired_and_unknown_flags
run_test "mise failure stops follow-up" test_mise_failure_stops_followup
run_test "czl Omarchy failure stops follow-up" test_czl_omarchy_failure_stops_followup
run_test "czl plain Arch fallback" test_czl_plain_arch_fallback
run_test "czl --plan non-mutating" test_czl_plan_mode_nonmutating
run_test "czl --plan checkupdates statuses" test_czl_plan_handles_checkupdates_statuses
run_test "czl --plan pacman query statuses" test_czl_plan_handles_pacman_query_statuses
run_test "czm full run" test_czm_full_run
run_test "czm --plan non-mutating" test_czm_plan_mode_nonmutating
run_test "czm cleanup warning is nonfatal" test_czm_cleanup_warning_nonfatal
run_test "czl cleanup warning is nonfatal" test_czl_cleanup_warning_nonfatal
run_test "GitHub text warning is nonfatal" test_github_text_warning_nonfatal
run_test "--verbose sets VERBOSE=true and trace" test_verbose_sets_verbosity_context

printf '\nTests passed: %s\n' "$PASS_COUNT"
printf 'Tests failed: %s\n' "$FAIL_COUNT"
[ "$FAIL_COUNT" -eq 0 ]
