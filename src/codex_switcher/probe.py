"""Live connectivity testing for relay /models and /responses endpoints."""

import concurrent.futures
import json
from pathlib import Path
import time
from typing import Optional, Tuple
import urllib.error
import urllib.request

from .errors import SwitcherError
from .paths import get_codex_home, get_profile_config_path
from .profiles import (
    is_placeholder_key,
    list_profile_models,
    list_profiles,
    reject_reserved_name,
    resolve_profile_key,
    validate_name,
)
from .toml_edit import get_toml_string

TIMEOUT_SECONDS = 20


def _short_err(body: str) -> str:
    try:
        obj = json.loads(body)
        if isinstance(obj, dict):
            err = obj.get("error")
            if isinstance(err, dict):
                code = err.get("code") or err.get("type") or ""
                msg = err.get("message") or ""
                return f"{code}: {msg}".strip(": ")[:140]
            if isinstance(err, str):
                return err[:140]
            if "message" in obj:
                return str(obj["message"])[:140]
    except Exception:
        pass
    return " ".join(body.split())[:140]


def _http_req(method: str, url: str, key: str, payload: Optional[dict] = None) -> Tuple[bool, int, int, str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": "codex-switcher/4.0",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return True, resp.status, int((time.monotonic() - t0) * 1000), body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
        return False, exc.code, int((time.monotonic() - t0) * 1000), body
    except Exception as exc:
        return False, 0, int((time.monotonic() - t0) * 1000), f"{type(exc).__name__}: {exc}"


def _probe_responses(base_url: str, key: str, model: str) -> Tuple[bool, int, int, str]:
    url = base_url + "/responses"
    payload = {"model": model, "input": "Reply OK only.", "max_output_tokens": 16}
    ok, st, ms, body = _http_req("POST", url, key, payload)
    if not ok and st == 400 and "stream" in body.lower():
        payload["stream"] = True
        ok, st, ms, body = _http_req("POST", url, key, payload)
    return ok, st, ms, ("OK" if ok else _short_err(body))


def test_profiles(args: list, codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    all_models = False
    only = ""
    for arg in args:
        if arg == "--all-models":
            all_models = True
        elif arg.startswith("-"):
            raise SwitcherError(f"test 不支持参数：{arg}（用法：codex-switcher test [profile] [--all-models]）")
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
    for name in targets:
        p_path = get_profile_config_path(home, name)
        base_url = get_toml_string(p_path, "base_url").rstrip("/")
        model = get_toml_string(p_path, "model")
        key = resolve_profile_key(p_path)

        print(f"==== profile：{name} ====")
        if not base_url or is_placeholder_key(key):
            print("  [跳过] 缺少有效 base_url 或 API Key")
            failures += 1
            continue

        ok_m, st_m, ms_m, body_m = _http_req("GET", base_url + "/models", key)
        if ok_m:
            try:
                cnt = len(json.loads(body_m).get("data") or [])
                print(f"  [OK] GET /models ({ms_m}ms, {cnt} 个模型)")
            except Exception:
                print(f"  [OK] GET /models ({ms_m}ms)")
        else:
            print(f"  [警告] GET /models HTTP {st_m} ({ms_m}ms) -> {_short_err(body_m)}")

        if not model:
            print("  [警告] 未配置默认 model")
            failures += 1
            continue

        ok_r, st_r, ms_r, msg_r = _probe_responses(base_url, key, model)
        if ok_r:
            print(f"  [OK] POST /responses 默认模型 {model} ({ms_r}ms)")
        else:
            print(f"  [FAIL] POST /responses 默认模型 {model} -> HTTP {st_r} ({ms_r}ms): {msg_r}")
            failures += 1

        if all_models:
            try:
                mslugs = [m for m in list_profile_models(name, home) if m != model]
            except SwitcherError:
                mslugs = []
            if mslugs:
                print(f"  测试目录内其余 {len(mslugs)} 个模型：")
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                    futs = [(s, ex.submit(_probe_responses, base_url, key, s)) for s in mslugs]
                    for s, fut in futs:
                        ok2, st2, ms2, msg2 = fut.result()
                        if ok2:
                            print(f"    [OK] {s:<26} ({ms2}ms)")
                        else:
                            print(f"    [FAIL] {s:<26} HTTP {st2} ({ms2}ms): {msg2}")

    return 0 if failures == 0 else 1
