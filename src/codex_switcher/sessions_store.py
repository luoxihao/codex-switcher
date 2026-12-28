"""Session storage discovery, mtime-cached metadata scanning, and filtering."""

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .errors import SwitcherError, write_text_atomic

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_FOLDER_DATE_RE = re.compile(r"[\\/]sessions[\\/](\d{4})[\\/](\d{2})[\\/](\d{2})[\\/]")
_CACHE_VERSION = 2

_SYSTEM_USER_PREFIXES = (
    "<environment_context>",
    "<instructions>",
    "<agents.md",
    "# agents.md",
    "<permissions",
    "<skills_instructions>",
    "<turn_aborted>",
    "<user_instructions>",
    "<collaboration_mode>",
    "<multi_agent_",
)


def _is_system_wrapper(text: str) -> bool:
    head = (text or "").lstrip().lower()
    return any(head.startswith(prefix) for prefix in _SYSTEM_USER_PREFIXES)


def _extract_content_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts: List[str] = []
    for item in content:
        if isinstance(item, dict):
            txt = item.get("text")
            if isinstance(txt, str) and txt.strip():
                parts.append(txt.strip())
    return "\n".join(parts).strip()


def _extract_message_from_record(record: object) -> Optional[Tuple[str, str]]:
    """Extract `(role, text)` from a JSONL line (supports both legacy event_msg and response_item)."""
    if not isinstance(record, dict):
        return None
    rec_type = record.get("type")
    pl = record.get("payload")
    if not isinstance(pl, dict):
        return None
    if rec_type == "event_msg":
        ptype = pl.get("type")
        msg = pl.get("message")
        if ptype == "user_message" and isinstance(msg, str) and msg.strip():
            txt = msg.strip()
            if not _is_system_wrapper(txt):
                return ("user", txt)
        elif ptype == "agent_message" and isinstance(msg, str) and msg.strip():
            return ("assistant", msg.strip())
        return None
    if rec_type == "response_item" and pl.get("type") == "message":
        role = pl.get("role")
        if role not in ("user", "assistant"):
            return None
        txt = _extract_content_text(pl.get("content"))
        if not txt:
            return None
        if role == "user" and _is_system_wrapper(txt):
            return None
        return (role, txt)
    return None


def extract_session_messages(path: Path) -> List[Dict[str, str]]:
    """Read real user and assistant turns from a Codex session JSONL file."""
    messages: List[Dict[str, str]] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                pair = _extract_message_from_record(d)
                if pair is None:
                    continue
                role, text = pair
                # Avoid consecutive duplicates if both event_msg and response_item record the same turn
                if messages and messages[-1]["role"] == role and messages[-1]["text"] == text:
                    continue
                messages.append({"role": role, "text": text})
    except OSError:
        pass
    return messages


def session_roots(codex_home: Path) -> List[Tuple[str, Path]]:
    roots: List[Tuple[str, Path]] = [("official", codex_home / "sessions")]
    profiles_dir = codex_home / "profiles"
    if profiles_dir.is_dir():
        for entry in sorted(profiles_dir.iterdir(), key=lambda p: p.name):
            sdir = entry / "sessions"
            if entry.is_dir() and sdir.is_dir():
                roots.append((entry.name, sdir))
    legacy_dir = codex_home / "codex-switcher-vscode"
    if legacy_dir.is_dir():
        for entry in sorted(legacy_dir.iterdir(), key=lambda p: p.name):
            sdir = entry / "sessions"
            if entry.is_dir() and sdir.is_dir():
                roots.append((f"vscode:{entry.name}", sdir))
    return roots


def format_topic(topic: str) -> str:
    clean = " ".join((topic or "").split())
    if len(clean) > 60:
        clean = clean[:57] + "..."
    return clean


def read_topic(path: Path) -> str:
    name_file = path.with_name(path.name + ".name")
    if name_file.is_file():
        try:
            with name_file.open(encoding="utf-8", errors="replace") as nf:
                text = nf.readline().strip()
            if text:
                return text
        except OSError:
            pass
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                pair = _extract_message_from_record(d)
                if pair is not None and pair[0] == "user":
                    return pair[1]
    except OSError:
        pass
    return ""


def _cache_path(codex_home: Path) -> Path:
    return codex_home / "cache" / "codex-switcher-sessions.json"


