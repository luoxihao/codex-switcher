"""Environment diagnostics and safe auto-fixing (`codex-switcher doctor [--fix]`)."""

import json
import os
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional

from .daemon import read_daemon_entries
from .errors import SwitcherError, write_text_atomic
from .homes import _remove_stale_auth_link, prepare_profile_home
from .paths import find_codex, get_codex_home, get_profile_config_path, get_profile_home
from .profiles import (
    DEPRECATED_TOP_LEVEL_KEYS,
    get_catalog_name,
    is_placeholder_key,
    list_profile_models,
    list_profiles,
    reject_reserved_name,
    resolve_profile_key,
    validate_name,
)
from .toml_edit import get_toml_string, load_toml, remove_top_level_keys

_REQ_OPENAI_AUTH_RE = re.compile(r"(?m)^(\s*requires_openai_auth\s*=\s*)true(\s*(?:#.*)?)$")


def _find_deprecated_keys(path: Path) -> List[str]:
    data = load_toml(path)
    return [k for k in DEPRECATED_TOP_LEVEL_KEYS if k in data]


def _fix_single_profile(home: Path, name: str) -> List[str]:
    """Apply safe, backed-up fixes to a single profile and its isolated home."""
    target = get_profile_config_path(home, name)
    if not target.is_file():
        return []
    actions: List[str] = []
    deprecated = _find_deprecated_keys(target)
    has_own_key = not is_placeholder_key(resolve_profile_key(target))
    req_auth_true = get_toml_string(target, "requires_openai_auth").lower() == "true"
    cur_provider = get_toml_string(target, "model_provider")
    fix_req_auth = has_own_key and cur_provider.lower() == "openai" and req_auth_true

    if deprecated or fix_req_auth:
        shutil.copy2(str(target), str(target) + ".bak")
        if deprecated:
            removed = remove_top_level_keys(target, DEPRECATED_TOP_LEVEL_KEYS)
            if removed:
                actions.append(f"已移除废弃键：{', '.join(removed)}（已备份 .bak）")
        if fix_req_auth:
            txt = target.read_text(encoding="utf-8")
            new_txt, cnt = _REQ_OPENAI_AUTH_RE.subn(r"\1false\2", txt)
            if cnt > 0:
                write_text_atomic(target, new_txt, mode=0o600)
                actions.append("已将 requires_openai_auth 改为 false（已备份 .bak）")

    p_home = get_profile_home(home, name)
    if p_home.is_dir():
        if has_own_key and _remove_stale_auth_link(home, p_home):
            actions.append("已移除遗留的官方 auth.json 软链")
        if actions:
            prepare_profile_home(home, name)
            actions.append("已同步更新独立目录 config.toml")

    return actions


def run_doctor(
    only: str = "",
    as_json: bool = False,
    fix: bool = False,
    codex_home: Optional[Path] = None,
) -> int:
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

    global_hints: List[str] = []
    legacy_vscode_dir = home / "codex-switcher-vscode"
    if legacy_vscode_dir.is_dir():
        global_hints.append(
            f"检测到旧版 VS Code 隔离目录 {legacy_vscode_dir}（新版本已默认共享 ~/.codex，确认无旧会话后可手动删除）。"
        )
    profiles_dir = home / "profiles"
    if profiles_dir.is_dir():
        iso_session_count = sum(
            1
            for entry in profiles_dir.iterdir()
            if entry.is_dir() and (entry / "sessions").is_dir()
            for _ in (entry / "sessions").rglob("*.jsonl")
        )
        if iso_session_count > 0:
            global_hints.append(
                f"检测到 {iso_session_count} 个旧隔离目录会话（profiles/*/sessions/）；"
                "如需在共享模式侧边栏直接查看，可运行 csw sessions merge 预览合并。"
            )
    shared_cfg = home / "config.toml"
    if shared_cfg.is_file():
        cfg_text = shared_cfg.read_text(encoding="utf-8", errors="replace")
        has_top_notify = False
        for line in cfg_text.splitlines():
            s = line.lstrip()
            if s.startswith("["):
                break
            if s.startswith("notify") and "=" in s:
                has_top_notify = True
                break
        if has_top_notify and "__on-turn-complete" not in cfg_text:
            global_hints.append(
                "检测到 ~/.codex/config.toml 已配置自定义 notify（保留不覆盖）；"
                "VS Code 内新建会话可按需手动运行 csw sessions tag --apply 补齐名称前缀。"
            )

    results: List[Dict[str, object]] = []
    for name in profiles:
        fixed_actions: List[str] = []
        if fix:
            fixed_actions = _fix_single_profile(home, name)

        target = get_profile_config_path(home, name)
        issues: List[str] = []
        hints: List[str] = []
        if not target.is_file():
            issues.append(f"配置文件不存在：{target}")
            problems += 1
            results.append({"name": name, "ok": False, "issues": issues, "hints": hints, "fixed": fixed_actions})
            continue

        base_url = get_toml_string(target, "base_url")
        key = resolve_profile_key(target)
        cur_model = get_toml_string(target, "model")
        cur_provider = get_toml_string(target, "model_provider")
        req_openai_auth = get_toml_string(target, "requires_openai_auth").lower() == "true"
        deprecated = _find_deprecated_keys(target)
        catalog = get_catalog_name(target, name)
        catalog_file = home / catalog

        if not base_url:
            issues.append(f"未配置 base_url；用 codex-switcher edit {name} 填写中转站地址")
        if is_placeholder_key(key):
            issues.append(f"experimental_bearer_token 为空或仍是占位符；用 codex-switcher edit {name} 填写 Key")
        if cur_provider.lower() == "openai" and req_openai_auth:
            hints.append(
                f'model_provider="{cur_provider}" 且 requires_openai_auth=true 容易与官方 OpenAI 认证冲突；'
                "可运行 codex-switcher doctor --fix 自动修正。"
            )
        if deprecated:
            hints.append(
                f"包含新版 Codex 已忽略的废弃键：{', '.join(deprecated)}；"
                "可运行 codex-switcher doctor --fix 清理（会备份 .bak）。"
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
        if p_home.is_dir():
            dst_auth = p_home / "auth.json"
            if not is_placeholder_key(key) and dst_auth.is_symlink():
                try:
                    if os.path.realpath(str(dst_auth)) == os.path.realpath(str(home / "auth.json")):
                        hints.append("独立目录仍存在遗留的官方 auth.json 软链；可运行 codex-switcher doctor --fix 移除。")
                except OSError:
                    pass
            daemon_entries = read_daemon_entries(p_home)
            stale_pids = [int(e["pid"]) for e in daemon_entries if not e["alive"] and int(e["pid"]) > 0]
            if stale_pids:
                hints.append(
                    f"存在过期 app-server PID 文件（{stale_pids}）；可运行 codex-switcher daemon stop {name} 清理。"
                )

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
                "fixed": fixed_actions,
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
                    "global_hints": global_hints,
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
    for gh in global_hints:
        print(f"[提示] {gh}")
    if not profiles:
        print("[警告] 没有任何 profile；先运行 codex-switcher create <名称>")
    for item in results:
        print(f"---- profile：{item['name']} ----")
        for fa in item["fixed"]:
            print(f"[修复] {fa}")
        if not item.get("base_url") and item["issues"] and "配置文件不存在" in str(item["issues"][0]):
            print(f"[警告] {item['issues'][0]}")
            continue
        if item["base_url"]:
            print(f"[OK] base_url：{item['base_url']}")
        if item["key_ok"]:
            print("[OK] 已配置 API Key")
        if int(item["model_count"]) > 0:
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
