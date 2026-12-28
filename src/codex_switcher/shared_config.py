"""Synchronize third-party providers and notify hook into shared primary `config.toml`."""

import os
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional

from .errors import write_text_atomic
from .paths import get_profile_config_path
from .profiles import get_catalog_name, list_profiles
from .toml_edit import (
    get_provider_headers,
    get_toml_string,
    load_toml,
    quote_toml_string,
    remove_top_level_keys,
    set_top_level_string,
)

MANAGED_START = "# >>> codex-switcher managed providers >>>"
MANAGED_END = "# <<< codex-switcher managed providers <<<"

_MANAGED_BLOCK_RE = re.compile(
    r"\n?" + re.escape(MANAGED_START) + r".*?" + re.escape(MANAGED_END) + r"\n?",
    re.DOTALL,
)
_SECTION_HEADER_RE = re.compile(r"^\s*\[")
_TOP_NOTIFY_RE = re.compile(r"^\s*notify\s*=")


def _resolve_notify_executable() -> str:
    """Resolve the command binary to invoke from Codex `notify` callbacks."""
    env_cmd = os.environ.get("CODEX_SWITCHER_NOTIFY_BIN") or os.environ.get("CODEX_SWITCHER_TEST_CMD")
    if env_cmd:
        return env_cmd
    found = shutil.which("codex-switcher")
    if found:
        return found
    local_bin = Path.home() / ".local" / "bin" / "codex-switcher"
    if local_bin.is_file():
        return str(local_bin)
    return "codex-switcher"


def _has_top_level_notify(text: str) -> bool:
    for line in text.splitlines():
        if _SECTION_HEADER_RE.match(line):
            break
        if _TOP_NOTIFY_RE.match(line):
            return True
    return False


def _ensure_notify_line(text: str, notify_bin: str) -> str:
    """Insert `notify = [...]` at top-level if user has not configured a custom `notify`."""
    notify_line = f"notify = [{quote_toml_string(notify_bin)}, {quote_toml_string('__on-turn-complete')}]\n"
    lines = text.splitlines(keepends=True)
    out: List[str] = []
    inserted = False
    in_section = False
    for line in lines:
        if not in_section and _SECTION_HEADER_RE.match(line):
            if not inserted:
                out.append(notify_line)
                inserted = True
            in_section = True
        if not in_section and _TOP_NOTIFY_RE.match(line):
            if "__on-turn-complete" in line:
                out.append(notify_line)
                inserted = True
                continue
            # Respect user's custom notify command untouched
            return text
        out.append(line)
    if not inserted:
        if out and not out[-1].endswith("\n"):
            out.append("\n")
        out.insert(0, notify_line)
    return "".join(out)


def _render_provider_table(codex_home: Path, name: str) -> Optional[str]:
    p_file = get_profile_config_path(codex_home, name)
    if not p_file.is_file():
        return None
    base_url = get_toml_string(p_file, "base_url").strip()
    if not base_url:
        return None
    wire_api = get_toml_string(p_file, "wire_api").strip() or "responses"
    token = get_toml_string(p_file, "experimental_bearer_token")
    env_key = get_toml_string(p_file, "env_key").strip()
    headers = get_provider_headers(p_file)

    section = quote_toml_string(name) if "." in name else name
    lines = [
        f"[model_providers.{section}]",
        f"name = {quote_toml_string(name)}",
        f"base_url = {quote_toml_string(base_url)}",
        f"wire_api = {quote_toml_string(wire_api)}",
        "requires_openai_auth = false",
    ]
    if token:
        lines.append(f"experimental_bearer_token = {quote_toml_string(token)}")
    if env_key:
        lines.append(f"env_key = {quote_toml_string(env_key)}")
    if headers:
        pairs = ", ".join(
            f"{quote_toml_string(k)} = {quote_toml_string(v)}" for k, v in headers.items()
        )
        lines.append(f"http_headers = {{ {pairs} }}")
    return "\n".join(lines)


def _strip_duplicate_provider_sections(text: str, managed_names: List[str]) -> str:
    """Remove any unmanaged `[model_providers.<name>]` sections that collide with managed ones."""
    if not managed_names:
        return text
    managed_set = set(managed_names)
    sec_re = re.compile(r"^\s*\[model_providers\.([^\]]+)\]\s*(?:#.*)?$")
    lines = text.splitlines(keepends=True)
    out: List[str] = []
    skip = False
    for line in lines:
        if _SECTION_HEADER_RE.match(line):
            m = sec_re.match(line)
            if m:
                raw_id = m.group(1).strip().strip('"').strip("'")
                skip = raw_id in managed_set
            else:
                skip = False
        if not skip:
            out.append(line)
    return "".join(out)


