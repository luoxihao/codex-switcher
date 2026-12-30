#!/bin/sh
set -eu

repo_root=$(CDPATH= cd "$(dirname "$0")/../../.." && pwd)
test_root=$(mktemp -d "${TMPDIR:-/tmp}/codex-switcher-unix-test.XXXXXX")
cleanup() { rm -rf "$test_root"; }
trap cleanup EXIT HUP INT TERM

bin_dir="$test_root/bin"
codex_home="$test_root/codex-home"
test_home="$test_root/home"
mkdir -p "$test_home"

# Install via root entry point
CODEX_SWITCHER_BIN_DIR="$bin_dir" \
CODEX_SWITCHER_CODEX_HOME="$codex_home" \
HOME="$test_home" \
CODEX_SWITCHER_NO_PATH=1 \
sh "$repo_root/install.sh"

test -x "$bin_dir/codex-switcher"
test -x "$bin_dir/csw"
test -f "$test_home/.local/share/codex-switcher/lib/codex_switcher/__main__.py"
test -f "$test_home/.local/share/codex-switcher/lib/codex_switcher/skills/codex-switcher/SKILL.md"
test -x "$test_home/.local/share/codex-switcher/lib/codex_switcher/skills/codex-switcher/scripts/csw_call.py"
test -f "$codex_home/skills/codex-switcher/SKILL.md"
test -x "$codex_home/skills/codex-switcher/scripts/csw_call.py"
test -f "$codex_home/deepseek-models.json"
HOME="$test_home" "$bin_dir/codex-switcher" --help >/dev/null
HOME="$test_home" "$bin_dir/codex-switcher" --version | grep -q '5.0.2'
HOME="$test_home" "$bin_dir/csw" --version | grep -q '5.0.2'

if [ "$(uname -s)" = "Darwin" ]; then
  bash_rc="$test_home/.bash_profile"
else
  bash_rc="$test_home/.bashrc"
fi

# Verify completions installed
test -f "$test_home/.local/share/codex-switcher/completions/codex-switcher.bash"
test -f "$test_home/.local/share/codex-switcher/completions/_codex-switcher.zsh"
test -f "$test_home/.local/share/codex-switcher/completions/codex-switcher.fish"
if [ "${SHELL##*/}" = "bash" ]; then
  grep -Fq '# codex-switcher completions' "$bash_rc"
fi
! grep -Fq '# codex-switcher menu-complete' "$bash_rc" 2>/dev/null
! grep -Fq '# codex-switcher menu-complete' "$test_home/.zshrc" 2>/dev/null

# Optional menu-complete (bash)
CODEX_SWITCHER_BIN_DIR="$bin_dir" \
CODEX_SWITCHER_CODEX_HOME="$codex_home" \
HOME="$test_home" \
CODEX_SWITCHER_NO_PATH=1 \
CODEX_SWITCHER_MENU_COMPLETE=1 \
SHELL=/bin/bash \
sh "$repo_root/install.sh" >/dev/null
grep -Fq '# codex-switcher menu-complete' "$bash_rc"
grep -Fq 'bind "\t":menu-complete' "$bash_rc"

# Optional menu-complete (zsh)
CODEX_SWITCHER_BIN_DIR="$bin_dir" \
CODEX_SWITCHER_CODEX_HOME="$codex_home" \
HOME="$test_home" \
CODEX_SWITCHER_NO_PATH=1 \
CODEX_SWITCHER_MENU_COMPLETE=1 \
SHELL=/bin/zsh \
sh "$repo_root/install.sh" >/dev/null
grep -Fq '# codex-switcher menu-complete' "$test_home/.zshrc"
grep -Fq 'setopt auto_menu' "$test_home/.zshrc"

# Run shared Python unit + contract tests against the INSTALLED launcher
python3 -m unittest discover -s "$repo_root/tests/unit" -v
CODEX_SWITCHER_TEST_CMD="$bin_dir/codex-switcher" \
CODEX_SWITCHER_LIB_DIR="$test_home/.local/share/codex-switcher/lib" \
  python3 -m unittest discover -s "$repo_root/tests/contract" -v

# Verify bash completion script works against the installed launcher (codex-switcher & csw)
PATH="$bin_dir:$PATH" HOME="$test_home" bash -c '
  source "$1/.local/share/codex-switcher/completions/codex-switcher.bash"
  COMP_WORDS=(codex-switcher sess)
  COMP_CWORD=1
  _codex_switcher_complete
  printf "%s\n" "${COMPREPLY[@]}" | grep -qx sessions
  complete -p csw | grep -Fq _codex_switcher_complete
' bash "$test_home"

# Uninstall leaves user data intact, removes launcher/lib/completions
printf '%s\n' 'model = "gpt-5.5"' > "$codex_home/keepme.config.toml"
CODEX_SWITCHER_BIN_DIR="$bin_dir" \
CODEX_SWITCHER_CODEX_HOME="$codex_home" \
HOME="$test_home" \
sh "$repo_root/uninstall.sh"

test ! -e "$bin_dir/codex-switcher"
test ! -e "$bin_dir/csw" && test ! -L "$bin_dir/csw"
test ! -e "$test_home/.local/share/codex-switcher/lib/codex_switcher"
test ! -e "$codex_home/deepseek-models.json"
test ! -e "$codex_home/skills/codex-switcher/SKILL.md"
test ! -e "$codex_home/skills/codex-switcher/scripts/csw_call.py"
test ! -e "$test_home/.local/share/codex-switcher/completions/codex-switcher.bash"
test -f "$codex_home/keepme.config.toml"
if [ "${SHELL##*/}" = "bash" ]; then
  ! grep -Fq '# codex-switcher completions' "$bash_rc"
fi
! grep -Fq '# codex-switcher menu-complete' "$bash_rc" 2>/dev/null
! grep -Fq '# codex-switcher menu-complete' "$test_home/.zshrc" 2>/dev/null
printf '%s\n' 'PASS Unix install, unit/contract tests, completions and uninstall'