def _load_cache(codex_home: Path) -> Dict[str, Dict]:
    cp = _cache_path(codex_home)
    if not cp.is_file():
        return {}
    try:
        raw = json.loads(cp.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("version") == _CACHE_VERSION and isinstance(raw.get("entries"), dict):
            return raw["entries"]
    except Exception:
        pass
    return {}


def _save_cache(codex_home: Path, entries: Dict[str, Dict]) -> None:
    cp = _cache_path(codex_home)
    try:
        payload = json.dumps({"version": _CACHE_VERSION, "entries": entries}, ensure_ascii=False)
        write_text_atomic(cp, payload, mode=0o600)
    except OSError:
        pass


def _parse_session_file(path: Path) -> Dict:
    ts = sid = cwd = provider = None
    topic: Optional[str] = None
    name_file = path.with_name(path.name + ".name")
    if name_file.is_file():
        try:
            with name_file.open(encoding="utf-8", errors="replace") as nf:
                topic = nf.readline().strip() or None
        except OSError:
            pass
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if not isinstance(d, dict):
                    continue
                if d.get("type") == "session_meta":
                    pl = d.get("payload") or {}
                    if isinstance(pl, dict):
                        sid = pl.get("session_id") or pl.get("id") or sid
                        cwd = pl.get("cwd") or cwd
                        provider = pl.get("model_provider") or provider
                        ts = pl.get("timestamp") or ts
                elif topic is None:
                    pair = _extract_message_from_record(d)
                    if pair is not None and pair[0] == "user":
                        topic = pair[1]
                if sid and ts and topic is not None:
                    break
    except OSError:
        pass
    if not sid:
        stem = path.name[:-6]
        m_uuid = _UUID_RE.search(stem)
        sid = m_uuid.group(0) if m_uuid else path.name
    return {
        "ts": str(ts or ""),
        "sid": str(sid),
        "provider": str(provider or ""),
        "cwd": str(cwd or ""),
        "topic": format_topic(topic or ""),
    }


def scan_sessions(codex_home: Path, profile_filter: Optional[str] = None) -> List[Dict]:
    from .shared_config import get_provider_to_profile_lookup

    cache = _load_cache(codex_home)
    new_cache: Dict[str, Dict] = {}
    cache_dirty = False
    rows: List[Dict] = []
    scan_all = profile_filter is None
    prov_lookup = get_provider_to_profile_lookup(codex_home)

    for prof, sdir in session_roots(codex_home):
        # In shared mode, sessions for any profile can live inside the primary `official` root.
        if profile_filter and prof not in (profile_filter, "official"):
            continue
        if not sdir.is_dir():
            continue
        for p in sorted(sdir.rglob("*.jsonl")):
            try:
                st = p.stat()
                size = st.st_size
                mtime = st.st_mtime
                mtime_ns = getattr(st, "st_mtime_ns", int(mtime * 1e9))
            except OSError:
                continue

            name_file = p.with_name(p.name + ".name")
            name_mtime_ns = 0
            if name_file.is_file():
                try:
                    nst = name_file.stat()
                    name_mtime_ns = getattr(nst, "st_mtime_ns", int(nst.st_mtime * 1e9))
                except OSError:
                    name_mtime_ns = 0

            key = str(p)
            cached = cache.get(key)
            if (
                isinstance(cached, dict)
                and cached.get("size") == size
                and cached.get("mtime_ns") == mtime_ns
                and cached.get("name_mtime_ns") == name_mtime_ns
            ):
                meta = cached
            else:
                parsed = _parse_session_file(p)
                meta = {
                    "size": size,
                    "mtime_ns": mtime_ns,
                    "name_mtime_ns": name_mtime_ns,
                    **parsed,
                }
                cache_dirty = True

            new_cache[key] = meta
            effective_prof = prof
            if prof == "official":
                prov_name = str(meta["provider"] or "").strip()
                mapped = prov_lookup.get(prov_name)
                if mapped:
                    effective_prof = mapped
            if profile_filter and effective_prof != profile_filter:
                continue
            m_date = _FOLDER_DATE_RE.search(key)
            folder_date = f"{m_date.group(1)}-{m_date.group(2)}-{m_date.group(3)}" if m_date else ""
            rows.append(
                {
                    "profile": effective_prof,
                    "storage_profile": prof,
                    "root": sdir,
                    "path": p,
                    "sort_ts": meta["ts"] or folder_date,
                    "ts": meta["ts"],
                    "sid": meta["sid"],
                    "provider": meta["provider"],
                    "cwd": meta["cwd"],
                    "size": size,
                    "mtime": mtime,
                    "topic": meta["topic"],
                }
            )

    if scan_all and (cache_dirty or len(new_cache) != len(cache)):
        _save_cache(codex_home, new_cache)
    elif not scan_all and cache_dirty:
        merged = dict(cache)
        merged.update(new_cache)
        _save_cache(codex_home, merged)

    return rows


def filter_sessions(rows: List[Dict], search: str = "") -> List[Dict]:
    if not search:
        return rows
    needle = search.lower()
    return [
        r
        for r in rows
        if needle in r["topic"].lower()
        or needle in r["sid"].lower()
        or needle in r["cwd"].lower()
        or needle in r["provider"].lower()
        or needle in r["profile"].lower()
    ]


def find_sessions(
    codex_home: Path,
    query: str,
    profile_filter: Optional[str] = None,
) -> List[Dict]:
    """Find sessions matching an exact session ID or a unique/ambiguous ID prefix."""
    q = (query or "").strip().lower()
    if not q:
        return []
    rows = scan_sessions(codex_home, profile_filter=profile_filter)
    exact = [r for r in rows if r["sid"].lower() == q]
    if exact:
        return sorted(exact, key=lambda r: (r["profile"], r["sid"]))
    prefixed = [r for r in rows if r["sid"].lower().startswith(q)]
    return sorted(prefixed, key=lambda r: (r["profile"], r["sid"]))


def resolve_session(
    codex_home: Path,
    query: str,
    profile_filter: Optional[str] = None,
    storage_filter: Optional[str] = None,
) -> Dict:
    """Resolve a session ID or prefix to a single session; error with candidates on ambiguity."""
    matches = find_sessions(codex_home, query, profile_filter=profile_filter)
    if storage_filter == "shared":
        matches = [r for r in matches if str(r.get("storage_profile", r["profile"])) == "official"]
    elif storage_filter == "isolated":
        matches = [r for r in matches if str(r.get("storage_profile", r["profile"])) != "official"]
    if not matches:
        parts = []
        if profile_filter:
            parts.append(f"profile={profile_filter}")
        if storage_filter:
            parts.append(f"storage={storage_filter}")
        suffix = f"（{', '.join(parts)}）" if parts else ""
        raise SwitcherError(f"未找到会话：{query}{suffix}")
    if len(matches) == 1:
        return matches[0]

    unique_sids = {r["sid"] for r in matches}
    unique_profiles = {r["profile"] for r in matches}
    same_profile_dup = len(unique_sids) == 1 and len(unique_profiles) == 1

    lines = [f"会话 '{query}' 匹配到多条记录（共 {len(matches)} 条）："]
    for r in matches:
        ts_short = (r["sort_ts"] or "未知")[:16].replace("T", " ")
        topic = r["topic"] or "（无主题）"
        storage = str(r.get("storage_profile", r["profile"]))
        loc = "shared" if storage == "official" else f"isolated:{storage}"
        label = f"{r['profile']} ({loc})" if same_profile_dup else str(r["profile"])
        lines.append(
            f"  - [{label}] {r['sid']}  ({r['size'] // 1024}KB, {ts_short})  {topic}"
        )
    if same_profile_dup:
        lines.append("请加 --shared 或 --isolated 指定要操作的副本（推荐运行 csw sessions merge --apply 合并去重）。")
    elif len(unique_sids) == 1:
        lines.append("请使用 --profile <name> 指定要操作的副本（也可运行 csw sessions merge --apply 合并去重）。")
    else:
        lines.append("请提供更长的会话 ID 前缀，或加 --profile <name> 缩小范围。")
    raise SwitcherError("\n".join(lines))


def find_session(codex_home: Path, sid: str) -> Optional[Tuple[str, Path, Path]]:
    for prof, sdir in session_roots(codex_home):
        if not sdir.is_dir():
            continue
        for p in sorted(sdir.rglob("*.jsonl")):
            if f"-{sid}.jsonl" in p.name:
                return prof, sdir, p
            try:
                with p.open(encoding="utf-8", errors="replace") as f:
                    for line in f:
                        try:
                            d = json.loads(line)
                        except Exception:
                            continue
                        if isinstance(d, dict) and d.get("type") == "session_meta":
                            pl = d.get("payload") or {}
                            if isinstance(pl, dict) and (pl.get("session_id") == sid or pl.get("id") == sid):
                                return prof, sdir, p
                            break
            except OSError:
                continue
    return None
