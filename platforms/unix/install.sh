#!/bin/sh
set -eu

package_dir=$(CDPATH= cd "$(dirname "$0")" && pwd)
repo_root=$(CDPATH= cd "$package_dir/../.." && pwd)
bin_dir=${CODEX_SWITCHER_BIN_DIR:-$HOME/.local/bin}
codex_home_dir=${CODEX_SWITCHER_CODEX_HOME:-$HOME/.codex}
lib_dir=${CODEX_SWITCHER_LIB_DIR:-$HOME/.local/share/codex-switcher/lib}

python_bin=${CODEX_SWITCHER_PYTHON:-$(command -v python3 2>/dev/null || command -v python 2>/dev/null || true)}
if [ -z "$python_bin" ]; then
  echo "错误：未找到 Python 3（需要 3.8+）。请先安装 python3。" >&2
  exit 1
fi
if ! "$python_bin" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)'; then
  echo "错误：Python 版本过低，codex-switcher 4.0 需要 Python 3.8+。" >&2
  exit 1
fi

src_pkg="$repo_root/src/codex_switcher"
if [ ! -d "$src_pkg" ]; then
  echo "错误：找不到核心源码目录：$src_pkg" >&2
  exit 1
fi

mkdir -p "$bin_dir" "$lib_dir"
rm -rf "$lib_dir/codex_switcher"
mkdir -p "$lib_dir/codex_switcher"
for py_file in "$src_pkg"/*.py; do
  [ -f "$py_file" ] || continue
  install -m 0644 "$py_file" "$lib_dir/codex_switcher/$(basename "$py_file")"
done
skill_src="$src_pkg/skills/codex-switcher/SKILL.md"
skill_call_src="$src_pkg/skills/codex-switcher/scripts/csw_call.py"
if [ -f "$skill_src" ]; then
  mkdir -p "$lib_dir/codex_switcher/skills/codex-switcher"
  install -m 0644 "$skill_src" "$lib_dir/codex_switcher/skills/codex-switcher/SKILL.md"
  if [ -f "$skill_call_src" ]; then
    mkdir -p "$lib_dir/codex_switcher/skills/codex-switcher/scripts"
    install -m 0755 "$skill_call_src" "$lib_dir/codex_switcher/skills/codex-switcher/scripts/csw_call.py"
  fi
fi
echo "已安装核心模块：$lib_dir/codex_switcher"

install -m 0755 "$package_dir/bin/codex-switcher" "$bin_dir/codex-switcher"
ln -sf codex-switcher "$bin_dir/csw"

if [ -d "$codex_home_dir/bin" ]; then
  install -m 0700 "$package_dir/bin/codex-switcher" "$codex_home_dir/bin/codex-switcher"
  ln -sf codex-switcher "$codex_home_dir/bin/csw"
  echo "已同步 Codex 内部命令：$codex_home_dir/bin/codex-switcher"
fi

if [ -d "$codex_home_dir/codex-switcher-package/bin" ]; then
  install -m 0755 "$package_dir/bin/codex-switcher" \
    "$codex_home_dir/codex-switcher-package/bin/codex-switcher"
  ln -sf codex-switcher "$codex_home_dir/codex-switcher-package/bin/csw"
  echo "已同步 Codex package 命令：$codex_home_dir/codex-switcher-package/bin/codex-switcher"
fi

if [ -f "$repo_root/assets/deepseek-models.json" ]; then
  mkdir -p "$codex_home_dir"
  if [ -f "$codex_home_dir/deepseek-models.json" ]; then
    echo "已存在 DeepSeek 模型来源目录，保留现有内容不覆盖：$codex_home_dir/deepseek-models.json"
  else
    install -m 0600 "$repo_root/assets/deepseek-models.json" \
      "$codex_home_dir/deepseek-models.json"
    echo "已安装 DeepSeek 模型来源目录：$codex_home_dir/deepseek-models.json"
  fi
fi

if [ "${CODEX_SWITCHER_NO_SKILL:-0}" != "1" ] && [ -f "$skill_src" ]; then
  mkdir -p "$codex_home_dir/skills/codex-switcher"
  install -m 0644 "$skill_src" "$codex_home_dir/skills/codex-switcher/SKILL.md"
  if [ -f "$skill_call_src" ]; then
    mkdir -p "$codex_home_dir/skills/codex-switcher/scripts"
    install -m 0755 "$skill_call_src" "$codex_home_dir/skills/codex-switcher/scripts/csw_call.py"
  fi
  echo "已安装配套 Skill：$codex_home_dir/skills/codex-switcher/SKILL.md"
fi

add_path=1
[ "${CODEX_SWITCHER_NO_PATH:-0}" = "1" ] && add_path=0

shell_name=${SHELL##*/}
case "$shell_name" in
  zsh)
    rc_file=$HOME/.zshrc
    ;;
  bash)
    if [ "$(uname -s)" = "Darwin" ]; then
      rc_file=$HOME/.bash_profile
    else
      rc_file=$HOME/.bashrc
    fi
    ;;
  *)
    rc_file=$HOME/.profile
    ;;
