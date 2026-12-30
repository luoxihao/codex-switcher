#!/usr/bin/env python3
"""Invoke configured codex-switcher providers with custom test prompts (zero-dependency stdlib)."""

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple


def _ensure_codex_switcher_importable() -> None:
    try:
        import codex_switcher  # noqa: F401

        return
    except ImportError:
        pass

    here = Path(__file__).resolve()
    candidates: List[Path] = []
    env_lib = os.environ.get("CODEX_SWITCHER_LIB_DIR", "").strip()
    if env_lib:
        candidates.append(Path(env_lib))
    # Inside repo/lib: <root>/codex_switcher/skills/codex-switcher/scripts/csw_call.py -> parents[4] is <root>
    if len(here.parents) > 4:
        candidates.append(here.parents[4])
    candidates.extend(
        [
            Path.cwd() / "src",
            Path.home() / ".local" / "share" / "codex-switcher" / "lib",
            Path("/usr/local/share/codex-switcher/lib"),
            Path("/usr/share/codex-switcher/lib"),
        ]
    )
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidates.append(Path(local_app_data) / "codex-switcher" / "lib")

    for cand in candidates:
        if (cand / "codex_switcher").is_dir():
            sys.path.insert(0, str(cand))
            return

    raise RuntimeError(
        "找不到 codex_switcher Python 核心目录；请在仓库根目录运行或设置 CODEX_SWITCHER_LIB_DIR。"
    )


def _redact_secret(text: str, secret: str) -> str:
    if not text or not secret or len(secret) < 6:
        return text
    return text.replace(secret, "***")


