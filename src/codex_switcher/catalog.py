"""Relay /models synchronization and model catalog merging."""

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.request

from .errors import SwitcherError, write_text_atomic
from .homes import refresh_profile_catalog_link
from .paths import bundled_deepseek_catalog, find_codex, get_codex_home, get_profile_config_path
from .profiles import (
    is_official_alias,
    is_placeholder_key,
    list_profiles,
    resolve_profile_key,
)
from .toml_edit import get_toml_string, set_top_level_string

EXCLUDE_MODELS = frozenset({"codex-auto-review"})
GENERATED_DESCRIPTION_PREFIX = "Auto-discovered provider model; metadata template: "


def _is_hidden(model: Dict[str, Any]) -> bool:
    return str(model.get("visibility", "")).lower() == "hide"


def _is_generated(model: Dict[str, Any]) -> bool:
    return str(model.get("description", "")).startswith(GENERATED_DESCRIPTION_PREFIX)


def _common_prefix_length(left: str, right: str) -> int:
    count = 0
    for a, b in zip(left.lower(), right.lower()):
        if a != b:
            break
        count += 1
    return count


def _display_name(slug: str) -> str:
    acronyms = {"api", "gpt", "oss"}
    return "-".join(
        part.upper() if part.lower() in acronyms else part[:1].upper() + part[1:]
        for part in slug.split("-")
    )


