"""Shared zero-dependency HTTP client helpers for relay /models and probing."""

import json
import time
from typing import Any, Dict, Optional, Tuple
import urllib.error
import urllib.request

from . import __version__

DEFAULT_TIMEOUT_SECONDS = 20


def short_error_message(body: str, limit: int = 140) -> str:
    """Extract a concise human-readable error string from an HTTP body."""
    try:
        obj = json.loads(body)
        if isinstance(obj, dict):
            err = obj.get("error")
            if isinstance(err, dict):
                code = err.get("code") or err.get("type") or ""
                msg = err.get("message") or ""
                return f"{code}: {msg}".strip(": ")[:limit]
            if isinstance(err, str):
                return err[:limit]
            if "message" in obj:
                return str(obj["message"])[:limit]
    except Exception:
        pass
    return " ".join((body or "").split())[:limit]


def http_request(
    method: str,
    url: str,
    api_key: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Tuple[bool, int, int, str]:
    """Perform an HTTP request returning `(ok, status_code, latency_ms, body)`."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": f"codex-switcher/{__version__}",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)

    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return True, resp.status, int((time.monotonic() - t0) * 1000), body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
        return False, exc.code, int((time.monotonic() - t0) * 1000), body
    except Exception as exc:
        return False, 0, int((time.monotonic() - t0) * 1000), f"{type(exc).__name__}: {exc}"
