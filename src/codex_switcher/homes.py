"""Isolated per-profile CODEX_HOME setup and config synchronization."""

import json
import os
from pathlib import Path
import re
import sys
from typing import List, Optional

from .errors import SwitcherError, write_text_atomic
from .paths import get_profile_config_path, get_profile_home, is_windows, link_shared_asset
from .profiles import get_catalog_name, is_placeholder_key, resolve_profile_key
from .toml_edit import split_sections

SHARED_ASSETS = (
    "AGENTS.md",
    "models_cache.json",
    "skills",
    "rules",
    "plugins",
    "vendor_imports",
)

_REQ_OPENAI_AUTH_RE = re.compile(r"(?m)^(\s*requires_openai_auth\s*=\s*)true(\s*(?:#.*)?)$")


def _is_preservable(sec_name: str) -> bool:
    return (
        sec_name == "projects"
        or sec_name.startswith("projects.")
        or sec_name == "tui"
        or sec_name.startswith("tui.")
    )


def sync_profile_config(
    src_path: Path,
    dst_path: Path,
    base_path: Optional[Path] = None,
    disable_openai_auth: bool = False,
) -> bool:
    """Sync profile TOML into isolated CODEX_HOME while preserving [projects.*] / [tui.*].

    Returns True if `requires_openai_auth` was rewritten from `true` to `false`.
    """
    src_text = src_path.read_text(encoding="utf-8")
    rewrote_auth = False
    if disable_openai_auth:
        new_text, count = _REQ_OPENAI_AUTH_RE.subn(r"\1false\2", src_text)
        if count > 0:
            src_text = new_text
            rewrote_auth = True

    src_header, src_sections = split_sections(src_text)
    seen = {name for name, _ in src_sections}
    preserved = []

    for candidate in (dst_path, base_path):
        if not candidate or not candidate.is_file():
            continue
        try:
            _, secs = split_sections(candidate.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        for sec_name, sec_lines in secs:
            if _is_preservable(sec_name) and sec_name not in seen:
                seen.add(sec_name)
                preserved.append((sec_name, sec_lines))

    out = list(src_header)
    for _, lines in src_sections:
        if out and not out[-1].endswith("\n"):
            out.append("\n")
        out.extend(lines)
    for _, lines in preserved:
        if out and not out[-1].endswith("\n"):
            out.append("\n")
        if out and out[-1].strip():
            out.append("\n")
        out.extend(lines)

    write_text_atomic(dst_path, "".join(out), mode=0o600)
    return rewrote_auth


def _remove_stale_auth_link(codex_home: Path, p_home: Path) -> bool:
    """Unlink profiles/<name>/auth.json if it points to the primary ChatGPT auth.json.

    Never touches the primary ~/.codex/auth.json file itself. Returns True if removed.
    """
    dst_auth = p_home / "auth.json"
    src_auth = codex_home / "auth.json"
    if not dst_auth.is_symlink():
        return False
    try:
        if os.path.realpath(str(dst_auth)) == os.path.realpath(str(src_auth)):
            dst_auth.unlink()
            return True
    except OSError:
        pass
    return False


def find_running_daemon_pids(p_home: Path) -> List[int]:
    """Return live PIDs from `<profile_home>/app-server-daemon/*.pid` (if any)."""
    daemon_dir = p_home / "app-server-daemon"
    if not daemon_dir.is_dir():
        return []
    pids: List[int] = []
    for fname in ("daemon.pid", "daemon-updater.pid"):
        pf = daemon_dir / fname
        if not pf.is_file():
            continue
        try:
            pid = int(json.loads(pf.read_text(encoding="utf-8")).get("pid", 0))
        except Exception:
            continue
        if pid <= 0:
            continue
        if is_windows():
            pids.append(pid)
            continue
        try:
            os.kill(pid, 0)
            pids.append(pid)
        except ProcessLookupError:
            continue
        except PermissionError:
            pids.append(pid)
    return pids


def prepare_profile_home(codex_home: Path, name: str) -> Path:
    """Create or refresh ~/.codex/profiles/<name> with shared asset links."""
    profile_file = get_profile_config_path(codex_home, name)
    if not profile_file.is_file():
        raise SwitcherError(f"不存在 profile：{name}")

    p_home = get_profile_home(codex_home, name)
    p_home.mkdir(parents=True, exist_ok=True)
    if not is_windows():
        try:
            os.chmod(p_home, 0o700)
        except OSError:
            pass

    has_own_key = not is_placeholder_key(resolve_profile_key(profile_file))
    rewrote_auth = sync_profile_config(
        profile_file,
        p_home / "config.toml",
        codex_home / "config.toml",
        disable_openai_auth=has_own_key,
    )
    link_shared_asset(profile_file, p_home / f"{name}.config.toml")

    catalog = get_catalog_name(profile_file, name)
    catalog_src = codex_home / catalog
    if catalog_src.is_file():
        link_shared_asset(catalog_src, p_home / catalog)

    for asset in SHARED_ASSETS:
        link_shared_asset(codex_home / asset, p_home / asset)

    # Do NOT link official ChatGPT auth.json into profiles that carry their own API key;
    # otherwise Codex can hijack requests (especially when model_provider="OpenAI" and
    # requires_openai_auth=true) onto chatgpt.com instead of the configured relay.
    removed_auth_link = False
    if has_own_key:
        removed_auth_link = _remove_stale_auth_link(codex_home, p_home)
    else:
        link_shared_asset(codex_home / "auth.json", p_home / "auth.json")

    if removed_auth_link or rewrote_auth:
        live_pids = find_running_daemon_pids(p_home)
        if live_pids:
            pid_str = " ".join(str(p) for p in live_pids)
            print(
                f"警告：已更新 {name} 的认证配置（防止误走官方 OpenAI），"
                f"但检测到后台 app-server 守护进程仍在运行（PID: {pid_str}）。\n"
                f"  旧进程可能仍缓存旧认证态；如仍异常请先执行：kill {pid_str}",
                file=sys.stderr,
            )

    return p_home


def refresh_profile_catalog_link(codex_home: Path, name: str) -> None:
    p_home = get_profile_home(codex_home, name)
    if not p_home.is_dir():
        return
    profile_file = get_profile_config_path(codex_home, name)
    catalog = get_catalog_name(profile_file, name)
    catalog_src = codex_home / catalog
    if catalog_src.is_file():
        link_shared_asset(catalog_src, p_home / catalog)