def sync_shared_config(codex_home: Path, install_notify: bool = True) -> Path:
    """Sync all configured third-party profiles into `~/.codex/config.toml` managed block."""
    cfg_path = codex_home / "config.toml"
    existing = cfg_path.read_text(encoding="utf-8", errors="replace") if cfg_path.is_file() else ""
    cleaned = _MANAGED_BLOCK_RE.sub("\n", existing)

    blocks: List[str] = []
    managed_names: List[str] = []
    for name in list_profiles(codex_home):
        rendered = _render_provider_table(codex_home, name)
        if rendered:
            blocks.append(rendered)
            managed_names.append(name)

    cleaned = _strip_duplicate_provider_sections(cleaned, managed_names)
    if install_notify and os.environ.get("CODEX_SWITCHER_NO_NOTIFY") != "1":
        cleaned = _ensure_notify_line(cleaned, _resolve_notify_executable())

    cleaned = cleaned.rstrip("\n")
    if blocks:
        managed_section = (
            f"{MANAGED_START}\n"
            + "\n\n".join(blocks)
            + f"\n{MANAGED_END}\n"
        )
        final_text = (cleaned + "\n\n" + managed_section) if cleaned else managed_section
    else:
        final_text = (cleaned + "\n") if cleaned else ""

    if final_text != existing or not cfg_path.is_file():
        write_text_atomic(cfg_path, final_text, mode=0o600)
    return cfg_path


def build_shared_cli_overrides(
    codex_home: Path,
    name: str,
    extra_args: Optional[List[str]] = None,
) -> List[str]:
    """Build per-process CLI overrides so multiple profiles run concurrently in shared CODEX_HOME."""
    p_file = get_profile_config_path(codex_home, name)
    overrides: List[str] = ["-c", f"model_provider={quote_toml_string(name)}"]
    if not p_file.is_file():
        return overrides

    user_args = extra_args or []
    user_set_model = any(
        a in ("-m", "--model") or a.startswith("--model=") for a in user_args
    )
    model = get_toml_string(p_file, "model").strip()
    if model and not user_set_model:
        overrides.extend(["--model", model])

    catalog_name = get_catalog_name(p_file, name)
    catalog_path = codex_home / catalog_name if catalog_name else None
    if catalog_path is not None and catalog_path.is_file():
        # CLI `-c model_catalog_json=...` is resolved relative to cwd by Codex, so always pass an absolute path.
        overrides.extend(["-c", f"model_catalog_json={quote_toml_string(str(catalog_path.resolve()))}"])
    return overrides


def _official_model_backup_path(codex_home: Path) -> Path:
    return codex_home / "cache" / "codex-switcher-official-model"


def set_shared_active_profile(codex_home: Path, target: str) -> Path:
    """Switch active top-level profile in shared `config.toml` (used by `csw vscode`)."""
    cfg_path = sync_shared_config(codex_home)
    data = load_toml(cfg_path)
    cur_provider = str(data.get("model_provider") or "").strip()
    cur_model = str(data.get("model") or "").strip()
    backup_path = _official_model_backup_path(codex_home)

    if target == "official":
        remove_top_level_keys(cfg_path, ("model_provider", "model_catalog_json", "review_model"))
        if backup_path.is_file():
            saved_model = backup_path.read_text(encoding="utf-8", errors="replace").strip()
            if saved_model:
                set_top_level_string(cfg_path, "model", saved_model)
        return cfg_path

    # Save official model before switching away from official
    if (not cur_provider or cur_provider.lower() == "openai") and cur_model:
        try:
            write_text_atomic(backup_path, cur_model + "\n", mode=0o600)
        except OSError:
            pass

    p_file = get_profile_config_path(codex_home, target)
    set_top_level_string(cfg_path, "model_provider", target)
    model = get_toml_string(p_file, "model").strip()
    if model:
        set_top_level_string(cfg_path, "model", model)
    catalog_name = get_catalog_name(p_file, target)
    if catalog_name and (codex_home / catalog_name).is_file():
        set_top_level_string(cfg_path, "model_catalog_json", catalog_name)
    else:
        remove_top_level_keys(cfg_path, ("model_catalog_json",))
    return cfg_path


def get_provider_to_profile_lookup(codex_home: Path) -> Dict[str, str]:
    """Map `model_provider` values (including legacy names) to canonical display profile names."""
    mapping: Dict[str, str] = {"openai": "official", "official": "official"}
    legacy_candidates: Dict[str, List[str]] = {}
    for pname in list_profiles(codex_home):
        mapping[pname] = pname
        p_file = get_profile_config_path(codex_home, pname)
        raw_prov = get_toml_string(p_file, "model_provider").strip()
        if raw_prov and raw_prov not in mapping:
            legacy_candidates.setdefault(raw_prov, []).append(pname)
    for raw_prov, owners in legacy_candidates.items():
        if len(set(owners)) == 1:
            mapping[raw_prov] = owners[0]
    return mapping
