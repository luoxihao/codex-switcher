"""Profile validation, template creation, listing, model switching, and doctor."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Dict, List, Optional

from .errors import SwitcherError, write_text_atomic
from .paths import find_codex, get_codex_home, get_profile_config_path, get_profile_home, is_windows
from .toml_edit import get_toml_string, load_toml, set_top_level_string

OFFICIAL_ALIASES = frozenset({"official", "default", "reset", "restore"})

RESERVED_NAMES = frozenset(
    {
        "list",
        "create",
        "edit",
        "delete",
        "remove",
        "rm",
        "sync-models",
        "sessions",
        "model",
        "doctor",
        "stats",
        "test",
        "show",
        "vscode",
        "official",
        "default",
        "reset",
        "restore",
        "help",
        "version",
        "completion",
        "__complete",
    }
)

_VALID_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def is_official_alias(name: str) -> bool:
    return name in OFFICIAL_ALIASES


def validate_name(name: str, label: str = "profile 名称") -> None:
    if not name or not _VALID_NAME_RE.match(name):
        raise SwitcherError(f"无效{label}：名称只能包含字母、数字、点、下划线和短横线。")


def reject_reserved_name(name: str) -> None:
    if name in RESERVED_NAMES:
        raise SwitcherError(f"'{name}' 是保留命令名，请换一个 profile 名称。")


def is_placeholder_key(key: str) -> bool:
    if not key:
        return True
    if key.startswith(("PASTE_", "REPLACE_", "YOUR_", "<")):
        return True
    return len(key) < 10


def mask_secret(value: str) -> str:
    """Mask an API key for safe terminal display."""
    if not value:
        return "（未设置）"
    if is_placeholder_key(value):
        return f"（占位符：{value}）"
    if len(value) <= 10:
        return "***"
    return f"{value[:6]}***{value[-4:]}"


def get_profile_details(name: str, codex_home: Optional[Path] = None) -> Dict[str, object]:
    """Build a secret-safe structured summary of a single profile."""
    validate_name(name)
    reject_reserved_name(name)
    home = codex_home or get_codex_home()
    target = get_profile_config_path(home, name)
    if not target.is_file():
        raise SwitcherError(f"不存在 profile：{name}")

    raw_key = get_toml_string(target, "experimental_bearer_token")
    env_key_name = get_toml_string(target, "env_key")
    if is_placeholder_key(raw_key) and env_key_name:
        env_val = os.environ.get(env_key_name, "")
        key_display = f"{mask_secret(env_val)} (env:{env_key_name})" if env_val else f"（未设置 env:{env_key_name}）"
        key_ok = not is_placeholder_key(env_val)
    else:
        key_display = mask_secret(raw_key)
        key_ok = not is_placeholder_key(raw_key)

    catalog = get_catalog_name(target, name)
    catalog_file = home / catalog
    models: List[str] = []
    if catalog_file.is_file():
        try:
            models = list_profile_models(name, home)
        except SwitcherError:
            models = []

    model = get_toml_string(target, "model")
    p_home = get_profile_home(home, name)
    return {
        "name": name,
        "config_path": str(target),
        "model_provider": get_toml_string(target, "model_provider") or name,
        "model": model,
        "model_in_catalog": (not model) or (model in models) if models else None,
        "reasoning_effort": get_toml_string(target, "model_reasoning_effort"),
        "base_url": get_toml_string(target, "base_url"),
        "wire_api": get_toml_string(target, "wire_api"),
        "key_ok": key_ok,
        "key_masked": key_display,
        "catalog_path": str(catalog_file),
        "catalog_exists": catalog_file.is_file(),
        "model_count": len(models),
        "models": models,
        "home": str(p_home),
        "home_initialized": p_home.is_dir(),
        "sessions": count_profile_sessions(p_home),
    }


def show_profile(name: str, as_json: bool = False, codex_home: Optional[Path] = None) -> None:
    info = get_profile_details(name, codex_home)
    if as_json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return
    print(f"Profile：{info['name']}")
    print(f"  配置文件：{info['config_path']}")
    print(f"  Provider：{info['model_provider']}")
    print(f"  base_url：{info['base_url'] or '（未设置）'}")
    print(f"  wire_api：{info['wire_api'] or '（未设置）'}")
    print(f"  API Key ：{info['key_masked']}")
    model_str = str(info["model"] or "（未设置）")
    if info["model_in_catalog"] is False:
        model_str += "（警告：不在模型目录中）"
    print(f"  默认模型：{model_str}")
    if info["reasoning_effort"]:
        print(f"  推理强度：{info['reasoning_effort']}")
    if info["catalog_exists"]:
        models = info["models"]
        preview = "、".join(models[:10]) + ("..." if len(models) > 10 else "")
        print(f"  模型目录：{info['catalog_path']}（{info['model_count']} 个：{preview}）")
    else:
        print(f"  模型目录：{info['catalog_path']}（不存在，可运行 sync-models {name}）")
    home_state = "已初始化" if info["home_initialized"] else "未初始化（首次启动时自动创建）"
    print(f"  独立目录：{info['home']}（{home_state}，{info['sessions']} 个会话）")


def resolve_profile_key(profile_path: Path) -> str:
    key = get_toml_string(profile_path, "experimental_bearer_token")
    if is_placeholder_key(key):
        env_key_name = get_toml_string(profile_path, "env_key")
        if env_key_name:
            key = os.environ.get(env_key_name, "")
    return key


def list_profiles(codex_home: Optional[Path] = None) -> List[str]:
    home = codex_home or get_codex_home()
    if not home.is_dir():
        return []
    names = []
    for entry in home.iterdir():
        if entry.is_file() and entry.name.endswith(".config.toml"):
            names.append(entry.name[: -len(".config.toml")])
    return sorted(set(names))


def get_catalog_name(profile_path: Path, name: str) -> str:
    return get_toml_string(profile_path, "model_catalog_json") or f"{name}-models.json"


def count_profile_sessions(profile_home: Path) -> int:
    sdir = profile_home / "sessions"
    if not sdir.is_dir():
        return 0
    return sum(1 for _ in sdir.rglob("*.jsonl"))


def list_profiles_json(codex_home: Optional[Path] = None) -> str:
    home = codex_home or get_codex_home()
    out = []
    for name in list_profiles(home):
        path = get_profile_config_path(home, name)
        model = get_toml_string(path, "model")
        base_url = get_toml_string(path, "base_url")
        catalog = get_toml_string(path, "model_catalog_json")
        key = get_toml_string(path, "experimental_bearer_token")
        p_home = get_profile_home(home, name)
        out.append(
            {
                "name": name,
                "model": model,
                "base_url": base_url,
                "catalog": catalog,
                "key_ok": not is_placeholder_key(key),
                "home": str(p_home),
                "sessions": count_profile_sessions(p_home),
            }
        )
    return json.dumps(out, ensure_ascii=False, indent=2)


def read_profile_summary(codex_home: Path, name: str) -> Dict[str, str]:
    path = get_profile_config_path(codex_home, name)
    data = load_toml(path)
    return {
        "model": str(data.get("model") or ""),
        "model_provider": str(data.get("model_provider") or name),
        "base_url": get_toml_string(path, "base_url"),
        "catalog": str(data.get("model_catalog_json") or f"{name}-models.json"),
    }


def list_profile_models(name: str, codex_home: Optional[Path] = None) -> List[str]:
    home = codex_home or get_codex_home()
    target = get_profile_config_path(home, name)
    if not target.is_file():
        raise SwitcherError(f"不存在 profile：{name}")
    catalog = get_catalog_name(target, name)
    catalog_file = home / catalog
    if not catalog_file.is_file():
        raise SwitcherError(f"模型目录不存在：{catalog_file}；请先执行 codex-switcher sync-models {name}")
    try:
        raw = json.loads(catalog_file.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SwitcherError(f"无法解析模型目录：{catalog_file}") from exc
    models = raw.get("models", []) if isinstance(raw, dict) else raw
    result = []
    if isinstance(models, list):
        for item in models:
            if isinstance(item, str) and item:
                result.append(item)
            elif isinstance(item, dict) and item.get("slug"):
                result.append(str(item["slug"]))
    return result


def create_profile(name: str, codex_home: Optional[Path] = None) -> Path:
    validate_name(name)
    reject_reserved_name(name)
    home = codex_home or get_codex_home()
    target = get_profile_config_path(home, name)
    if target.exists():
        raise SwitcherError(f"profile 已存在，不会覆盖：{target}")
    provider_section = f'"{name}"' if "." in name else name
    content = (
        f'model_provider = "{name}"\n'
        'model = "gpt-5.5"\n'
        'review_model = "gpt-5.5"\n'
        'model_reasoning_effort = "high"\n'
        "disable_response_storage = true\n"
        'network_access = "enabled"\n'
        f'model_catalog_json = "{name}-models.json"\n'
        'plan_mode_reasoning_effort = "high"\n'
        'approvals_reviewer = "auto_review"\n'
        "\n"
        f"[model_providers.{provider_section}]\n"
        f'name = "{name}"\n'
        'base_url = "https://你的中转站/v1"\n'
        'wire_api = "responses"\n'
        "requires_openai_auth = false\n"
        'experimental_bearer_token = "<你的Key>"\n'
    )
    write_text_atomic(target, content, mode=0o600)
    return target


def set_profile_model(name: str, new_model: str, codex_home: Optional[Path] = None) -> None:
    home = codex_home or get_codex_home()
    target = get_profile_config_path(home, name)
    if not target.is_file():
        raise SwitcherError(f"不存在 profile：{name}")
    set_top_level_string(target, "model", new_model)


def edit_profile(name: str, codex_home: Optional[Path] = None) -> int:
    validate_name(name)
    home = codex_home or get_codex_home()
    if is_official_alias(name):
        target = home / "config.toml"
    else:
        target = get_profile_config_path(home, name)
    if not target.is_file():
        raise SwitcherError(f"找不到配置文件：{target}")

    editor = (
        os.environ.get("CODEX_SWITCHER_EDITOR")
        or os.environ.get("VISUAL")
        or os.environ.get("EDITOR")
        or ("notepad" if is_windows() else "vim")
    )
    editor_bin = editor if os.path.isfile(editor) else shutil.which(editor)
    if not editor_bin:
        raise SwitcherError(f"找不到编辑器 '{editor}'。可设置 CODEX_SWITCHER_EDITOR。")
    res = subprocess.run([editor_bin, str(target)], check=False)
    return res.returncode


def delete_profile(
    name: str,
    yes: bool = False,
    purge: bool = False,
    codex_home: Optional[Path] = None,
) -> None:
    validate_name(name)
    home = codex_home or get_codex_home()
    target = get_profile_config_path(home, name)
    if not target.is_file():
        raise SwitcherError(f"不存在 profile：{name}")
    p_home = get_profile_home(home, name)
    if not yes:
        if purge:
            prompt = f"确定彻底删除 profile '{name}' 及其独立会话目录与模型目录？[y/N] "
        else:
            prompt = f"确定删除 profile '{name}'？只删除配置文件，保留独立会话目录与 auth.json。[y/N] "
        try:
            answer = input(prompt).strip()
        except EOFError:
            answer = ""
        if answer.lower() not in ("y", "yes"):
            print("已取消。")
            return
    target.unlink()
    if purge:
        for fname in (f"{name}-models.json", f"{name}-models.json.bak"):
            fpath = home / fname
            if fpath.is_file():
                fpath.unlink()
        if p_home.exists():
            shutil.rmtree(p_home)
        print(f"已彻底删除 profile：{name}（含独立会话目录与模型目录）")
    else:
        print(f"已删除 profile：{name}")
        if p_home.is_dir():
            print(f"提示：该 profile 的独立会话目录已保留在 {p_home}；如需一并清理可加 --purge。")


def run_doctor(only: str = "", as_json: bool = False, codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    problems = 0
    try:
        codex_bin: Optional[str] = find_codex()
    except SwitcherError:
        codex_bin = None
        problems += 1

    if only:
        validate_name(only)
        reject_reserved_name(only)
        profiles = [only]
    else:
        profiles = list_profiles(home)

    if not profiles:
        problems += 1

    results = []
    for name in profiles:
        target = get_profile_config_path(home, name)
        issues: List[str] = []
        hints: List[str] = []
        if not target.is_file():
            issues.append(f"配置文件不存在：{target}")
            problems += 1
            results.append({"name": name, "ok": False, "issues": issues, "hints": hints})
            continue
        base_url = get_toml_string(target, "base_url")
        key = resolve_profile_key(target)
        cur_model = get_toml_string(target, "model")
        cur_provider = get_toml_string(target, "model_provider")
        req_openai_auth = get_toml_string(target, "requires_openai_auth").lower() == "true"
        catalog = get_catalog_name(target, name)
        catalog_file = home / catalog
        if not base_url:
            issues.append(f"未配置 base_url；用 codex-switcher edit {name} 填写中转站地址")
        if is_placeholder_key(key):
            issues.append(f"experimental_bearer_token 为空或仍是占位符；用 codex-switcher edit {name} 填写 Key")
        if cur_provider.lower() == "openai" and req_openai_auth:
            hints.append(
                f"model_provider=\"{cur_provider}\" 且 requires_openai_auth=true 容易与官方 OpenAI 认证冲突；"
                "建议改为 requires_openai_auth = false 或使用独立 provider 名。"
            )
        model_count = 0
        if catalog_file.is_file():
            try:
                slugs = list_profile_models(name, home)
            except SwitcherError:
                slugs = []
            model_count = len(slugs)
            if not slugs:
                issues.append(f"模型目录为空或无法解析：{catalog_file}；可执行 codex-switcher sync-models {name}")
            elif cur_model and cur_model not in slugs:
                hints.append(
                    f"默认模型 {cur_model} 不在模型目录中；"
                    f"可用 codex-switcher model {name} 切换或 sync-models {name} 刷新"
                )
        else:
            issues.append(f"模型目录不存在：{catalog_file}；可执行 codex-switcher sync-models {name}")
        p_home = get_profile_home(home, name)
        if not p_home.is_dir():
            hints.append(f"独立会话目录尚未初始化（首次启动时自动创建）：{p_home}")
        problems += len(issues)
        results.append(
            {
                "name": name,
                "ok": len(issues) == 0,
                "base_url": base_url,
                "key_ok": not is_placeholder_key(key),
                "model": cur_model,
                "catalog": str(catalog_file),
                "model_count": model_count,
                "home": str(p_home),
                "home_initialized": p_home.is_dir(),
                "issues": issues,
                "hints": hints,
            }
        )

    if as_json:
        print(
            json.dumps(
                {
                    "ok": problems == 0,
                    "problems": problems,
                    "codex_bin": codex_bin,
                    "codex_home": str(home),
                    "profiles": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if problems == 0 else 1

    print("== codex-switcher doctor ==")
    if codex_bin:
        print(f"[OK] Codex CLI：{codex_bin}")
    else:
        print("[警告] 未找到 Codex CLI；可设置 CODEX_SWITCHER_CODEX_BIN")
    print(f"Codex 主目录：{home}")
    if not profiles:
        print("[警告] 没有任何 profile；先运行 codex-switcher create <名称>")
    for item in results:
        print(f"---- profile：{item['name']} ----")
        if not item.get("base_url") and item["issues"] and "配置文件不存在" in item["issues"][0]:
            print(f"[警告] {item['issues'][0]}")
            continue
        if item["base_url"]:
            print(f"[OK] base_url：{item['base_url']}")
        if item["key_ok"]:
            print("[OK] 已配置 API Key")
        if item["model_count"] > 0:
            print(f"[OK] 模型目录：{item['catalog']}（{item['model_count']} 个模型）")
        for issue in item["issues"]:
            print(f"[警告] {issue}")
        if item["home_initialized"]:
            print(f"[OK] 独立会话目录：{item['home']}")
        for hint in item["hints"]:
            print(f"[提示] {hint}")

    if problems == 0:
        print("全部检查通过。")
        return 0
    print(f"共发现 {problems} 个问题。")
    return 1
