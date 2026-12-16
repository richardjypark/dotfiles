#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# shellcheck disable=SC1091
. "$REPO_ROOT/tests/lib/temp.sh"
CZCLEAN="$REPO_ROOT/dot_local/bin/executable_czclean"

PASS_COUNT=0
FAIL_COUNT=0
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

assert_contains() {
    local file="$1" pattern="$2" msg="$3"
    if [ -f "$file" ] && grep -Fq -- "$pattern" "$file"; then
        pass "$msg"
    else
        fail "$msg (missing: $pattern)"
    fi
}

assert_not_contains() {
    local file="$1" pattern="$2" msg="$3"
    if [ -f "$file" ] && ! grep -Fq -- "$pattern" "$file"; then
        pass "$msg"
    else
        fail "$msg (unexpected: $pattern)"
    fi
}

set_age_days() {
    local target="$1" days="$2"
    python3 -c 'import os, sys, time; t = time.time() - int(sys.argv[2]) * 86400; os.utime(sys.argv[1], (t, t))' \
        "$target" "$days"
}

create_fixture() {
    local root="$1"
    local home="$root/home"
    local bin="$root/bin"

    mkdir -p "$bin" \
        "$home/.local/bin" \
        "$home/.cache/chezmoi-downloads" \
        "$home/.cache/uv" \
        "$home/.npm" \
        "$home/Library/Caches/Homebrew" \
        "$home/Library/Caches/mise" \
        "$home/Library/Caches/go-build" \
        "$home/Library/Caches/com.spotify.client" \
        "$home/Library/Caches/BraveSoftware" \
        "$home/Library/Caches/ms-playwright" \
        "$home/Library/Caches/ledger-live-desktop-updater" \
        "$home/Library/Application Support/BraveSoftware/Brave-Browser" \
        "$home/Library/Developer/Xcode/DerivedData" \
        "$home/Library/Developer/Xcode/iOS DeviceSupport" \
        "$home/Library/Developer/XCTestDevices" \
        "$home/.local/share/mise/installs/node/24.21.0/bin" \
        "$home/.local/share/mise/installs/pnpm/10.30.3/bin"

    : > "$root/calls.log"
    printf 'old\n' > "$home/.cache/chezmoi-downloads/old-archive.tar.gz"
    printf 'new\n' > "$home/.cache/chezmoi-downloads/new-archive.tar.gz"
    set_age_days "$home/.cache/chezmoi-downloads/old-archive.tar.gz" 20
    set_age_days "$home/.cache/chezmoi-downloads/new-archive.tar.gz" 2
    printf 'profile\n' > "$home/Library/Application Support/BraveSoftware/Brave-Browser/Preferences"
    printf 'cache\n' > "$home/Library/Caches/com.spotify.client/data"
    printf 'cache\n' > "$home/Library/Caches/BraveSoftware/data"
    printf 'cache\n' > "$home/Library/Caches/ms-playwright/browser"
    printf 'cache\n' > "$home/Library/Caches/ledger-live-desktop-updater/pkg"
    printf 'derived\n' > "$home/Library/Developer/Xcode/DerivedData/build"
    printf 'symbols\n' > "$home/Library/Developer/Xcode/iOS DeviceSupport/symbols"
    printf 'xctest\n' > "$home/Library/Developer/XCTestDevices/device"
    printf '#!/bin/sh\n' > "$home/.local/share/mise/installs/node/24.21.0/bin/user-tool"
    chmod +x "$home/.local/share/mise/installs/node/24.21.0/bin/user-tool"
    ln -s "$home/.local/share/mise/installs/node/24.21.0/bin/user-tool" "$home/.local/bin/user-tool"

    cat > "$bin/uname" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "${TEST_OS:-Darwin}"
EOF
    cat > "$bin/brew" <<'EOF'
#!/usr/bin/env bash
printf 'brew %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "${1:-}" = "--cache" ]; then
    printf '%s/Library/Caches/Homebrew\n' "$HOME"
fi
EOF
    cat > "$bin/mise" <<'EOF'
#!/usr/bin/env bash
printf 'mise %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "${1:-}" = "-C" ]; then
    shift 2
fi
case "$*" in
    "ls --prunable --no-header")
        printf 'node  24.21.0\n'
        printf 'pnpm  10.30.3\n'
        ;;
    "where node@24.21.0")
        printf '%s/.local/share/mise/installs/node/24.21.0\n' "$HOME"
        ;;
    "where pnpm@10.30.3")
        printf '%s/.local/share/mise/installs/pnpm/10.30.3\n' "$HOME"
        ;;
    "prune --yes --tools "*|"cache clear")
        ;;
    *)
        exit 2
        ;;
