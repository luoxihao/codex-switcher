"""Read-only importer for non-official Codex providers from CC Switch (`cc-switch.db`)."""

import json
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

from .errors import SwitcherError, write_text_atomic
from .paths import get_codex_home, get_profile_config_path
from .probe import _probe_model_dual
from .profiles import is_placeholder_key, list_profiles, reject_reserved_name, resolve_profile_key
from .toml_edit import get_toml_string, parse_toml, quote_toml_string


def default_cc_switch_db() -> Path:
    return Path.home() / ".cc-switch" / "cc-switch.db"


def sanitize_profile_name(raw_name: str, base_url: str = "") -> str:
    """Turn an arbitrary CC Switch provider display name into a valid profile slug."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (raw_name or "").strip()).strip("-._").lower()
    if not cleaned:
        host = re.sub(r"^https?://", "", base_url).split("/", 1)[0].split(".", 1)[0]
        cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", host).strip("-._").lower()
    if not cleaned:
        cleaned = "imported-relay"
    return cleaned


def _existing_fingerprints(codex_home: Path) -> Tuple[set, set]:
    names = set(list_profiles(codex_home))
    endpoints = set()
    for pname in names:
        pf = get_profile_config_path(codex_home, pname)
        bu = get_toml_string(pf, "base_url").rstrip("/").lower()
        key = resolve_profile_key(pf)
        if bu and not is_placeholder_key(key):
            endpoints.add((bu, key))
    return names, endpoints


def read_cc_switch_candidates(db_path: Path, codex_home: Path) -> List[Dict[str, object]]:
    """Read non-official Codex providers from CC Switch DB (strictly read-only)."""
    if not db_path.is_file():
        raise SwitcherError(f"找不到 CC Switch 数据库：{db_path}")

    uri = f"file:{quote(str(db_path.resolve()))}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        rows = conn.execute(
            """
            SELECT id, name, category, settings_config
            FROM providers
            WHERE lower(app_type) LIKE '%codex%'
            ORDER BY sort_index, created_at
            """
        ).fetchall()
        conn.close()
    except sqlite3.Error as exc:
        raise SwitcherError(f"读取 CC Switch 数据库失败：{exc}") from exc

    existing_names, existing_endpoints = _existing_fingerprints(codex_home)
    batch_allocated: set = set()
    candidates: List[Dict[str, object]] = []

    for pid, raw_name, category, scfg_str in rows:
        cat_l = (category or "").lower()
        name_l = (raw_name or "").lower()
        if cat_l == "official" or "official" in name_l or pid == "default":
            continue
        try:
            scfg = json.loads(scfg_str) if scfg_str else {}
        except Exception:
            continue
        if not isinstance(scfg, dict):
            continue
        auth = scfg.get("auth") or {}
        api_key = str(auth.get("OPENAI_API_KEY") or "").strip() if isinstance(auth, dict) else ""
        cfg_text = str(scfg.get("config") or "")
        parsed = parse_toml(cfg_text)

        base_url = ""
        http_headers: Dict[str, str] = {}
        providers = parsed.get("model_providers")
        if isinstance(providers, dict):
            active_prov = parsed.get("model_provider")
            selected_table = providers.get(active_prov) if isinstance(active_prov, str) else None
            tables = [selected_table] if isinstance(selected_table, dict) else []
            tables.extend(t for t in providers.values() if isinstance(t, dict) and t is not selected_table)
            for table in tables:
                if table.get("base_url"):
                    base_url = str(table["base_url"]).rstrip("/")
                    raw_hdrs = table.get("http_headers")
                    if isinstance(raw_hdrs, dict):
                        http_headers = {
                            str(k): str(v)
                            for k, v in raw_hdrs.items()
                            if isinstance(k, str) and isinstance(v, (str, int, float, bool)) and str(v)
                        }
                    break
        default_model = str(parsed.get("model") or "").strip()
        catalog_models: List[str] = []
        if default_model:
            catalog_models.append(default_model)
        cat_obj = scfg.get("modelCatalog")
        if isinstance(cat_obj, dict):
            for item in cat_obj.get("models") or []:
                if isinstance(item, dict) and item.get("model"):
                    m = str(item["model"])
                    if m not in catalog_models:
                        catalog_models.append(m)

        profile_name = sanitize_profile_name(raw_name, base_url)
        try:
            reject_reserved_name(profile_name)
        except SwitcherError:
            profile_name = f"cc-{profile_name}"

        skip_reason = ""
        if not base_url or is_placeholder_key(api_key):
            skip_reason = "missing_base_url_or_key"
        elif (base_url.lower(), api_key) in existing_endpoints:
            skip_reason = "already_exists_same_endpoint"
        elif profile_name in existing_names:
            skip_reason = "name_conflict"
        else:
            # Disambiguate collisions between multiple entries within the same import batch
            if profile_name in batch_allocated:
                base_slug = profile_name
                suffix = 2
                while f"{base_slug}-{suffix}" in existing_names or f"{base_slug}-{suffix}" in batch_allocated:
                    suffix += 1
                profile_name = f"{base_slug}-{suffix}"
            batch_allocated.add(profile_name)
            existing_endpoints.add((base_url.lower(), api_key))

        candidates.append(
            {
                "source_name": raw_name or pid,
                "profile_name": profile_name,
                "base_url": base_url,
                "model": default_model,
                "catalog_models": catalog_models,
                "api_key": api_key,
                "http_headers": http_headers,
                "skip_reason": skip_reason,
                "probe_ok": None,
                "selected_model": default_model,
            }
        )
    return candidates


def _write_imported_profile(codex_home: Path, item: Dict[str, object]) -> Path:
    pname = str(item["profile_name"])
    target = get_profile_config_path(codex_home, pname)
    model = str(item["selected_model"] or item["model"] or "gpt-5.5")
    base_url = str(item["base_url"])
    api_key = str(item["api_key"])
    http_headers = item.get("http_headers") if isinstance(item.get("http_headers"), dict) else {}
    section = f'"{pname}"' if "." in pname else pname
    headers_line = ""
    if http_headers:
        pairs = ", ".join(
            f"{quote_toml_string(str(k))} = {quote_toml_string(str(v))}"
            for k, v in http_headers.items()
        )
        headers_line = f"http_headers = {{ {pairs} }}\n"
    content = (
        f"model_provider = {quote_toml_string(pname)}\n"
        f"model = {quote_toml_string(model)}\n"
        f"review_model = {quote_toml_string(model)}\n"
        'model_reasoning_effort = "high"\n'
        f"model_catalog_json = {quote_toml_string(pname + '-models.json')}\n"
        "\n"
        f"[model_providers.{section}]\n"
        f"name = {quote_toml_string(str(item['source_name']))}\n"
        f"base_url = {quote_toml_string(base_url)}\n"
        'wire_api = "responses"\n'
        "requires_openai_auth = false\n"
        f"experimental_bearer_token = {quote_toml_string(api_key)}\n"
        f"{headers_line}"
    )
    write_text_atomic(target, content, mode=0o600)
    return target


def run_import_cc_switch(args: List[str], codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    db_path = default_cc_switch_db()
    apply = False
    probe = False
    as_json = False

    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg == "--apply":
            apply = True
        elif arg == "--probe":
            probe = True
        elif arg == "--json":
            as_json = True
        elif arg == "--db":
            if idx + 1 >= len(args) or not args[idx + 1]:
                raise SwitcherError("请为 --db 指定 cc-switch.db 路径。")
            db_path = Path(args[idx + 1])
            idx += 1
        else:
            raise SwitcherError(
                f"import cc-switch 不支持参数：{arg}"
                "（用法：codex-switcher import cc-switch [--db <路径>] [--probe] [--apply] [--json]）"
            )
        idx += 1

    candidates = read_cc_switch_candidates(db_path, home)
    imported: List[str] = []

    for item in candidates:
        if item["skip_reason"]:
            continue
        if probe:
            models_to_try = list(item["catalog_models"]) or ([str(item["model"])] if item["model"] else [])
            working = None
            extra_hdrs = item.get("http_headers") if isinstance(item.get("http_headers"), dict) else None
            for m in models_to_try:
                res = _probe_model_dual(str(item["base_url"]), str(item["api_key"]), m, extra_headers=extra_hdrs or None)
                if res["responses_ok"]:
                    working = m
                    break
            item["probe_ok"] = working is not None
            if working:
                item["selected_model"] = working
            else:
                item["skip_reason"] = "probe_failed"
                continue
        if apply:
            _write_imported_profile(home, item)
            imported.append(str(item["profile_name"]))

    # Never emit raw API keys in JSON output
    safe_items = []
    for item in candidates:
        safe_items.append(
            {
                "source_name": item["source_name"],
                "profile_name": item["profile_name"],
                "base_url": item["base_url"],
                "model": item["selected_model"],
                "skip_reason": item["skip_reason"],
                "probe_ok": item["probe_ok"],
            }
        )

    if as_json:
        print(
            json.dumps(
                {
                    "applied": apply,
                    "db_path": str(db_path),
                    "imported": imported,
                    "candidates": safe_items,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not safe_items:
        print("在 CC Switch 数据库中没有找到可导入的非官方 Codex 配置。")
        return 0

    mode_label = "已执行导入" if apply else "预览模式：不修改文件，加 --apply 才会写入"
    print(f"== CC Switch 导入（{mode_label}）==")
    reason_map = {
        "already_exists_same_endpoint": "已存在相同地址与 Key",
        "name_conflict": "同名 profile 已存在",
        "missing_base_url_or_key": "缺少 base_url 或 API Key",
        "probe_failed": "测活未通过 /responses",
    }
    for item in safe_items:
        if item["skip_reason"]:
            r_text = reason_map.get(str(item["skip_reason"]), str(item["skip_reason"]))
            print(f"  [跳过] {item['source_name']} -> {item['profile_name']}（{r_text}）")
        elif apply:
            print(f"  [导入] {item['source_name']} -> {item['profile_name']}  model={item['model']}")
        else:
            print(f"  [待导入] {item['source_name']} -> {item['profile_name']}  model={item['model']}")

    if not apply and any(not i["skip_reason"] for i in safe_items):
        print("\n确认无误后执行：codex-switcher import cc-switch --apply")
    elif apply:
        print(f"\n导入完成：共新增 {len(imported)} 个 profile。建议运行 codex-switcher sync-models --all 同步模型目录。")
    return 0