def _extract_content_blocks(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in ("output_text", "text", None):
                val = item.get("text")
                if isinstance(val, str):
                    parts.append(val)
        return "".join(parts)
    return ""


def _parse_sse_events(body: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            obj = json.loads(data)
        except Exception:
            continue
        if isinstance(obj, dict):
            events.append(obj)
    return events


def _parse_responses_body(body: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    stripped = body.lstrip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(body)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else None
            direct = obj.get("output_text")
            if isinstance(direct, str) and direct:
                return direct, usage
            chunks: List[str] = []
            for item in obj.get("output") or []:
                if isinstance(item, dict) and item.get("type") == "message":
                    chunks.append(_extract_content_blocks(item.get("content")))
            return "".join(chunks), usage

    events = _parse_sse_events(body)
    deltas: List[str] = []
    usage: Optional[Dict[str, Any]] = None
    fallback_text = ""
    for ev in events:
        ev_type = ev.get("type")
        if ev_type == "response.output_text.delta" and isinstance(ev.get("delta"), str):
            deltas.append(ev["delta"])
        elif ev_type == "response.completed" and isinstance(ev.get("response"), dict):
            resp = ev["response"]
            if isinstance(resp.get("usage"), dict):
                usage = resp["usage"]
            if not deltas:
                txt, _ = _parse_responses_body(json.dumps(resp))
                fallback_text = txt
    return ("".join(deltas) if deltas else fallback_text), usage


def _parse_chat_body(body: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    stripped = body.lstrip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(body)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else None
            choices = obj.get("choices") or []
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message")
                if isinstance(msg, dict):
                    return _extract_content_blocks(msg.get("content")), usage
            return "", usage

    events = _parse_sse_events(body)
    deltas: List[str] = []
    usage: Optional[Dict[str, Any]] = None
    for ev in events:
        if isinstance(ev.get("usage"), dict):
            usage = ev["usage"]
        choices = ev.get("choices") or []
        if choices and isinstance(choices[0], dict):
            delta = choices[0].get("delta")
            if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                deltas.append(delta["content"])
    return "".join(deltas), usage


def _call_responses(
    base_url: str,
    key: str,
    model: str,
    prompt: str,
    system: str,
    max_tokens: int,
    timeout: int,
    extra_headers: Dict[str, str],
) -> Dict[str, Any]:
    from codex_switcher.http_client import http_request, short_error_message

    payload: Dict[str, Any] = {
        "model": model,
        "input": prompt,
        "max_output_tokens": max_tokens,
    }
    if system:
        payload["instructions"] = system

    url = base_url + "/responses"
    ok, status, ms, body = http_request(
        "POST", url, key, payload, timeout=timeout, extra_headers=extra_headers
    )
    if not ok and status == 400 and "stream" in body.lower():
        payload["stream"] = True
        ok, status, ms, body = http_request(
            "POST", url, key, payload, timeout=timeout, extra_headers=extra_headers
        )

    if ok:
        text, usage = _parse_responses_body(body)
        return {
            "ok": True,
            "api_used": "responses",
            "status": status,
            "latency_ms": ms,
            "text": _redact_secret(text, key),
            "usage": usage,
            "error": None,
        }
    return {
        "ok": False,
        "api_used": "responses",
        "status": status,
        "latency_ms": ms,
        "text": "",
        "usage": None,
        "error": _redact_secret(short_error_message(body, limit=240), key),
    }


def _call_chat(
    base_url: str,
    key: str,
    model: str,
    prompt: str,
    system: str,
    max_tokens: int,
    timeout: int,
    extra_headers: Dict[str, str],
) -> Dict[str, Any]:
    from codex_switcher.http_client import http_request, short_error_message

    messages: List[Dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    url = base_url + "/chat/completions"
    ok, status, ms, body = http_request(
        "POST", url, key, payload, timeout=timeout, extra_headers=extra_headers
    )
    if not ok and status == 400 and "stream" in body.lower():
        payload["stream"] = True
        ok, status, ms, body = http_request(
            "POST", url, key, payload, timeout=timeout, extra_headers=extra_headers
        )

    if ok:
        text, usage = _parse_chat_body(body)
        return {
            "ok": True,
            "api_used": "chat/completions",
            "status": status,
            "latency_ms": ms,
            "text": _redact_secret(text, key),
            "usage": usage,
            "error": None,
        }
    return {
        "ok": False,
        "api_used": "chat/completions",
        "status": status,
        "latency_ms": ms,
        "text": "",
        "usage": None,
        "error": _redact_secret(short_error_message(body, limit=240), key),
    }


def _invoke_profile(
    profile_name: str,
    prompt: str,
    system: str,
    model_override: str,
    api_mode: str,
    max_tokens: int,
    timeout: int,
) -> Dict[str, Any]:
    from codex_switcher.paths import get_codex_home, get_profile_config_path
    from codex_switcher.profiles import is_placeholder_key, reject_reserved_name, resolve_profile_key, validate_name
    from codex_switcher.toml_edit import get_provider_headers, get_toml_string

    validate_name(profile_name)
    reject_reserved_name(profile_name)
    home = get_codex_home()
    p_path = get_profile_config_path(home, profile_name)
    if not p_path.is_file():
        return {
            "profile": profile_name,
            "model": model_override or "",
            "base_url": "",
            "ok": False,
            "api_used": None,
            "fallback_from": None,
            "status": 0,
            "latency_ms": 0,
            "text": "",
            "usage": None,
            "error": f"profile not found: {profile_name}",
        }

    base_url = get_toml_string(p_path, "base_url").rstrip("/")
    model = model_override or get_toml_string(p_path, "model")
    key = resolve_profile_key(p_path)
    extra_headers = get_provider_headers(p_path)

    if not base_url or is_placeholder_key(key) or not model:
        missing: List[str] = []
        if not base_url:
            missing.append("base_url")
        if is_placeholder_key(key):
            missing.append("api_key")
        if not model:
            missing.append("model")
        return {
            "profile": profile_name,
            "model": model,
            "base_url": base_url,
            "ok": False,
            "api_used": None,
            "fallback_from": None,
            "status": 0,
            "latency_ms": 0,
            "text": "",
            "usage": None,
            "error": f"missing or invalid: {', '.join(missing)}",
        }

    if api_mode == "responses":
        res = _call_responses(base_url, key, model, prompt, system, max_tokens, timeout, extra_headers)
        fallback_from = None
    elif api_mode == "chat":
        res = _call_chat(base_url, key, model, prompt, system, max_tokens, timeout, extra_headers)
        fallback_from = None
    else:
        res = _call_responses(base_url, key, model, prompt, system, max_tokens, timeout, extra_headers)
        fallback_from = None
        if not res["ok"]:
            first_err = f"responses HTTP {res['status']}: {res['error']}"
            res = _call_chat(base_url, key, model, prompt, system, max_tokens, timeout, extra_headers)
            fallback_from = first_err

    return {
        "profile": profile_name,
        "model": model,
        "base_url": base_url,
        "fallback_from": fallback_from,
        **res,
    }


def _read_prompt(args: argparse.Namespace) -> str:
    sources = sum(bool(x) for x in (args.prompt, args.prompt_file, args.stdin))
    if sources != 1:
        raise ValueError("请且仅请指定一个输入源：--prompt、--prompt-file 或 --stdin。")
    if args.prompt:
        return args.prompt
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8")
    return sys.stdin.read()


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(
        description="使用 codex-switcher 中已配置的 provider 发送自定义测试 prompt（不输出明文 API Key）。"
    )
    parser.add_argument("profile", nargs="?", help="目标 profile 名称（使用 --list 或 --all 时可省略）")
    parser.add_argument("--list", action="store_true", help="列出已配置 profile（不含明文 Key）")
    parser.add_argument("--all", action="store_true", help="向全部已配置 profile 发送同一测试 prompt")
    parser.add_argument("--prompt", help="直接传入测试 prompt 文本")
    parser.add_argument("--prompt-file", help="从 UTF-8 文件读取测试 prompt")
    parser.add_argument("--stdin", action="store_true", help="从标准输入读取测试 prompt")
    parser.add_argument("--system", default="", help="可选 system / instructions 文本")
    parser.add_argument("--model", default="", help="覆盖 profile 默认模型")
    parser.add_argument(
        "--api",
        choices=("auto", "responses", "chat"),
        default="auto",
        help="请求协议：auto（默认，先试 /responses 再回退 /chat/completions）、responses 或 chat",
    )
    parser.add_argument("--max-tokens", type=int, default=256, help="最大输出 token 数（默认 256）")
    parser.add_argument("--timeout", type=int, default=30, help="单次请求超时秒数（默认 30）")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(argv)

    try:
        _ensure_codex_switcher_importable()
        from codex_switcher.errors import SwitcherError
        from codex_switcher.profiles import list_profiles, list_profiles_json
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    if args.list:
        if args.json:
            print(list_profiles_json())
        else:
            for name in list_profiles():
                print(name)
        return 0

    try:
        prompt = _read_prompt(args).strip()
        if not prompt:
            raise ValueError("测试 prompt 不能为空。")
        if args.all:
            if args.profile:
                raise ValueError("使用 --all 时不要再指定 profile 名称。")
            targets = list_profiles()
            if not targets:
                raise SwitcherError("没有任何已配置的 profile。")
        else:
            if not args.profile:
                raise ValueError("请指定 profile 名称，或使用 --all / --list。")
            targets = [args.profile]
    except (ValueError, OSError, SwitcherError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    results: List[Dict[str, Any]] = []
    failures = 0
    for name in targets:
        try:
            entry = _invoke_profile(
                profile_name=name,
                prompt=prompt,
                system=args.system,
                model_override=args.model,
                api_mode=args.api,
                max_tokens=args.max_tokens,
                timeout=args.timeout,
            )
        except SwitcherError as exc:
            entry = {
                "profile": name,
                "model": args.model or "",
                "base_url": "",
                "ok": False,
                "api_used": None,
                "fallback_from": None,
                "status": 0,
                "latency_ms": 0,
                "text": "",
                "usage": None,
                "error": str(exc),
            }
        if not entry["ok"]:
            failures += 1
        results.append(entry)

    if args.json:
        out: Any = results[0] if (len(results) == 1 and not args.all) else {
            "ok": failures == 0,
            "failures": failures,
            "results": results,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for entry in results:
            status_tag = "OK" if entry["ok"] else "FAIL"
            api_label = entry.get("api_used") or "-"
            print(
                f"[{status_tag}] {entry['profile']} model={entry['model']} "
                f"api={api_label} status={entry['status']} latency={entry['latency_ms']}ms"
            )
            if entry.get("fallback_from"):
                print(f"  fallback_from: {entry['fallback_from']}")
            if entry["ok"]:
                if entry["text"]:
                    print(entry["text"])
            else:
                print(f"  error: {entry['error']}")

    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
