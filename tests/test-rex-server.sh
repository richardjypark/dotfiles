#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
. "$REPO_ROOT/tests/lib/temp.sh"
new_test_temp_dir fixture
trap 'remove_test_temp_dir "$fixture"' EXIT
mkdir -p "$fixture/bin" "$fixture/home/.local/lib"

cat > "$fixture/home/.local/lib/chezmoi-helpers.sh" <<'STUB'
eecho() { printf '%s\n' "$*"; }
vecho() { :; }
STUB
cat > "$fixture/bin/uname" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "${TEST_OS:-Linux}"
STUB
cat > "$fixture/bin/systemctl" <<'STUB'
#!/usr/bin/env bash
printf 'systemctl %s\n' "$*" >> "${TEST_CALLS:?}"
[ "$*" != '--user show-environment' ] || exit "${TEST_MANAGER_STATUS:-0}"
STUB
cat > "$fixture/bin/loginctl" <<'STUB'
#!/usr/bin/env bash
printf 'loginctl %s\n' "$*" >> "${TEST_CALLS:?}"
case "$1" in
    show-user) printf '%s\n' "${TEST_LINGER:-no}" ;;
    enable-linger) exit "${TEST_LINGER_STATUS:-0}" ;;
esac
STUB
printf '#!/usr/bin/env bash\n' > "$fixture/bin/rex"
chmod +x "$fixture/bin/"*

run_setup() {
    : > "$fixture/calls"
    CHEZMOI_ROLE="$1" CHEZMOI_PROFILE="$2" chezmoi --source "$REPO_ROOT" execute-template \
        < "$REPO_ROOT/.chezmoiscripts/run_onchange_after_93-setup-rex-server.sh.tmpl" > "$fixture/setup.sh"
    HOME="$fixture/home" PATH="$fixture/bin:$PATH" TEST_CALLS="$fixture/calls" \
        bash "$fixture/setup.sh" > "$fixture/output"
}

run_setup workstation omarchy
grep -Fxq 'systemctl --user enable rex.socket rex.service' "$fixture/calls"
grep -Fq 'loginctl enable-linger' "$fixture/calls"
if grep -Eq -- '--now|restart|stop' "$fixture/calls"; then exit 1; fi
printf '[PASS] Omarchy workstation setup enables Rex at boot and keeps open sessions\n'

TEST_LINGER=yes run_setup workstation omarchy
if grep -Fq 'enable-linger' "$fixture/calls"; then exit 1; fi
printf '[PASS] existing lingering is not changed\n'

TEST_LINGER_STATUS=1 run_setup workstation omarchy
grep -Fq 'sudo loginctl enable-linger' "$fixture/output"
printf '[PASS] a refused lingering request does not stop the apply\n'

for settings in 'server omarchy' 'workstation standard'; do
    read -r role profile <<< "$settings"
    run_setup "$role" "$profile"
    test ! -s "$fixture/calls"
done
TEST_OS=Darwin run_setup workstation omarchy
test ! -s "$fixture/calls"
printf '[PASS] other roles, profiles and systems are not changed\n'

TEST_MANAGER_STATUS=1 run_setup workstation omarchy
if grep -Fq 'user enable' "$fixture/calls"; then exit 1; fi
printf '[PASS] an unavailable user manager does not enable Rex\n'

for settings in 'workstation omarchy' 'server omarchy' 'workstation standard'; do
    read -r role profile <<< "$settings"
    CHEZMOI_ROLE="$role" CHEZMOI_PROFILE="$profile" chezmoi --source "$REPO_ROOT" execute-template \
        < "$REPO_ROOT/.chezmoiignore" > "$fixture/ignore"
    for target in .config/systemd/user/rex.service.d/ .config/systemd/user/rex.socket.d/; do
        if [ "$role/$profile/$(uname -s)" = workstation/omarchy/Linux ]; then
            if grep -Fxq "$target" "$fixture/ignore"; then exit 1; fi
        else
            grep -Fxq "$target" "$fixture/ignore"
        fi
    done
done
printf '[PASS] Rex unit settings use the Linux Omarchy workstation path gate\n'
