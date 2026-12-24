"""Isolated per-profile CODEX_HOME setup and config synchronization."""

import os
from pathlib import Path
import re
from typing import Optional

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
) -> None:
    """Sync profile TOML into isolated CODEX_HOME while preserving [projects.*] / [tui.*]."""
    src_text = src_path.read_text(encoding="utf-8")
    if disable_openai_auth:
        src_text = re.sub(
            r"(?m)^(\s*requires_openai_auth\s*=\s*)true(\s*(?:#.*)?)$",
            r"\1false\2",
            src_text,
        )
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


def _remove_stale_auth_link(codex_home: Path, p_home: Path) -> None:
    """Unlink profiles/<name>/auth.json if it points to the primary ChatGPT auth.json.

    Never touches the primary ~/.codex/auth.json file itself.
    """
    dst_auth = p_home / "auth.json"
    src_auth = codex_home / "auth.json"
    if not dst_auth.is_symlink():
        return
    try:
        if os.path.realpath(str(dst_auth)) == os.path.realpath(str(src_auth)):
            dst_auth.unlink()
    except OSError:
        pass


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
    sync_profile_config(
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
    if has_own_key:
        _remove_stale_auth_link(codex_home, p_home)
    else:
        link_shared_asset(codex_home / "auth.json", p_home / "auth.json")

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
