"""Automatic and manual `<profile> - <name>` session title tagging for Codex."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .errors import write_text_atomic
from .paths import get_codex_home
from .profiles import list_profiles
from .shared_config import get_provider_to_profile_lookup


def _known_prefixes(codex_home: Path, extra: Optional[Set[str]] = None) -> List[str]:
    names: Set[str] = {"official"}
    names.update(list_profiles(codex_home))
    if extra:
        names.update(extra)
    return sorted((n for n in names if n), key=len, reverse=True)


def resolve_provider_prefix(model_provider: str, provider_map: Dict[str, str]) -> str:
    prov = (model_provider or "").strip()
    if not prov:
        return "official"
    if prov in provider_map:
        return provider_map[prov]
    if prov.lower() in ("openai", "official"):
        return "official"
    return prov


def compute_tagged_name(
    current_name: str,
    prefix: str,
    known_prefixes: List[str],
    strip: bool = False,
) -> Tuple[str, bool]:
    """Compute idempotent tagged (or stripped) session display name.

    Returns `(new_name, changed)`.
    """
    clean = " ".join((current_name or "").split())
    if not clean:
        return "", False

    stripped = clean
    for p in known_prefixes:
        marker = f"{p} - "
        if stripped.startswith(marker):
            stripped = stripped[len(marker):].strip()
            break

    if strip:
        return stripped, (stripped != clean and bool(stripped))

    expected_marker = f"{prefix} - "
    if clean.startswith(expected_marker):
        return clean, False
    if not stripped:
        return clean, False
    new_name = f"{expected_marker}{stripped}"
    return new_name, (new_name != clean)


def _sync_session_index(codex_home: Path, updates: Dict[str, str]) -> int:
    """Update `thread_name` entries in `session_index.jsonl` for the given session IDs."""
    if not updates:
        return 0
    index_path = codex_home / "session_index.jsonl"
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    lines_out: List[str] = []
    seen: Set[str] = set()
    changed = 0

    if index_path.is_file():
        raw_lines = index_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in raw_lines:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except Exception:
                lines_out.append(line)
                continue
            if isinstance(rec, dict) and str(rec.get("id") or "") in updates:
                sid = str(rec["id"])
                target_name = updates[sid]
                seen.add(sid)
                if rec.get("thread_name") != target_name:
                    rec["thread_name"] = target_name
                    rec["updated_at"] = now_iso
                    changed += 1
                lines_out.append(json.dumps(rec, ensure_ascii=False))
            else:
                lines_out.append(line)

    for sid, target_name in sorted(updates.items()):
        if sid not in seen:
            lines_out.append(
                json.dumps(
                    {"id": sid, "thread_name": target_name, "updated_at": now_iso},
                    ensure_ascii=False,
                )
            )
            changed += 1

    if changed > 0:
        write_text_atomic(index_path, "\n".join(lines_out) + "\n", mode=0o600)
    return changed


def remove_session_index_entry(codex_home: Path, sid: str) -> bool:
    """Remove any entries matching `sid` from `session_index.jsonl`."""
    index_path = codex_home / "session_index.jsonl"
    if not sid or not index_path.is_file():
        return False
    raw_lines = index_path.read_text(encoding="utf-8", errors="replace").splitlines()
    lines_out: List[str] = []
    removed = False
    for line in raw_lines:
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except Exception:
            lines_out.append(line)
            continue
        if isinstance(rec, dict) and str(rec.get("id") or "") == sid:
            removed = True
            continue
        lines_out.append(line)
    if removed:
        content = ("\n".join(lines_out) + "\n") if lines_out else ""
        write_text_atomic(index_path, content, mode=0o600)
    return removed


def _db_targets(codex_home: Path) -> List[Path]:
    dbs: List[Path] = []
    main_db = codex_home / "state_5.sqlite"
    if main_db.is_file():
        dbs.append(main_db)
    profiles_dir = codex_home / "profiles"
    if profiles_dir.is_dir():
        for entry in sorted(profiles_dir.iterdir(), key=lambda p: p.name):
            db = entry / "state_5.sqlite"
            if entry.is_dir() and db.is_file():
                dbs.append(db)
    return dbs


def tag_sessions(
    codex_home: Optional[Path] = None,
    apply: bool = False,
    strip: bool = False,
    session_id: str = "",
    as_json: bool = False,
    quiet: bool = False,
) -> int:
    """Preview or apply `<profile> - <name>` prefixes across Codex `state_5.sqlite` & `session_index.jsonl`."""
    home = codex_home or get_codex_home()
    provider_map = get_provider_to_profile_lookup(home)
    changes: List[Dict[str, str]] = []

    for db_path in _db_targets(home):
        root_dir = db_path.parent
        fallback_profile = root_dir.name if root_dir != home else ""
        try:
            conn = sqlite3.connect(str(db_path), timeout=5)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
            if "id" not in cols or "name" not in cols:
                conn.close()
                continue
            select_title = "title" if "title" in cols else "''"
            select_prov = "model_provider" if "model_provider" in cols else "''"
            if session_id:
                rows = conn.execute(
                    f"SELECT id, {select_prov}, {select_title}, name FROM threads WHERE id = ?",
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT id, {select_prov}, {select_title}, name FROM threads"
                ).fetchall()
        except sqlite3.Error:
            continue

        extra_prefixes = {
            resolve_provider_prefix(str(r[1] or ""), provider_map) for r in rows
        }
        if fallback_profile:
            extra_prefixes.add(fallback_profile)
        known = _known_prefixes(home, extra_prefixes)

        db_updates: List[Tuple[str, str]] = []
        index_updates: Dict[str, str] = {}
        for sid, raw_prov, raw_title, raw_name in rows:
            sid_s = str(sid or "").strip()
            if not sid_s:
                continue
            prov_s = str(raw_prov or "").strip()
            prefix = fallback_profile if (fallback_profile and prov_s.lower() == "openai") else resolve_provider_prefix(prov_s, provider_map)
            base_source = str(raw_name or "").strip() or str(raw_title or "").strip()
            if not base_source:
                continue
            new_name, changed = compute_tagged_name(base_source, prefix, known, strip=strip)
            if not changed:
                # Even if sqlite already matches, ensure session_index.jsonl stays aligned when applying single-session hook
                if session_id and apply and new_name:
                    index_updates[sid_s] = new_name
                continue
            changes.append(
                {
                    "session_id": sid_s,
                    "prefix": prefix,
                    "old_name": str(raw_name or raw_title or ""),
                    "new_name": new_name,
                    "home": str(root_dir),
                }
            )
            if apply:
                db_updates.append((new_name, sid_s))
                index_updates[sid_s] = new_name

        if apply and db_updates:
            try:
                conn.executemany("UPDATE threads SET name = ? WHERE id = ?", db_updates)
                conn.commit()
            except sqlite3.Error:
                pass
        conn.close()

        if apply and index_updates:
            try:
                _sync_session_index(root_dir, index_updates)
            except OSError:
                pass

    if quiet:
        return 0

    if as_json:
        print(
            json.dumps(
                {
                    "applied": apply,
                    "strip": strip,
                    "count": len(changes),
                    "changes": changes,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not changes:
        action_word = "剥离前缀" if strip else "添加前缀"
        print(f"所有会话名称均已是最新状态，无需{action_word}。")
        return 0

    verb = "剥离前缀" if strip else "添加前缀"
    mode_label = f"已执行{verb}" if apply else f"预览模式：不修改文件，加 --apply 才会{verb}"
    print(f"== 会话名称打标（{mode_label}）==")
    for item in changes:
        print(f"  {item['session_id'][:8]}  {item['old_name']}  ->  {item['new_name']}")

    if not apply:
        flag = " --strip --apply" if strip else " --apply"
        print(f"\n确认无误后执行：csw sessions tag{flag}")
    else:
        print(f"\n完成：共更新 {len(changes)} 条会话名称。")
    return 0


def handle_turn_complete(args: List[str], codex_home: Optional[Path] = None) -> int:
    """Fast, fault-tolerant Codex `notify` callback (`__on-turn-complete`)."""
    sid = ""
    if args:
        try:
            payload = json.loads(args[0])
            if isinstance(payload, dict):
                sid = str(payload.get("thread-id") or payload.get("session_id") or "").strip()
        except Exception:
            sid = ""
    try:
        tag_sessions(codex_home=codex_home, apply=True, session_id=sid, quiet=True)
    except Exception:
        pass
    return 0