esac
EOF
    cat > "$bin/npm" <<'EOF'
#!/usr/bin/env bash
printf 'npm %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "$*" = "config get cache" ]; then
    printf '%s/.npm\n' "$HOME"
fi
EOF
    cat > "$bin/pnpm" <<'EOF'
#!/usr/bin/env bash
printf 'pnpm %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "$*" = "store path" ]; then
    printf '%s/Library/pnpm/store\n' "$HOME"
fi
EOF
    cat > "$bin/yarn" <<'EOF'
#!/usr/bin/env bash
printf 'yarn %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "$*" = "cache dir" ]; then
    printf '%s/Library/Caches/Yarn\n' "$HOME"
fi
EOF
    cat > "$bin/uv" <<'EOF'
#!/usr/bin/env bash
printf 'uv %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "$*" = "cache dir" ]; then
    printf '%s/.cache/uv\n' "$HOME"
fi
EOF
    cat > "$bin/go" <<'EOF'
#!/usr/bin/env bash
printf 'go %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "$*" = "env GOCACHE" ]; then
    printf '%s/Library/Caches/go-build\n' "$HOME"
fi
EOF
    cat > "$bin/python3" <<'EOF'
#!/usr/bin/env bash
printf 'python3 %s\n' "$*" >> "${TEST_CALLS:?}"
if [ "$*" = "-m pip cache dir" ]; then
    printf '%s/Library/Caches/pip\n' "$HOME"
fi
EOF
    cat > "$bin/xcrun" <<'EOF'
#!/usr/bin/env bash
printf 'xcrun %s\n' "$*" >> "${TEST_CALLS:?}"
EOF
    chmod +x "$bin/uname" "$bin/brew" "$bin/mise" "$bin/npm" "$bin/pnpm" "$bin/yarn" "$bin/uv" "$bin/go" "$bin/python3" "$bin/xcrun"
}

run_czclean() {
    local root="$1"
    shift
    : > "$root/calls.log"
    HOME="$root/home" PATH="$root/bin:/usr/bin:/bin" TEST_CALLS="$root/calls.log" TEST_OS="${TEST_OS:-Darwin}" \
        bash "$CZCLEAN" "$@" > "$root/out.log" 2>&1
}

run_test() {
    local name="$1" fn="$2"
    printf '\n[TEST] %s\n' "$name"
    "$fn"
    if [ -n "$TEST_FIXTURE_ROOT" ] && [ -d "$TEST_FIXTURE_ROOT" ]; then
        remove_test_temp_dir "$TEST_FIXTURE_ROOT"
    fi
    TEST_FIXTURE_ROOT=""
}

test_dry_run_is_nonmutating() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"

    run_czclean "$fixture"
    assert_contains "$fixture/out.log" "[dry-run] Homebrew cleanup (older than 14 days): brew cleanup --prune=14" "dry-run previews 14-day brew prune"
    assert_contains "$fixture/out.log" "[dry-run] mise prune pnpm: mise -C $fixture/home prune --yes --tools pnpm" "dry-run previews safe mise prune"
    assert_contains "$fixture/out.log" "[skip] mise prune node:" "dry-run skips symlinked mise tool"
    assert_contains "$fixture/out.log" "[dry-run] Go build cache clean: go clean -cache" "dry-run previews go clean"
    assert_contains "$fixture/out.log" "old-archive.tar.gz" "dry-run lists aged chezmoi download"
    assert_not_contains "$fixture/calls.log" "brew cleanup" "dry-run does not execute brew cleanup"
    assert_not_contains "$fixture/calls.log" "prune --yes" "dry-run does not execute mise prune"
    assert_not_contains "$fixture/calls.log" "go clean" "dry-run does not execute go clean"
    test -f "$fixture/home/.cache/chezmoi-downloads/old-archive.tar.gz"
    test -d "$fixture/home/Library/Developer/Xcode/DerivedData"
    test -d "$fixture/home/Library/Caches/com.spotify.client"
    pass "dry-run leaves all files untouched"
}

