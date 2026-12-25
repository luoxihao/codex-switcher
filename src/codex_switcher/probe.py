"""Live connectivity testing for relay /models, /responses, and /chat/completions."""

import concurrent.futures
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .errors import SwitcherError
from .http_client import http_request, short_error_message
from .paths import get_codex_home, get_profile_config_path
from .profiles import (
    is_placeholder_key,
    list_profile_models,
    list_profiles,
    reject_reserved_name,
    resolve_profile_key,
    set_profile_model,
    validate_name,
)
from .toml_edit import get_provider_headers, get_toml_string


def _probe_responses(
    base_url: str,
    key: str,
    model: str,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Tuple[bool, int, int, str]:
    url = base_url + "/responses"
    payload = {"model": model, "input": "Reply OK only.", "max_output_tokens": 16}
    ok, st, ms, body = http_request("POST", url, key, payload, extra_headers=extra_headers)
    if not ok and st == 400 and "stream" in body.lower():
        payload["stream"] = True
        ok, st, ms, body = http_request("POST", url, key, payload, extra_headers=extra_headers)
    return ok, st, ms, ("OK" if ok else short_error_message(body))


def _probe_chat(
    base_url: str,
    key: str,
    model: str,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Tuple[bool, int, int, str]:
    url = base_url + "/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply OK only."}],
        "max_tokens": 16,
    }
    ok, st, ms, body = http_request("POST", url, key, payload, extra_headers=extra_headers)
    return ok, st, ms, ("OK" if ok else short_error_message(body))


