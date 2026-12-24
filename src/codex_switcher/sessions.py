"""Unified cross-profile session discovery, transfer, rename, removal, and stats."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
from typing import Dict, List, Optional, Tuple

from .errors import SwitcherError, write_text_atomic
from .homes import prepare_profile_home
from .paths import get_codex_home, get_profile_config_path, safe_write_stdout
from .profiles import is_official_alias, list_profiles, reject_reserved_name, validate_name
from .toml_edit import get_toml_string

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_FOLDER_DATE_RE = re.compile(r"[\\/]sessions[\\/](\d{4})[\\/](\d{2})[\\/](\d{2})[\\/]")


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
                if isinstance(d, dict) and d.get("type") == "event_msg":
                    pl = d.get("payload") or {}
                    msg = pl.get("message") if isinstance(pl, dict) else None
                    if isinstance(pl, dict) and pl.get("type") == "user_message" and isinstance(msg, str) and msg.strip():
                        return msg.strip()
    except OSError:
        pass
    return ""


def scan_sessions(codex_home: Path, profile_filter: Optional[str] = None) -> List[Dict]:
    rows: List[Dict] = []
    for prof, sdir in session_roots(codex_home):
        if profile_filter and prof != profile_filter:
            continue
        if not sdir.is_dir():
            continue
        for p in sorted(sdir.rglob("*.jsonl")):
            ts = sid = cwd = provider = None
            topic: Optional[str] = None
            name_file = p.with_name(p.name + ".name")
            if name_file.is_file():
                try:
                    with name_file.open(encoding="utf-8", errors="replace") as nf:
                        topic = nf.readline().strip() or None
                except OSError:
                    pass
            try:
                with p.open(encoding="utf-8", errors="replace") as f:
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
                        elif topic is None and d.get("type") == "event_msg":
                            pl = d.get("payload") or {}
                            if isinstance(pl, dict) and pl.get("type") == "user_message":
                                raw_msg = str(pl.get("message") or "").strip()
                                topic = raw_msg or None
                        if sid and ts and topic is not None:
                            break
            except OSError:
                continue
            if not sid:
                stem = p.name[:-6]
                m_uuid = _UUID_RE.search(stem)
                sid = m_uuid.group(0) if m_uuid else p.name
            m_date = _FOLDER_DATE_RE.search(str(p))
            folder_date = f"{m_date.group(1)}-{m_date.group(2)}-{m_date.group(3)}" if m_date else ""
            try:
                st = p.stat()
                size = st.st_size
                mtime = st.st_mtime
            except OSError:
                size = 0
                mtime = 0.0
            rows.append(
                {
                    "profile": prof,
                    "root": sdir,
                    "path": p,
                    "sort_ts": ts or folder_date,
                    "ts": ts or "",
                    "sid": str(sid),
                    "provider": str(provider or ""),
                    "cwd": str(cwd or ""),
                    "size": size,
                    "mtime": mtime,
                    "topic": format_topic(topic or ""),
                }
            )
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
    """Build unambiguous mapping from model_provider -> profile name."""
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

    # Group by session ID to find duplicates first.
    by_sid: Dict[str, List[Dict]] = {}
    for r in rows:
        by_sid.setdefault(r["sid"], []).append(r)

    dedup_actions: List[Dict] = []
    surviving_paths = set()
    for sid, items in sorted(by_sid.items()):
        if len(items) == 1:
            surviving_paths.add(items[0]["path"])
            continue
        # Keep largest file; tie-break by newest mtime, then prefer non-official profile when provider matches.
        ranked = sorted(
            items,
            key=lambda r: (
                r["size"],
                r["mtime"],
                1 if r["profile"] != "official" else 0,
            ),
            reverse=True,
        )
        keeper = ranked[0]
        surviving_paths.add(keeper["path"])
        for dup in ranked[1:]:
            dedup_actions.append(
                {
                    "sid": sid,
                    "remove_profile": dup["profile"],
                    "remove_path": str(dup["path"]),
                    "remove_size": dup["size"],
                    "keep_profile": keeper["profile"],
                    "keep_path": str(keeper["path"]),
                    "keep_size": keeper["size"],
                    "topic": keeper["topic"],
                }
            )

    move_actions: List[Dict] = []
    for r in sorted(rows, key=lambda x: x["sort_ts"]):
        if r["path"] not in surviving_paths:
            continue
        if r["profile"] != "official":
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
    """Preview (default) or apply session deduplication and provider-based migration."""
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
                print(
                    f"  [归位] {m['sid']}  official ({m['provider']}) -> {m['to_profile']}"
                    f"  {m['topic']}"
                )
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
        src_path = Path(m["path"])
        if not src_path.is_file():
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


def remove_session(sid: str, codex_home: Optional[Path] = None) -> None:
    if not sid:
        raise SwitcherError("请指定要删除的会话 ID，例如：codex-switcher sessions remove <会话ID>")
    home = codex_home or get_codex_home()
    hit = find_session(home, sid)
    if not hit:
        raise SwitcherError(f"未找到会话：{sid}")
    prof, _, target = hit
    topic = format_topic(read_topic(target)) or "（无主题）"
    try:
        answer = input(f"会话 {sid}（Profile：{prof}）\n主题：{topic}\n确定删除该会话文件？[y/N] ").strip()
    except EOFError:
        answer = ""
    if answer.lower() not in ("y", "yes"):
        print("已取消。")
        return
    target.unlink()
    name_file = target.with_name(target.name + ".name")
    if name_file.exists():
        name_file.unlink()
    print(f"已删除会话：{sid}")


def rename_session(sid: str, topic: str = "", codex_home: Optional[Path] = None) -> None:
    if not sid:
        raise SwitcherError("请指定会话 ID，例如：codex-switcher sessions rename <会话ID> 新主题")
    home = codex_home or get_codex_home()
    hit = find_session(home, sid)
    if not hit:
        raise SwitcherError(f"未找到会话：{sid}")
    target = hit[2]
    name_file = target.with_name(target.name + ".name")
    if topic:
        clean = " ".join(topic.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())
        if not clean:
            raise SwitcherError("主题不能为空。")
        write_text_atomic(name_file, clean + "\n", mode=0o600)
        print(f"已将会话 {sid} 重命名为：{clean}")
    else:
        if name_file.exists():
            name_file.unlink()
        print(f"已清除会话 {sid} 的自定义名称。")


def transfer_session(
    mode: str,
    sid: str,
    dest: str,
    codex_home: Optional[Path] = None,
    quiet: bool = False,
) -> None:
    if not sid or not dest:
        raise SwitcherError(f"用法：codex-switcher sessions {mode} <会话ID> <目标profile>")
    validate_name(dest, "目标 profile 名称")
    home = codex_home or get_codex_home()
    hit = find_session(home, sid)
    if not hit:
        raise SwitcherError(f"未找到会话：{sid}")
    src_prof, src_root, src_path = hit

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
        raise SwitcherError(f"会话 {sid} 已经在 {dst_prof} 中。")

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

    # If the target profile already indexed this thread in state_5.sqlite with an old provider
    # (e.g. lowercase "openai"), update it so resume routes to the target provider.
    state_db = dst_root.parent / "state_5.sqlite"
    if state_db.is_file():
        try:
            import sqlite3

            with sqlite3.connect(str(state_db), timeout=3) as conn:
                conn.execute(
                    "UPDATE threads SET model_provider = ? WHERE id = ?",
                    (target_provider, sid),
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
        print(f"已将会话 {sid} 从 {src_prof} {verb}到 {dst_prof}（model_provider={target_provider}）。")
        print(f"恢复方式：codex-switcher {dst_prof} resume {sid}")
