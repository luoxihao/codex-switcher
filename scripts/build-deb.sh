#!/bin/sh
set -eu

# Build a Debian/Ubuntu .deb package for codex-switcher (including bundled Agent Skill).
# Usage: sh scripts/build-deb.sh [output_dir]

repo_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
out_dir=${1:-"$repo_root/dist"}

if ! command -v dpkg-deb >/dev/null 2>&1; then
  echo "错误：未找到 dpkg-deb，请在 Debian/Ubuntu 环境或安装 dpkg 后运行。" >&2
  exit 1
fi

version=$(python3 -c 'import pathlib, re, sys; t = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"); m = re.search(r"(?m)^version\s*=\s*\"([^\"]+)\"", t); print(m.group(1))' "$repo_root/pyproject.toml")
pkg_name="codex-switcher"
deb_file="$out_dir/${pkg_name}_${version}_all.deb"

stage=$(mktemp -d "${TMPDIR:-/tmp}/codex-switcher-deb.XXXXXX")
cleanup() { rm -rf "$stage"; }
trap cleanup EXIT HUP INT TERM

pkg_root="$stage/${pkg_name}_${version}_all"
mkdir -p \
  "$pkg_root/DEBIAN" \
  "$pkg_root/usr/bin" \
  "$pkg_root/usr/share/codex-switcher/lib/codex_switcher/skills/codex-switcher/scripts" \
  "$pkg_root/usr/share/codex-switcher/skills/codex-switcher/scripts" \
  "$pkg_root/usr/share/codex-switcher/assets" \
  "$pkg_root/usr/share/bash-completion/completions" \
  "$pkg_root/usr/share/zsh/vendor-completions" \
  "$pkg_root/usr/share/fish/vendor_completions.d" \
  "$pkg_root/usr/share/doc/codex-switcher"

# Python core package + bundled skill
for py_file in "$repo_root/src/codex_switcher"/*.py; do
  [ -f "$py_file" ] || continue
  install -m 0644 "$py_file" "$pkg_root/usr/share/codex-switcher/lib/codex_switcher/$(basename "$py_file")"
done
install -m 0644 \
  "$repo_root/src/codex_switcher/skills/codex-switcher/SKILL.md" \
  "$pkg_root/usr/share/codex-switcher/lib/codex_switcher/skills/codex-switcher/SKILL.md"
install -m 0755 \
  "$repo_root/src/codex_switcher/skills/codex-switcher/scripts/csw_call.py" \
  "$pkg_root/usr/share/codex-switcher/lib/codex_switcher/skills/codex-switcher/scripts/csw_call.py"
install -m 0644 \
  "$repo_root/src/codex_switcher/skills/codex-switcher/SKILL.md" \
  "$pkg_root/usr/share/codex-switcher/skills/codex-switcher/SKILL.md"
install -m 0755 \
  "$repo_root/src/codex_switcher/skills/codex-switcher/scripts/csw_call.py" \
  "$pkg_root/usr/share/codex-switcher/skills/codex-switcher/scripts/csw_call.py"

# Launcher + alias
install -m 0755 "$repo_root/platforms/unix/bin/codex-switcher" "$pkg_root/usr/bin/codex-switcher"
ln -sf codex-switcher "$pkg_root/usr/bin/csw"

# Assets & docs
if [ -f "$repo_root/assets/deepseek-models.json" ]; then
  install -m 0644 "$repo_root/assets/deepseek-models.json" "$pkg_root/usr/share/codex-switcher/assets/deepseek-models.json"
fi
install -m 0644 "$repo_root/README.md" "$pkg_root/usr/share/doc/codex-switcher/README.md"
install -m 0644 "$repo_root/docs/agent-workflows.md" "$pkg_root/usr/share/doc/codex-switcher/agent-workflows.md"

# Shell completions
install -m 0644 "$repo_root/platforms/unix/completions/codex-switcher.bash" "$pkg_root/usr/share/bash-completion/completions/codex-switcher"
ln -sf codex-switcher "$pkg_root/usr/share/bash-completion/completions/csw"
install -m 0644 "$repo_root/platforms/unix/completions/_codex-switcher.zsh" "$pkg_root/usr/share/zsh/vendor-completions/_codex-switcher"
install -m 0644 "$repo_root/platforms/unix/completions/codex-switcher.fish" "$pkg_root/usr/share/fish/vendor_completions.d/codex-switcher.fish"
install -m 0644 "$repo_root/platforms/unix/completions/codex-switcher.fish" "$pkg_root/usr/share/fish/vendor_completions.d/csw.fish"

installed_kb=$(du -sk "$pkg_root/usr" | awk '{print $1}')

cat > "$pkg_root/DEBIAN/control" <<EOF
Package: ${pkg_name}
Version: ${version}
Section: devel
Priority: optional
Architecture: all
Maintainer: codex-switcher maintainers <https://github.com/luoxihao/codex-switcher>
Depends: python3 (>= 3.8)
Recommends: git
Installed-Size: ${installed_kb}
Homepage: https://github.com/luoxihao/codex-switcher
Description: Multi-provider switcher and agent task runner for Codex CLI and VS Code
 Manage official OpenAI Codex and OpenAI-compatible relay profiles, shared
 sessions, model catalogs, and isolated Git agent/workflow tasks.
 Includes the bundled codex-switcher Agent Skill.
EOF

cat > "$pkg_root/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -eu

if [ "${1:-}" = "configure" ] && [ "${CODEX_SWITCHER_NO_SKILL:-0}" != "1" ]; then
  skill_src="/usr/share/codex-switcher/skills/codex-switcher/SKILL.md"
  skill_call_src="/usr/share/codex-switcher/skills/codex-switcher/scripts/csw_call.py"
  if [ -f "$skill_src" ] && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
    user_home=$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6 || true)
    user_group=$(id -gn "$SUDO_USER" 2>/dev/null || true)
    if [ -n "$user_home" ] && [ -d "$user_home" ]; then
      skill_dir="$user_home/.codex/skills/codex-switcher"
      for d in "$user_home/.codex" "$user_home/.codex/skills" "$skill_dir" "$skill_dir/scripts"; do
        if [ ! -d "$d" ]; then
          mkdir -p "$d"
          if [ -n "$user_group" ]; then
            chown "$SUDO_USER:$user_group" "$d" 2>/dev/null || true
          fi
        fi
      done
      install -m 0644 "$skill_src" "$skill_dir/SKILL.md"
      if [ -f "$skill_call_src" ]; then
        install -m 0755 "$skill_call_src" "$skill_dir/scripts/csw_call.py"
      fi
      if [ -n "$user_group" ]; then
        chown "$SUDO_USER:$user_group" "$skill_dir/SKILL.md" 2>/dev/null || true
        [ -f "$skill_dir/scripts/csw_call.py" ] && chown "$SUDO_USER:$user_group" "$skill_dir/scripts/csw_call.py" 2>/dev/null || true
      fi
      echo "已为 $SUDO_USER 安装 codex-switcher Skill：$skill_dir/SKILL.md"
    fi
  fi
  echo "提示：其他用户或 Claude/Agents 环境可执行 csw skill install [--target all] 安装配套 Skill。"
fi
EOF
chmod 0755 "$pkg_root/DEBIAN/postinst"

mkdir -p "$out_dir"
dpkg-deb --build --root-owner-group "$pkg_root" "$deb_file"
echo "已生成 deb 安装包：$deb_file"
