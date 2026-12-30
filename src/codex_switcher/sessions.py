"""Cross-profile session listing, stats, rename, removal, transfer, and organize."""

import json
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .errors import SwitcherError, write_text_atomic
from .homes import prepare_profile_home
from .paths import get_codex_home, get_profile_config_path, safe_write_stdout
from .profiles import is_official_alias, list_profiles, reject_reserved_name, validate_name
from .session_tagger import _sync_session_index, compute_tagged_name, remove_session_index_entry, tag_sessions
from .sessions_store import (
    extract_session_messages,
    filter_sessions,
    find_session,
    find_sessions,
    format_topic,
    read_topic,
    resolve_session,
    scan_sessions,
    session_roots,
)
from .toml_edit import get_toml_string

__all__ = [
    "extract_session_messages",
    "filter_sessions",
    "find_session",
    "find_sessions",
    "format_topic",
    "list_sessions_output",
    "merge_sessions",
    "organize_sessions",
    "plan_merge_sessions",
    "plan_organize_sessions",
    "print_stats",
    "read_topic",
    "remove_session",
    "rename_session",
    "resolve_session",
    "resume_session",
    "scan_sessions",
    "session_completions",
    "session_roots",
    "show_session",
    "transfer_session",
]


def _local_time(ts: str) -> str:
    if not ts:
        return "未知"
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ts[:16].replace("T", " ")