def _generated_entry(slug: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    visible = [m for m in candidates if not _is_hidden(m) and not _is_generated(m)]
    if not visible:
        raise SwitcherError("没有可用于生成模型元数据的 Codex 模板条目。")
    template = max(
        visible,
        key=lambda m: (
            _common_prefix_length(slug, str(m.get("slug", ""))),
            int(m.get("priority", 0) or 0),
        ),
    )
    entry = copy.deepcopy(template)
    entry["slug"] = slug
    entry["display_name"] = _display_name(slug)
    entry["description"] = GENERATED_DESCRIPTION_PREFIX + str(template.get("slug", "unknown"))
    entry["visibility"] = "list"
    entry["supported_in_api"] = True
    entry["priority"] = 0
    if "upgrade" in entry:
        entry["upgrade"] = None
    return entry


def fetch_remote_models(base_url: str, api_key: str, timeout: int = 20) -> List[str]:
    models_url = base_url.rstrip("/") + "/models"
    print(f"正在查询模型列表：{models_url}")
    req = urllib.request.Request(
        models_url,
        method="GET",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "codex-switcher/4.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        msg = f"查询 {models_url} 失败（HTTP {status}）。"
        if status == 404:
            msg += "\n  该中转站未实现 GET /models；本工具要求中转站支持 OpenAI 兼容的 /models 接口。"
        elif status in (401, 403):
            msg += "\n  中转站拒绝访问：Key 无效或没有权限，请检查 experimental_bearer_token。"
        msg += "\n  可向中转站确认支持的模型列表后手工配置模型目录。"
        raise SwitcherError(msg) from exc
    except Exception as exc:
        raise SwitcherError(f"无法连接 {models_url}（{type(exc).__name__}: {exc}）。") from exc

    if status != 200:
        raise SwitcherError(f"查询 {models_url} 失败（HTTP {status}）。")
    if not raw.strip():
        raise SwitcherError(f"{models_url} 返回空响应。")

    try:
        data = json.loads(raw)
        entries = data.get("data", []) if isinstance(data, dict) else []
        ids = [str(item.get("id", "")) for item in entries if isinstance(item, dict) and item.get("id")]
    except Exception as exc:
        raise SwitcherError(f"无法解析 {models_url} 的响应（不是标准 OpenAI /models JSON）。") from exc

    if not ids:
        raise SwitcherError(f"{models_url} 返回的模型列表为空（data 为空）。")
    return ids


def _load_bundled_models(codex_home: Path) -> List[Dict[str, Any]]:
    try:
        codex_bin = find_codex()
    except SwitcherError:
        return []
    env = os.environ.copy()
    env["CODEX_HOME"] = str(codex_home)
    try:
        res = subprocess.run(
            [codex_bin, "debug", "models", "--bundled"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
    except Exception:
        return []
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        parsed = json.loads(res.stdout)
        models = parsed.get("models", []) if isinstance(parsed, dict) else []
        return [m for m in models if isinstance(m, dict)]
    except Exception:
        return []


def merge_model_catalog(
    ids: List[str],
    catalog_path: Path,
    source_models_lists: List[List[Dict[str, Any]]],
) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
    """Pure merge function: combines remote model IDs with metadata sources."""
    by_slug: Dict[str, Dict[str, Any]] = {}
    templates: List[Dict[str, Any]] = []
    for models in source_models_lists:
        for m in models:
            if not isinstance(m, dict):
                continue
            templates.append(m)
            slug = m.get("slug")
            if slug:
                by_slug.setdefault(str(slug), m)

    existing: Dict[str, Dict[str, Any]] = {}
    if catalog_path.is_file():
        try:
            raw = json.loads(catalog_path.read_text(encoding="utf-8"))
            for m in raw.get("models", []) if isinstance(raw, dict) else []:
                if isinstance(m, dict) and m.get("slug"):
                    existing[str(m["slug"])] = m
        except Exception:
            pass

    desired: Dict[str, Dict[str, Any]] = {}
    added: List[str] = []
    generated: List[str] = []
    refreshed: List[str] = []
    ignored: List[str] = []

    for mid in ids:
        source_entry = by_slug.get(mid)
        if mid in EXCLUDE_MODELS or (source_entry is not None and _is_hidden(source_entry)):
            ignored.append(mid)
            continue
        if mid in existing:
            current = existing[mid]
            if _is_generated(current) and source_entry is not None and not _is_generated(source_entry):
                desired[mid] = source_entry
                refreshed.append(mid)
            else:
                desired[mid] = current
            continue
        entry = source_entry
        if entry is None:
            entry = _generated_entry(mid, templates)
            generated.append(mid)
        desired[mid] = entry
        added.append(mid)

    removed = sorted(set(existing) - set(desired))
    models = sorted(desired.values(), key=lambda m: int(m.get("priority", 0) or 0), reverse=True)
    report = {
        "added": added,
        "generated": generated,
        "refreshed": refreshed,
        "removed": removed,
        "ignored": ignored,
    }
    return models, report


def _load_models_from_file(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        models = raw.get("models", []) if isinstance(raw, dict) else []
        return [m for m in models if isinstance(m, dict)]
    except Exception:
        return []


def sync_models(name: str, codex_home: Optional[Path] = None) -> None:
    if is_official_alias(name):
        raise SwitcherError("内置 Profile 不需要同步模型。")

    home = codex_home or get_codex_home()
    profile_file = get_profile_config_path(home, name)
    if not profile_file.is_file():
        raise SwitcherError(f"不存在 profile：{name}")

    deepseek_catalog = home / "deepseek-models.json"
    if not deepseek_catalog.is_file():
        bundled = bundled_deepseek_catalog()
        if bundled:
            home.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(bundled), str(deepseek_catalog))
            if os.name != "nt":
                os.chmod(deepseek_catalog, 0o600)
            print(f"已从 {bundled} 初始化 deepseek-models.json")

    base_url = get_toml_string(profile_file, "base_url")
    if not base_url:
        raise SwitcherError(f"Profile {name} 未配置 base_url，请先 codex-switcher edit {name} 填写中转站地址。")

    api_key = resolve_profile_key(profile_file)
    if is_placeholder_key(api_key):
        raise SwitcherError(f"Profile {name} 未配置有效 Key（experimental_bearer_token 或 env_key）。")

    ids = fetch_remote_models(base_url, api_key)
    catalog_path = home / f"{name}-models.json"

    source_files = [
        home / "models_cache.json",
        deepseek_catalog,
        catalog_path,
    ]
    sources: List[List[Dict[str, Any]]] = []
    bundled_models = _load_bundled_models(home)
    if bundled_models:
        sources.append(bundled_models)
    seen_real = set()
    for path in source_files:
        if not path.is_file():
            continue
        real = os.path.realpath(str(path))
        if real in seen_real:
            continue
        seen_real.add(real)
        loaded = _load_models_from_file(path)
        if loaded:
            sources.append(loaded)

    models, report = merge_model_catalog(ids, catalog_path, sources)

    if report["added"] or report["refreshed"] or report["removed"] or not catalog_path.is_file():
        if catalog_path.is_file():
            shutil.copy2(str(catalog_path), str(catalog_path) + ".bak")
        write_text_atomic(catalog_path, json.dumps({"models": models}, ensure_ascii=False, indent=1), mode=0o600)

    if report["added"]:
        print(f"新增 {len(report['added'])} 个模型：{'、'.join(report['added'])}")
    else:
        print("没有需要新增的模型。")
    if report["generated"]:
        print(f"自动生成 {len(report['generated'])} 个模型条目：{'、'.join(report['generated'])}")
    if report["refreshed"]:
        print(f"更新 {len(report['refreshed'])} 个自动生成条目：{'、'.join(report['refreshed'])}")
    if report["removed"]:
        print(f"删除 {len(report['removed'])} 个远端已下架模型：{'、'.join(report['removed'])}")
    else:
        print("没有需要删除的模型。")
    if report["ignored"]:
        print(f"忽略 {len(report['ignored'])} 个非用户可选模型：{'、'.join(report['ignored'])}")
    print(f"模型目录：{catalog_path}（共 {len(models)} 个）")
    print("/model 可用模型：" + "、".join(str(m.get("slug", "?")) for m in models))

    if not get_toml_string(profile_file, "model_catalog_json"):
        shutil.copy2(str(profile_file), str(profile_file) + ".bak")
        set_top_level_string(profile_file, "model_catalog_json", f"{name}-models.json")
        print(f"已为 {profile_file} 补上 model_catalog_json 配置。")

    refresh_profile_catalog_link(home, name)


def sync_all_models(codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    profiles = list_profiles(home)
    if not profiles:
        raise SwitcherError("没有任何 profile；先运行：codex-switcher create <名称>")
    ok = 0
    fail = 0
    for p in profiles:
        print(f"==== 同步 profile：{p} ====")
        try:
            sync_models(p, home)
            ok += 1
        except SwitcherError as exc:
            print(f"错误：{exc}")
            fail += 1
    print(f"批量同步完成：成功 {ok} 个，失败 {fail} 个。")
    return 0 if fail == 0 else 1