esac

if [ "$add_path" -eq 1 ]; then
  marker='# codex-switcher user bin'
  if [ ! -f "$rc_file" ]; then
    : > "$rc_file"
  fi
  if ! grep -Fq "$marker" "$rc_file" 2>/dev/null; then
    {
      printf '\n%s\n' "$marker"
      printf 'export PATH="$HOME/.local/bin:$PATH"\n'
    } >> "$rc_file"
    echo "已将 ~/.local/bin 加入 $rc_file"
  fi
fi

if [ "${CODEX_SWITCHER_NO_COMPLETION:-0}" != "1" ]; then
  completions_dir="$HOME/.local/share/codex-switcher/completions"
  mkdir -p "$completions_dir"
  install -m 0644 "$package_dir/completions/codex-switcher.bash" "$completions_dir/codex-switcher.bash"
  install -m 0644 "$package_dir/completions/_codex-switcher.zsh" "$completions_dir/_codex-switcher.zsh"
  install -m 0644 "$package_dir/completions/codex-switcher.fish" "$completions_dir/codex-switcher.fish"
  echo "已安装补全文件：$completions_dir"

  case "$shell_name" in
    zsh)
      marker='# codex-switcher completions'
      if ! grep -Fq "$marker" "$rc_file" 2>/dev/null; then
        {
          printf '\n%s\n' "$marker"
          printf 'source "$HOME/.local/share/codex-switcher/completions/_codex-switcher.zsh"\n'
        } >> "$rc_file"
        echo "已在 $rc_file 启用 zsh 补全"
      fi
      ;;
    bash)
      marker='# codex-switcher completions'
      if ! grep -Fq "$marker" "$rc_file" 2>/dev/null; then
        {
          printf '\n%s\n' "$marker"
          printf 'source "$HOME/.local/share/codex-switcher/completions/codex-switcher.bash"\n'
        } >> "$rc_file"
        echo "已在 $rc_file 启用 bash 补全"
      fi
      ;;
  esac

  fish_dir="${XDG_CONFIG_HOME:-$HOME/.config}/fish/completions"
  if command -v fish >/dev/null 2>&1 || [ -d "${XDG_CONFIG_HOME:-$HOME/.config}/fish" ]; then
    mkdir -p "$fish_dir"
    install -m 0644 "$package_dir/completions/codex-switcher.fish" "$fish_dir/codex-switcher.fish"
    install -m 0644 "$package_dir/completions/codex-switcher.fish" "$fish_dir/csw.fish"
    echo "已安装 fish 补全：$fish_dir/codex-switcher.fish（含 csw）"
  fi
fi

if [ "${CODEX_SWITCHER_MENU_COMPLETE:-0}" = "1" ]; then
  marker='# codex-switcher menu-complete'
  case "$shell_name" in
    zsh)
      if ! grep -Fq "$marker" "$rc_file" 2>/dev/null; then
        {
          printf '\n%s\n' "$marker"
          printf 'setopt auto_menu\n'
          printf "zstyle ':completion:*' menu select\n"
        } >> "$rc_file"
        echo "已在 $rc_file 启用 zsh Tab 循环补全（menu select）"
      fi
      ;;
    bash)
      if ! grep -Fq "$marker" "$rc_file" 2>/dev/null; then
        {
          printf '\n%s\n' "$marker"
          printf 'bind "\\t":menu-complete\n'
          printf 'bind "\\e[Z":menu-complete-backward\n'
        } >> "$rc_file"
        echo "已在 $rc_file 启用 bash Tab 循环补全（menu-complete）"
      fi
      ;;
  esac
fi

echo "codex-switcher 安装完成：$bin_dir/codex-switcher（简写命令：$bin_dir/csw）"
echo "新开一个 bash/zsh 终端，或执行：export PATH=\"$HOME/.local/bin:\$PATH\""
echo "查看帮助：csw --help（或 codex-switcher --help）"