def _local_date(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
    except Exception:
        return ts[:10] if ts else ""


def list_sessions_output(
    profile_filter: Optional[str] = None,
    search: str = "",
    as_json: bool = False,
    codex_home: Optional[Path] = None,
) -> None:
    home = codex_home or get_codex_home()
    rows = filter_sessions(scan_sessions(home, profile_filter), search)
    rows.sort(key=lambda r: r["sort_ts"])
    if as_json:
        payload = [
            {
                "profile": r["profile"],
                "session_id": r["sid"],
                "provider": r["provider"],
                "timestamp": r["ts"],
                "cwd": r["cwd"],
                "size_bytes": r["size"],
                "topic": r["topic"],
                "path": str(r["path"]),
            }
            for r in rows
        ]
        safe_write_stdout(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return
    if not rows:
        if search:
            print(f"没有找到匹配 '{search}' 的会话。")
        elif profile_filter:
            print(f"没有找到 profile '{profile_filter}' 的会话。")
        else:
            print(f"没有找到会话：{home / 'sessions'} 不存在或为空")
        return
    lines = [
        "%-17s %-14s %-36s %-14s %8s  %-22s %s"
        % ("时间", "Profile", "会话 ID", "Provider", "大小", "目录", "主题")
    ]
    for r in rows:
        lines.append(
            "%-17s %-14s %-36s %-14s %6dKB  %-22s %s"
            % (
                _local_time(r["ts"]),
                r["profile"],
                r["sid"],
                r["provider"],
                r["size"] // 1024,
                r["cwd"],
                r["topic"],
            )
        )
    safe_write_stdout("\n".join(lines) + "\n")


def session_completions(codex_home: Optional[Path] = None) -> List[str]:
    home = codex_home or get_codex_home()
    rows = scan_sessions(home)
    rows.sort(key=lambda r: r["sid"])
    out = []
    for r in rows:
        desc = f"[{r['profile']}] {r['topic']}".replace("\t", " ").strip()
        out.append(f"{r['sid']}\t{desc}")
    return out


def print_stats(as_json: bool = False, codex_home: Optional[Path] = None) -> None:
    home = codex_home or get_codex_home()
    rows = scan_sessions(home)

    def build_groups(key: str) -> List[Dict]:
        groups: Dict[str, Dict] = {}
        for r in rows:
            val = r[key] or "未知"
            item = groups.setdefault(val, {"name": val, "count": 0, "size_bytes": 0, "first": "", "last": ""})
            item["count"] += 1
            item["size_bytes"] += r["size"]
            d = _local_date(r["ts"])
            if d:
                if not item["first"] or d < item["first"]:
                    item["first"] = d
                if d > item["last"]:
                    item["last"] = d
        return sorted(groups.values(), key=lambda g: -g["count"])

    total_size = sum(r["size"] for r in rows)
    by_profile = build_groups("profile")
    by_provider = build_groups("provider")

    if as_json:
        print(
            json.dumps(
                {
                    "total_sessions": len(rows),
                    "total_size_bytes": total_size,
                    "by_profile": by_profile,
                    "by_provider": by_provider,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if not rows:
        print(f"没有找到会话：{home / 'sessions'} 不存在或为空")
        return
    print(f"会话统计：{len(rows)} 个会话，{total_size / 1024 / 1024:.1f} MB")

    def render(title: str, items: List[Dict]) -> None:
        print(title)
        for item in items:
            span = f"{item['first']} ~ {item['last']}" if item["first"] else ""
            print(f"  {item['name']:<16} {item['count']:3d} 个会话 {item['size_bytes'] / 1024 / 1024:8.1f} MB  {span}")

    render("按 Profile：", by_profile)
    render("按 Provider：", by_provider)


def _provider_to_profile_map(codex_home: Path) -> Dict[str, str]:
    candidates: Dict[str, List[str]] = {}
    for pname in list_profiles(codex_home):
        pfile = get_profile_config_path(codex_home, pname)
        prov = get_toml_string(pfile, "model_provider") or pname
        candidates.setdefault(pname, []).append(pname)
        if prov != pname:
            candidates.setdefault(prov, []).append(pname)
    return {k: v[0] for k, v in candidates.items() if len(set(v)) == 1}


def plan_organize_sessions(codex_home: Path) -> Dict[str, List[Dict]]:
    """Compute dry-run migration and deduplication actions without modifying disk."""
    rows = scan_sessions(codex_home)
    prov_map = _provider_to_profile_map(codex_home)

    by_sid: Dict[str, List[Dict]] = {}
    for r in rows:
        by_sid.setdefault(r["sid"], []).append(r)

    dedup_actions: List[Dict] = []
    surviving_paths = set()
    for sid, items in sorted(by_sid.items()):
        if len(items) == 1:
            surviving_paths.add(items[0]["path"])
            continue
        ranked = sorted(
            items,
            key=lambda r: (
                r["size"],
                r["mtime"],
                1 if r.get("storage_profile", r["profile"]) != "official" else 0,
            ),
            reverse=True,
        )
        keeper = ranked[0]
        surviving_paths.add(keeper["path"])
        for dup in ranked[1:]:
            dedup_actions.append(
                {
                    "sid": sid,
                    "remove_profile": dup.get("storage_profile", dup["profile"]),
                    "remove_path": str(dup["path"]),
                    "remove_size": dup["size"],
                    "keep_profile": keeper.get("storage_profile", keeper["profile"]),
                    "keep_path": str(keeper["path"]),
                    "keep_size": keeper["size"],
                    "topic": keeper["topic"],
                }
            )

    move_actions: List[Dict] = []
    for r in sorted(rows, key=lambda x: x["sort_ts"]):
        if r["path"] not in surviving_paths or r.get("storage_profile", r["profile"]) != "official":
            continue
        prov = r["provider"]
        if not prov or prov in ("openai", "official"):
            continue
        target_profile = prov_map.get(prov)
        if not target_profile:
            continue
        move_actions.append(
            {
                "sid": r["sid"],
                "provider": prov,
                "from_profile": "official",
                "to_profile": target_profile,
                "path": str(r["path"]),
                "size": r["size"],
                "topic": r["topic"],
            }
        )

    return {"dedup": dedup_actions, "move": move_actions}


def organize_sessions(apply: bool = False, as_json: bool = False, codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    plan = plan_organize_sessions(home)
    dedup = plan["dedup"]
    moves = plan["move"]

    if not apply:
        if as_json:
            print(json.dumps({"applied": False, "dedup": dedup, "move": moves}, ensure_ascii=False, indent=2))
            return 0
        if not dedup and not moves:
            print("所有会话均已按 Profile 归位且无重复项，无需整理。")
            return 0
        print("== 预览模式（不会修改任何文件，加 --apply 才会执行）==")
        if dedup:
            print(f"计划清理 {len(dedup)} 个重复会话副本（保留更大/更新的一份）：")
            for d in dedup:
                print(
                    f"  [去重] {d['sid']}  删除 {d['remove_profile']} ({d['remove_size'] // 1024}KB)"
                    f"  保留 {d['keep_profile']} ({d['keep_size'] // 1024}KB)"
                )
        if moves:
            print(f"计划归位 {len(moves)} 个旧第三方会话：")
            for m in moves:
                print(f"  [归位] {m['sid']}  official ({m['provider']}) -> {m['to_profile']}  {m['topic']}")
        print("\n确认无误后执行：codex-switcher sessions organize --apply")
        return 0

    removed_count = 0
    moved_count = 0
    for d in dedup:
        rm_path = Path(d["remove_path"])
        if rm_path.is_file():
            rm_path.unlink()
            name_file = rm_path.with_name(rm_path.name + ".name")
            if name_file.is_file():
                name_file.unlink()
            removed_count += 1
            if not as_json:
                print(f"[已去重] {d['sid']}（删除 {d['remove_profile']}，保留 {d['keep_profile']}）")

    for m in moves:
        if not Path(m["path"]).is_file():
            continue
        transfer_session("move", m["sid"], m["to_profile"], home, quiet=as_json)
        moved_count += 1

    if as_json:
        print(
            json.dumps(
                {
                    "applied": True,
                    "removed_duplicates": removed_count,
                    "moved_sessions": moved_count,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    elif removed_count == 0 and moved_count == 0:
        print("没有需要整理的会话。")
    else:
        print(f"整理完成：去重 {removed_count} 个，归位 {moved_count} 个。")
    return 0


def _rewrite_session_provider(src_path: Path, dst_path: Path, target_provider: str) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    rewritten = False
    out_lines: List[str] = []
    with src_path.open(encoding="utf-8", errors="replace") as fin:
        for line in fin:
            if not rewritten:
                try:
                    d = json.loads(line)
                    if isinstance(d, dict) and d.get("type") == "session_meta" and isinstance(d.get("payload"), dict):
                        d["payload"]["model_provider"] = target_provider
                        out_lines.append(json.dumps(d, ensure_ascii=False) + "\n")
                        rewritten = True
                        continue
                except Exception:
                    pass
            out_lines.append(line)
    write_text_atomic(dst_path, "".join(out_lines), mode=0o600)


def _read_isolated_session_name(profile_home: Path, sid: str) -> str:
    """Read the latest display name for `sid` from an isolated profile's sqlite DB or session_index."""
    db = profile_home / "state_5.sqlite"
    if db.is_file():
        try:
            with sqlite3.connect(str(db), timeout=3) as conn:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
                if "id" in cols and "name" in cols:
                    row = conn.execute("SELECT name FROM threads WHERE id = ?", (sid,)).fetchone()
                    if row and row[0] and str(row[0]).strip():
                        return str(row[0]).strip()
        except Exception:
            pass
    idx_file = profile_home / "session_index.jsonl"
    if idx_file.is_file():
        found = ""
        try:
            for line in idx_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                if isinstance(rec, dict) and str(rec.get("id") or "") == sid and rec.get("thread_name"):
                    found = str(rec["thread_name"]).strip()
        except Exception:
            pass
        if found:
            return found
    return ""


def _update_state_db_provider(
    state_db: Path,
    sid: str,
    target_provider: str,
    preferred_name: str = "",
) -> None:
    if not state_db.is_file():
        return
    try:
        with sqlite3.connect(str(state_db), timeout=5) as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
            if preferred_name and "name" in cols:
                conn.execute(
                    "UPDATE threads SET model_provider = ?, name = ? WHERE id = ?",
                    (target_provider, preferred_name, sid),
                )
            else:
                conn.execute(
                    "UPDATE threads SET model_provider = ? WHERE id = ?",
                    (target_provider, sid),
                )
            conn.commit()
    except Exception:
        pass


def plan_merge_sessions(codex_home: Path) -> Dict[str, List[Dict]]:
    """Plan merging isolated `profiles/*/sessions/` back into primary `~/.codex/sessions/`."""
    rows = scan_sessions(codex_home)
    primary_by_sid: Dict[str, Dict] = {}
    isolated_rows: List[Dict] = []

    for r in rows:
        storage = str(r.get("storage_profile", r["profile"]))
        if storage == "official":
            cur = primary_by_sid.get(r["sid"])
            if cur is None or (r["size"], r["mtime"]) > (cur["size"], cur["mtime"]):
                primary_by_sid[r["sid"]] = r
        elif not storage.startswith("vscode:"):
            isolated_rows.append(r)

    merge_actions: List[Dict] = []
    dedup_actions: List[Dict] = []
    seen_best_isolated: Dict[str, Dict] = {}

    for r in sorted(isolated_rows, key=lambda x: (x["size"], x["mtime"]), reverse=True):
        sid = str(r["sid"])
        storage = str(r.get("storage_profile", r["profile"]))
        if sid in seen_best_isolated:
            keeper = seen_best_isolated[sid]
            dedup_actions.append(
                {
                    "sid": sid,
                    "remove_profile": storage,
                    "remove_path": str(r["path"]),
                    "remove_size": r["size"],
                    "keep_profile": str(keeper.get("storage_profile", keeper["profile"])),
                    "keep_size": keeper["size"],
                    "topic": r["topic"],
                }
            )
            continue
        seen_best_isolated[sid] = r
        primary = primary_by_sid.get(sid)
        if primary is not None:
            if (primary["size"], primary["mtime"]) >= (r["size"], r["mtime"]):
                dedup_actions.append(
                    {
                        "sid": sid,
                        "remove_profile": storage,
                        "remove_path": str(r["path"]),
                        "remove_size": r["size"],
                        "keep_profile": "shared",
                        "keep_size": primary["size"],
                        "topic": r["topic"],
                    }
                )
                continue
            merge_actions.append(
                {
                    "sid": sid,
                    "from_profile": storage,
                    "src_root": str(r["root"]),
                    "src_path": str(r["path"]),
                    "replace_path": str(primary["path"]),
                    "size": r["size"],
                    "topic": r["topic"],
                    "action": "replace",
                }
            )
        else:
            merge_actions.append(
                {
                    "sid": sid,
                    "from_profile": storage,
                    "src_root": str(r["root"]),
                    "src_path": str(r["path"]),
                    "replace_path": "",
                    "size": r["size"],
                    "topic": r["topic"],
                    "action": "merge",
                }
            )

    return {"merge": merge_actions, "dedup": dedup_actions}


def merge_sessions(apply: bool = False, as_json: bool = False, codex_home: Optional[Path] = None) -> int:
    """Preview or merge isolated `profiles/*/sessions/` into shared `~/.codex/sessions/`."""
    home = codex_home or get_codex_home()
    plan = plan_merge_sessions(home)
    merges = plan["merge"]
    dedup = plan["dedup"]

    if not apply:
        if as_json:
            print(json.dumps({"applied": False, "merge": merges, "dedup": dedup}, ensure_ascii=False, indent=2))
            return 0
        if not merges and not dedup:
            print("没有需要合并到共享目录的隔离会话。")
            return 0
        print("== 合并预览模式（不会修改任何文件，加 --apply 才会执行）==")
        if merges:
            print(f"计划合并 {len(merges)} 个隔离会话到共享目录 {home / 'sessions'}：")
            for m in merges:
                tag = "覆盖较旧副本" if m["action"] == "replace" else "合并"
                print(f"  [{tag}] {m['sid'][:8]}  profiles/{m['from_profile']} -> shared (provider={m['from_profile']})  {m['topic']}")
        if dedup:
            print(f"计划清理 {len(dedup)} 个较小的隔离重复副本：")
            for d in dedup:
                print(
                    f"  [去重] {d['sid'][:8]}  删除 profiles/{d['remove_profile']} ({d['remove_size'] // 1024}KB)"
                    f"  保留 {d['keep_profile']} ({d['keep_size'] // 1024}KB)"
                )
        print("\n确认无误后执行：csw sessions merge --apply")
        return 0

    merged_count = 0
    removed_dups = 0
    dst_root = home / "sessions"
    main_db = home / "state_5.sqlite"
    extra_index_updates: Dict[str, str] = {}
    known_prefixes = sorted(set(["official"] + list_profiles(home)), key=len, reverse=True)

    for m in merges:
        src_path = Path(m["src_path"])
        if not src_path.is_file():
            continue
        sid_s = str(m["sid"])
        target_provider = str(m["from_profile"])
        iso_home = Path(m["src_root"]).parent
        iso_name = _read_isolated_session_name(iso_home, sid_s)

        if m["replace_path"]:
            dst_path = Path(m["replace_path"])
        else:
            rel = os.path.relpath(str(src_path), str(m["src_root"]))
            dst_path = dst_root / rel
        _rewrite_session_provider(src_path, dst_path, target_provider)
        _update_state_db_provider(main_db, sid_s, target_provider, preferred_name=iso_name)

        best_title = iso_name or str(m.get("topic") or "").strip()
        if best_title:
            tagged, _ = compute_tagged_name(best_title, target_provider, known_prefixes, strip=False)
            if tagged:
                extra_index_updates[sid_s] = tagged

        src_name = src_path.with_name(src_path.name + ".name")
        dst_name = dst_path.with_name(dst_path.name + ".name")
        if src_name.is_file():
            shutil.copy2(str(src_name), str(dst_name))
            if os.name != "nt":
                os.chmod(dst_name, 0o600)
            src_name.unlink()
        src_path.unlink()
        merged_count += 1
        if not as_json:
            print(f"[已合并] {sid_s[:8]}  profiles/{m['from_profile']} -> shared (provider={target_provider})")

    for d in dedup:
        rm_path = Path(d["remove_path"])
        if rm_path.is_file():
            rm_path.unlink()
            nf = rm_path.with_name(rm_path.name + ".name")
            if nf.is_file():
                nf.unlink()
            removed_dups += 1
            if not as_json:
                print(f"[已去重] {d['sid'][:8]}（删除 profiles/{d['remove_profile']}，保留 {d['keep_profile']}）")

    # Apply `<profile> - <name>` prefixes across sqlite & session_index.jsonl (including newly merged sessions)
    if extra_index_updates:
        try:
            _sync_session_index(home, extra_index_updates)
        except OSError:
            pass
    tag_sessions(codex_home=home, apply=True, quiet=True)

    if as_json:
        print(
            json.dumps(
                {
                    "applied": True,
                    "merged_sessions": merged_count,
                    "removed_duplicates": removed_dups,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    elif merged_count == 0 and removed_dups == 0:
        print("没有需要合并的隔离会话。")
    else:
        print(f"合并完成：合并 {merged_count} 个，清理重复 {removed_dups} 个，并已同步会话名称前缀。")
    return 0


def _normalize_profile_filter(profile_filter: Optional[str]) -> Optional[str]:
    if not profile_filter:
        return None
    return "official" if is_official_alias(profile_filter) else profile_filter


def _shorten_message(text: str, max_chars: int = 220) -> str:
    clean = " ".join((text or "").split())
    if len(clean) > max_chars:
        return clean[: max_chars - 3] + "..."
    return clean


def show_session(
    query: str,
    profile_filter: Optional[str] = None,
    storage_filter: Optional[str] = None,
    limit: int = 6,
    as_json: bool = False,
    codex_home: Optional[Path] = None,
) -> None:
    """Display session metadata and a preview of its conversation turns."""
    if not query:
        raise SwitcherError("请指定会话 ID（支持短前缀），例如：csw sessions show 01a2a080")
    if limit <= 0:
        raise SwitcherError("--limit 必须为正整数。")
    home = codex_home or get_codex_home()
    row = resolve_session(
        home,
        query,
        profile_filter=_normalize_profile_filter(profile_filter),
        storage_filter=storage_filter,
    )
    path = Path(row["path"])
    messages = extract_session_messages(path)
    total = len(messages)

    if total <= limit:
        shown = list(messages)
        omitted = 0
        head_count = total
    else:
        head_count = max(1, limit // 2)
        tail_count = limit - head_count
        shown = messages[:head_count] + (messages[-tail_count:] if tail_count > 0 else [])
        omitted = total - len(shown)

    if as_json:
        payload = {
            "profile": row["profile"],
            "session_id": row["sid"],
            "provider": row["provider"],
            "timestamp": row["ts"],
            "cwd": row["cwd"],
            "size_bytes": row["size"],
            "topic": row["topic"],
            "path": str(path),
            "total_messages": total,
            "omitted_messages": omitted,
            "messages": shown,
        }
        safe_write_stdout(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return

    lines = [
        f"会话：{row['sid']}",
        f"  Profile ：{row['profile']}",
        f"  Provider：{row['provider'] or '未知'}",
        f"  时间    ：{_local_time(row['ts'])}",
        f"  大小    ：{row['size'] // 1024}KB",
        f"  目录    ：{row['cwd'] or '未知'}",
        f"  主题    ：{row['topic'] or '（无主题）'}",
        f"  消息数  ：{total} 条（当前展示 {len(shown)} 条）",
    ]
    if not shown:
        lines.append("\n（该会话暂无可预览的用户或助手消息）")
    else:
        lines.append("\n对话预览：")
        for idx, msg in enumerate(shown):
            if omitted > 0 and idx == head_count:
                lines.append(f"  ... 中间省略 {omitted} 条消息（可加 --limit 20 查看更多）...")
            tag = "[用户]" if msg["role"] == "user" else "[助手]"
            lines.append(f"  {tag} {_shorten_message(msg['text'])}")
    lines.append(f"\n恢复命令：csw sessions resume {str(row['sid'])[:8]}")
    safe_write_stdout("\n".join(lines) + "\n")


def resume_session(
    query: str = "",
    use_last: bool = False,
    profile_filter: Optional[str] = None,
    storage_filter: Optional[str] = None,
    extra_args: Optional[List[str]] = None,
    codex_home: Optional[Path] = None,
) -> int:
    """Locate a session across profiles (by ID/prefix or --last) and launch Codex resume."""
    from .launch import launch_official, launch_profile

    home = codex_home or get_codex_home()
    norm_prof = _normalize_profile_filter(profile_filter)
    if use_last:
        rows = [
            r
            for r in scan_sessions(home, profile_filter=norm_prof)
            if not str(r["profile"]).startswith("vscode:")
        ]
        if storage_filter == "shared":
            rows = [r for r in rows if str(r.get("storage_profile", r["profile"])) == "official"]
        elif storage_filter == "isolated":
            rows = [r for r in rows if str(r.get("storage_profile", r["profile"])) != "official"]
        if not rows:
            suffix = f"（profile={norm_prof}）" if norm_prof else ""
            raise SwitcherError(f"没有找到可恢复的会话{suffix}。")
        row = max(rows, key=lambda r: (r["mtime"], r["sort_ts"]))
    else:
        if not query:
            raise SwitcherError(
                "请指定会话 ID（支持短前缀）或 --last，例如：codex-switcher sessions resume 01a2a080"
            )
        row = resolve_session(
            home,
            query,
            profile_filter=norm_prof,
            storage_filter=storage_filter,
        )

    prof = str(row["profile"])
    storage = str(row.get("storage_profile", prof))
    full_sid = str(row["sid"])
    if prof.startswith("vscode:") or storage.startswith("vscode:"):
        raise SwitcherError(
            f"会话 {full_sid} 位于旧版 {storage} 目录，请先用 codex-switcher sessions move 迁移到目标 profile。"
        )
    print(f"正在恢复会话 {full_sid}（Profile：{prof}）...")
    resume_args = ["resume", full_sid] + list(extra_args or [])
    if prof == "official":
        return launch_official(resume_args, home)
    if storage != "official":
        # Legacy isolated session: automatically pass --isolated so Codex locates it under profiles/<name>
        return launch_profile(prof, ["--isolated"] + resume_args, home)
    return launch_profile(prof, resume_args, home)


def _delete_state_db_thread(state_db: Path, sid: str) -> None:
    if not sid or not state_db.is_file():
        return
    try:
        with sqlite3.connect(str(state_db), timeout=5) as conn:
            conn.execute("DELETE FROM threads WHERE id = ?", (sid,))
            conn.commit()
    except Exception:
        pass


def _update_state_db_name(state_db: Path, sid: str, new_name: Optional[str]) -> None:
    if not sid or not state_db.is_file():
        return
    try:
        with sqlite3.connect(str(state_db), timeout=5) as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
            if "id" in cols and "name" in cols:
                conn.execute("UPDATE threads SET name = ? WHERE id = ?", (new_name, sid))
                conn.commit()
    except Exception:
        pass


def remove_session(
    sid: str,
    codex_home: Optional[Path] = None,
    profile_filter: Optional[str] = None,
    storage_filter: Optional[str] = None,
) -> None:
    if not sid:
        raise SwitcherError("请指定要删除的会话 ID（支持短前缀），例如：codex-switcher sessions remove <会话ID>")
    home = codex_home or get_codex_home()
    row = resolve_session(
        home,
        sid,
        profile_filter=_normalize_profile_filter(profile_filter),
        storage_filter=storage_filter,
    )
    prof = str(row["profile"])
    full_sid = str(row["sid"])
    target = Path(row["path"])
    root_dir = Path(row["root"]).parent
    topic = format_topic(read_topic(target)) or "（无主题）"
    try:
        answer = input(f"会话 {full_sid}（Profile：{prof}）\n主题：{topic}\n确定删除该会话文件？[y/N] ").strip()
    except EOFError:
        answer = ""
    if answer.lower() not in ("y", "yes"):
        print("已取消。")
        return
    target.unlink()
    name_file = target.with_name(target.name + ".name")
    if name_file.exists():
        name_file.unlink()
    _delete_state_db_thread(root_dir / "state_5.sqlite", full_sid)
    try:
        remove_session_index_entry(root_dir, full_sid)
    except OSError:
        pass
    print(f"已删除会话：{full_sid}")


def rename_session(
    sid: str,
    topic: str = "",
    codex_home: Optional[Path] = None,
    profile_filter: Optional[str] = None,
    storage_filter: Optional[str] = None,
) -> None:
    if not sid:
        raise SwitcherError("请指定会话 ID（支持短前缀），例如：codex-switcher sessions rename <会话ID> 新主题")
    home = codex_home or get_codex_home()
    row = resolve_session(
        home,
        sid,
        profile_filter=_normalize_profile_filter(profile_filter),
        storage_filter=storage_filter,
    )
    prof = str(row["profile"])
    full_sid = str(row["sid"])
    target = Path(row["path"])
    root_dir = Path(row["root"]).parent
    name_file = target.with_name(target.name + ".name")
    known_prefixes = sorted(set(["official", prof] + list_profiles(home)), key=len, reverse=True)
    if topic:
        clean = " ".join(topic.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())
        if not clean:
            raise SwitcherError("主题不能为空。")
        write_text_atomic(name_file, clean + "\n", mode=0o600)
        display_name, _ = compute_tagged_name(clean, prof, known_prefixes, strip=False)
        final_display = display_name or clean
        _update_state_db_name(root_dir / "state_5.sqlite", full_sid, final_display)
        try:
            _sync_session_index(root_dir, {full_sid: final_display})
        except OSError:
            pass
        print(f"已将会话 {full_sid} 重命名为：{clean}（Codex 侧边栏：{final_display}）")
    else:
        if name_file.exists():
            name_file.unlink()
        fallback_topic = format_topic(read_topic(target))
        if fallback_topic:
            display_name, _ = compute_tagged_name(fallback_topic, prof, known_prefixes, strip=False)
            final_display = display_name or fallback_topic
            _update_state_db_name(root_dir / "state_5.sqlite", full_sid, final_display)
            try:
                _sync_session_index(root_dir, {full_sid: final_display})
            except OSError:
                pass
        else:
            _update_state_db_name(root_dir / "state_5.sqlite", full_sid, None)
            try:
                remove_session_index_entry(root_dir, full_sid)
            except OSError:
                pass
        print(f"已清除会话 {full_sid} 的自定义名称。")


def transfer_session(
    mode: str,
    sid: str,
    dest: str,
    codex_home: Optional[Path] = None,
    quiet: bool = False,
    profile_filter: Optional[str] = None,
    storage_filter: Optional[str] = None,
) -> None:
    if not sid or not dest:
        raise SwitcherError(f"用法：codex-switcher sessions {mode} <会话ID> <目标profile> [--profile <源profile>]")
    validate_name(dest, "目标 profile 名称")
    home = codex_home or get_codex_home()
    row = resolve_session(
        home,
        sid,
        profile_filter=_normalize_profile_filter(profile_filter),
        storage_filter=storage_filter,
    )
    src_prof = str(row.get("storage_profile", row["profile"]))
    src_root = Path(row["root"])
    src_path = Path(row["path"])
    full_sid = str(row["sid"])

    if is_official_alias(dest):
        dst_prof = "official"
        dst_root = home / "sessions"
        target_provider = "openai"
    else:
        reject_reserved_name(dest)
        dest_file = get_profile_config_path(home, dest)
        if not dest_file.is_file():
            raise SwitcherError(f"不存在目标 profile：{dest}")
        dst_home = prepare_profile_home(home, dest)
        dst_prof = dest
        dst_root = dst_home / "sessions"
        target_provider = get_toml_string(dest_file, "model_provider") or dest

    if src_prof == dst_prof:
        raise SwitcherError(f"会话 {full_sid} 已经在 {dst_prof} 中。")

    rel = os.path.relpath(str(src_path), str(src_root))
    dst_path = dst_root / rel
    dst_path.parent.mkdir(parents=True, exist_ok=True)

    rewritten = False
    out_lines: List[str] = []
    with src_path.open(encoding="utf-8", errors="replace") as fin:
        for line in fin:
            if not rewritten:
                try:
                    d = json.loads(line)
                    if isinstance(d, dict) and d.get("type") == "session_meta" and isinstance(d.get("payload"), dict):
                        d["payload"]["model_provider"] = target_provider
                        out_lines.append(json.dumps(d, ensure_ascii=False) + "\n")
                        rewritten = True
                        continue
                except Exception:
                    pass
            out_lines.append(line)

    write_text_atomic(dst_path, "".join(out_lines), mode=0o600)

    state_db = dst_root.parent / "state_5.sqlite"
    if state_db.is_file():
        try:
            with sqlite3.connect(str(state_db), timeout=3) as conn:
                conn.execute(
                    "UPDATE threads SET model_provider = ? WHERE id = ?",
                    (target_provider, full_sid),
                )
                conn.commit()
        except Exception:
            pass

    src_name = src_path.with_name(src_path.name + ".name")
    dst_name = dst_path.with_name(dst_path.name + ".name")
    if src_name.is_file():
        shutil.copy2(str(src_name), str(dst_name))
        if os.name != "nt":
            os.chmod(dst_name, 0o600)

    if mode == "move":
        src_path.unlink()
        if src_name.is_file():
            src_name.unlink()
        verb = "移动"
    else:
        verb = "复制"

    if not quiet:
        print(f"已将会话 {full_sid} 从 {src_prof} {verb}到 {dst_prof}（model_provider={target_provider}）。")
        print(f"恢复方式：codex-switcher sessions resume {full_sid[:8]}")
