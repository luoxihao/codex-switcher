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
from .profiles import is_official_alias, reject_reserved_name, validate_name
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
                size = p.stat().st_size
            except OSError:
                size = 0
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
                    "topic": format_topic(topic or ""),
                }
            )
    return rows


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


def list_sessions_output(profile_filter: Optional[str] = None, codex_home: Optional[Path] = None) -> None:
    home = codex_home or get_codex_home()
    rows = scan_sessions(home, profile_filter)
    if not rows:
        if profile_filter:
            print(f"没有找到 profile '{profile_filter}' 的会话。")
        else:
            print(f"没有找到会话：{home / 'sessions'} 不存在或为空")
        return
    rows.sort(key=lambda r: r["sort_ts"])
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


def print_stats(codex_home: Optional[Path] = None) -> None:
    home = codex_home or get_codex_home()
    rows = scan_sessions(home)
    if not rows:
        print(f"没有找到会话：{home / 'sessions'} 不存在或为空")
        return
    total_size = sum(r["size"] for r in rows)
    print(f"会话统计：{len(rows)} 个会话，{total_size / 1024 / 1024:.1f} MB")

    def print_group(title: str, key: str) -> None:
        groups: Dict[str, Dict] = {}
        for r in rows:
            val = r[key] or "未知"
            item = groups.setdefault(val, {"count": 0, "size": 0, "first": "", "last": ""})
            item["count"] += 1
            item["size"] += r["size"]
            d = _local_date(r["ts"])
            if d:
                if not item["first"] or d < item["first"]:
                    item["first"] = d
                if d > item["last"]:
                    item["last"] = d
        print(title)
        for name in sorted(groups, key=lambda k: -groups[k]["count"]):
            item = groups[name]
            span = f"{item['first']} ~ {item['last']}" if item["first"] else ""
            print(f"  {name:<16} {item['count']:3d} 个会话 {item['size'] / 1024 / 1024:8.1f} MB  {span}")

    print_group("按 Profile：", "profile")
    print_group("按 Provider：", "provider")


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


def transfer_session(mode: str, sid: str, dest: str, codex_home: Optional[Path] = None) -> None:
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

    print(f"已将会话 {sid} 从 {src_prof} {verb}到 {dst_prof}（model_provider={target_provider}）。")
    print(f"恢复方式：codex-switcher {dst_prof} resume {sid}")