test_conservative_yes_runs_safe_pruning() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"

    run_czclean "$fixture" --yes
    assert_contains "$fixture/calls.log" "brew cleanup --prune=14" "conservative mode runs 14-day brew cleanup"
    assert_not_contains "$fixture/calls.log" "brew autoremove" "conservative mode skips brew autoremove"
    assert_contains "$fixture/calls.log" "mise -C $fixture/home prune --yes --tools pnpm" "conservative mode prunes safe mise tools"
    assert_not_contains "$fixture/calls.log" "prune --yes --tools node" "conservative mode keeps symlinked node version"
    assert_contains "$fixture/calls.log" "mise -C $fixture/home cache clear" "conservative mode clears mise cache"
    assert_contains "$fixture/calls.log" "npm cache verify" "conservative mode verifies npm cache"
    assert_contains "$fixture/calls.log" "uv cache prune" "conservative mode prunes uv cache"
    assert_contains "$fixture/calls.log" "go clean -cache" "conservative mode cleans go build cache"
    assert_not_contains "$fixture/calls.log" "xcrun simctl" "conservative mode skips Xcode simulators"
    test ! -e "$fixture/home/.cache/chezmoi-downloads/old-archive.tar.gz"
    test -f "$fixture/home/.cache/chezmoi-downloads/new-archive.tar.gz"
    test -d "$fixture/home/Library/Developer/Xcode/DerivedData"
    test -d "$fixture/home/Library/Caches/com.spotify.client"
    pass "conservative mode removes aged downloads and preserves recent files and opt-in scopes"
}

test_custom_age_and_aggressive_flags() {
    local fixture rc
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"

    run_czclean "$fixture" --yes --cache-age-days 30
    assert_contains "$fixture/calls.log" "brew cleanup --prune=30" "custom --cache-age-days updates brew prune window"
    test -f "$fixture/home/.cache/chezmoi-downloads/old-archive.tar.gz"
    pass "custom --cache-age-days 30 keeps 20-day download archive"

    run_czclean "$fixture" --yes --aggressive
    assert_contains "$fixture/calls.log" "brew autoremove" "aggressive mode runs brew autoremove"
    assert_contains "$fixture/calls.log" "brew cleanup --prune=all" "aggressive mode runs brew cleanup --prune=all"
    assert_contains "$fixture/calls.log" "npm cache clean --force" "aggressive mode cleans npm cache"
    assert_contains "$fixture/calls.log" "uv cache clean" "aggressive mode cleans uv cache"

    rc=0
    run_czclean "$fixture" --cache-age-days nope || rc=$?
    [ "$rc" -eq 2 ] || fail "invalid --cache-age-days must exit 2 (got $rc)"
    pass "invalid --cache-age-days is rejected with exit code 2"
}

test_opt_in_xcode_and_app_caches() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"

    run_czclean "$fixture" --yes --xcode --app-caches
    assert_contains "$fixture/calls.log" "xcrun simctl delete unavailable" "macOS --xcode deletes unavailable simulators"
    test ! -e "$fixture/home/Library/Developer/Xcode/DerivedData"
    test ! -e "$fixture/home/Library/Developer/Xcode/iOS DeviceSupport"
    test ! -e "$fixture/home/Library/Developer/XCTestDevices"
    test ! -e "$fixture/home/Library/Caches/com.spotify.client"
    test ! -e "$fixture/home/Library/Caches/BraveSoftware"
    test ! -e "$fixture/home/Library/Caches/ms-playwright"
    test ! -e "$fixture/home/Library/Caches/ledger-live-desktop-updater"
    test -f "$fixture/home/Library/Application Support/BraveSoftware/Brave-Browser/Preferences"
    pass "--xcode and --app-caches remove allowlisted targets while keeping Brave profile data"
}

test_xcode_flag_skips_on_linux() {
    local fixture
    new_test_temp_dir fixture
    TEST_FIXTURE_ROOT="$fixture"
    create_fixture "$fixture"

    TEST_OS=Linux run_czclean "$fixture" --yes --xcode
    assert_contains "$fixture/out.log" "[skip] Xcode cleanup: macOS only" "Linux skips Xcode cleanup"
    assert_not_contains "$fixture/calls.log" "xcrun" "Linux does not invoke xcrun"
    test -d "$fixture/home/Library/Developer/Xcode/DerivedData"
    pass "Linux keeps Developer directory untouched when --xcode is passed"
}

run_test "dry-run is nonmutating" test_dry_run_is_nonmutating
run_test "conservative --yes runs safe pruning" test_conservative_yes_runs_safe_pruning
run_test "custom cache-age-days and aggressive flags" test_custom_age_and_aggressive_flags
run_test "opt-in --xcode and --app-caches" test_opt_in_xcode_and_app_caches
run_test "--xcode skips cleanly on Linux" test_xcode_flag_skips_on_linux

printf '\nTests passed: %s\nTests failed: %s\n' "$PASS_COUNT" "$FAIL_COUNT"
[ "$FAIL_COUNT" -eq 0 ]