def _probe_model_dual(
    base_url: str,
    key: str,
    model: str,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Dict[str, object]:
    """Probe /responses first, and fall back to /chat/completions on failure."""
    ok_r, st_r, ms_r, msg_r = _probe_responses(base_url, key, model, extra_headers=extra_headers)
    result: Dict[str, object] = {
        "model": model,
        "responses_ok": ok_r,
        "responses_status": st_r,
        "responses_ms": ms_r,
        "responses_message": msg_r,
        "chat_ok": None,
        "chat_status": None,
        "chat_ms": None,
        "chat_message": None,
    }
    if not ok_r:
        ok_c, st_c, ms_c, msg_c = _probe_chat(base_url, key, model, extra_headers=extra_headers)
        result["chat_ok"] = ok_c
        result["chat_status"] = st_c
        result["chat_ms"] = ms_c
        result["chat_message"] = msg_c
    return result


def test_profiles(args: list, codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    all_models = False
    auto_fix = False
    as_json = False
    only = ""

    for arg in args:
        if arg == "--all-models":
            all_models = True
        elif arg == "--fix":
            auto_fix = True
        elif arg == "--json":
            as_json = True
        elif arg.startswith("-"):
            raise SwitcherError(
                f"test 不支持参数：{arg}（用法：codex-switcher test [profile] [--all-models] [--fix] [--json]）"
            )
        elif not only:
            only = arg
        else:
            raise SwitcherError("test 最多指定一个 profile 名称。")

    if only:
        validate_name(only)
        reject_reserved_name(only)
        if not get_profile_config_path(home, only).is_file():
            raise SwitcherError(f"不存在 profile：{only}")
        targets = [only]
    else:
        targets = list_profiles(home)
        if not targets:
            raise SwitcherError("没有任何 profile；先运行：codex-switcher create <名称>")

    failures = 0
    report_items: List[Dict[str, object]] = []

    for name in targets:
        p_path = get_profile_config_path(home, name)
        base_url = get_toml_string(p_path, "base_url").rstrip("/")
        model = get_toml_string(p_path, "model")
        key = resolve_profile_key(p_path)
        extra_headers = get_provider_headers(p_path)

        entry: Dict[str, object] = {
            "name": name,
            "base_url": base_url,
            "default_model": model,
            "models_endpoint": None,
            "default_result": None,
            "other_models": [],
            "fixed_to": None,
            "ok": False,
        }

        if not as_json:
            print(f"==== profile：{name} ====")

        if not base_url or is_placeholder_key(key):
            if not as_json:
                print("  [跳过] 缺少有效 base_url 或 API Key")
            entry["error"] = "missing base_url or api key"
            failures += 1
            report_items.append(entry)
            continue

        ok_m, st_m, ms_m, body_m = http_request("GET", base_url + "/models", key, extra_headers=extra_headers)
        if ok_m:
            try:
                cnt = len(json.loads(body_m).get("data") or [])
            except Exception:
                cnt = None
            entry["models_endpoint"] = {"ok": True, "status": st_m, "ms": ms_m, "count": cnt}
            if not as_json:
                if cnt is not None:
                    print(f"  [OK] GET /models ({ms_m}ms, {cnt} 个模型)")
                else:
                    print(f"  [OK] GET /models ({ms_m}ms)")
        else:
            err_m = short_error_message(body_m)
            entry["models_endpoint"] = {"ok": False, "status": st_m, "ms": ms_m, "error": err_m}
            if not as_json:
                print(f"  [警告] GET /models HTTP {st_m} ({ms_m}ms) -> {err_m}")

        if not model:
            if not as_json:
                print("  [警告] 未配置默认 model")
            entry["error"] = "missing default model"
            failures += 1
            report_items.append(entry)
            continue

        default_res = _probe_model_dual(base_url, key, model, extra_headers=extra_headers)
        entry["default_result"] = default_res
        if default_res["responses_ok"]:
            entry["ok"] = True
            if not as_json:
                print(f"  [OK] POST /responses 默认模型 {model} ({default_res['responses_ms']}ms)")
        else:
            if not as_json:
                print(
                    f"  [FAIL] POST /responses 默认模型 {model} -> "
                    f"HTTP {default_res['responses_status']} ({default_res['responses_ms']}ms): "
                    f"{default_res['responses_message']}"
                )
                if default_res["chat_ok"]:
                    print(
                        f"  [提示] {model} 仅支持 /chat/completions（HTTP 200, {default_res['chat_ms']}ms），"
                        "Codex 直连 /responses 无法使用。"
                    )

        # Probe remaining catalog models when --all-models or when --fix needs a replacement.
        need_others = all_models or (auto_fix and not default_res["responses_ok"])
        others_results: List[Dict[str, object]] = []
        if need_others:
            try:
                mslugs = [m for m in list_profile_models(name, home) if m != model]
            except SwitcherError:
                mslugs = []
            if mslugs:
                if not as_json:
                    print(f"  测试目录内其余 {len(mslugs)} 个模型：")
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                    futs = [(s, ex.submit(_probe_model_dual, base_url, key, s, extra_headers)) for s in mslugs]
                    for s, fut in futs:
                        r2 = fut.result()
                        others_results.append(r2)
                        if not as_json:
                            if r2["responses_ok"]:
                                print(f"    [OK]   {s:<26} /responses ({r2['responses_ms']}ms)")
                            elif r2["chat_ok"]:
                                print(
                                    f"    [CHAT] {s:<26} /responses HTTP {r2['responses_status']}，"
                                    f"仅 /chat/completions 可用 ({r2['chat_ms']}ms)"
                                )
                            else:
                                print(
                                    f"    [FAIL] {s:<26} /responses HTTP {r2['responses_status']} "
                                    f"({r2['responses_ms']}ms): {r2['responses_message']}"
                                )
        entry["other_models"] = others_results

        if not default_res["responses_ok"] and auto_fix:
            candidates = [r for r in others_results if r["responses_ok"]]
            if candidates:
                best = min(candidates, key=lambda r: int(r["responses_ms"]))
                new_model = str(best["model"])
                set_profile_model(name, new_model, home)
                entry["fixed_to"] = new_model
                entry["ok"] = True
                if not as_json:
                    print(f"  [FIXED] 已自动将 {name} 的默认模型切换为最快可用模型：{new_model} ({best['responses_ms']}ms)")
            elif not as_json:
                print(f"  [警告] 目录内没有可用于 /responses 的替代模型，保持原配置不变。")

        if not entry["ok"]:
            failures += 1
        report_items.append(entry)

    if as_json:
        print(json.dumps({"ok": failures == 0, "failures": failures, "profiles": report_items}, ensure_ascii=False, indent=2))
    return 0 if failures == 0 else 1
