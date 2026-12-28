"""Cross-platform inspection and stopping of per-profile Codex app-server daemons."""

import csv
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional

from .errors import SwitcherError
from .paths import get_codex_home, get_profile_home, is_windows

_PID_FILES = ("daemon.pid", "daemon-updater.pid")


def _windows_tasklist_has_pid(stdout: str, pid: int) -> bool:
    """Parse `tasklist /FO CSV /NH` output and match PID column exactly."""
    target = str(pid)
    for row in csv.reader(stdout.splitlines()):
        if len(row) >= 2 and row[1].strip() == target:
            return True
    return False


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if is_windows():
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            return _windows_tasklist_has_pid(res.stdout, pid)
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def read_daemon_entries(p_home: Path) -> List[Dict[str, object]]:
    """Read daemon PID records for a single profile home."""
    daemon_dir = p_home / "app-server-daemon"
    if not daemon_dir.is_dir():
        return []
    entries: List[Dict[str, object]] = []
    for fname in _PID_FILES:
        pf = daemon_dir / fname
        if not pf.is_file():
            continue
        try:
            pid = int(json.loads(pf.read_text(encoding="utf-8")).get("pid", 0))
        except Exception:
            pid = 0
        entries.append(
            {
                "file": str(pf),
                "name": fname,
                "pid": pid,
                "alive": _is_pid_alive(pid),
            }
        )
    return entries


def find_running_daemon_pids(p_home: Path) -> List[int]:
    """Return live PIDs from `<profile_home>/app-server-daemon/*.pid` (if any)."""
    return [int(e["pid"]) for e in read_daemon_entries(p_home) if e["alive"] and int(e["pid"]) > 0]


def stop_profile_daemon(p_home: Path, timeout: float = 3.0) -> Dict[str, List[int]]:
    """Stop live app-server daemon processes for a profile and clean stale PID files."""
    stopped: List[int] = []
    cleaned_files = 0
    failed: List[int] = []
    entries = read_daemon_entries(p_home)
    live_pids = [int(e["pid"]) for e in entries if e["alive"] and int(e["pid"]) > 0]

    for pid in live_pids:
        try:
            if is_windows():
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
            else:
                os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError:
            failed.append(pid)

    if live_pids and not is_windows():
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not any(_is_pid_alive(pid) for pid in live_pids):
                break
            time.sleep(0.1)

    for entry in entries:
        pid = int(entry["pid"])
        alive_now = _is_pid_alive(pid) if pid > 0 else False
        if pid in live_pids and not alive_now:
            stopped.append(pid)
        elif pid in live_pids and alive_now and pid not in failed:
            failed.append(pid)
        if not alive_now:
            try:
                Path(str(entry["file"])).unlink()
                cleaned_files += 1
            except OSError:
                pass

    return {"stopped": stopped, "failed": failed, "cleaned": [cleaned_files]}


def _target_homes(codex_home: Path, target: str) -> List[tuple]:
    from .profiles import is_official_alias, list_profiles, reject_reserved_name, validate_name

    if target:
        validate_name(target)
        if is_official_alias(target):
            return [("official", codex_home)]
        reject_reserved_name(target)
        return [(target, get_profile_home(codex_home, target))]

    targets = [("official", codex_home)]
    for name in list_profiles(codex_home):
        p_home = get_profile_home(codex_home, name)
        if p_home.is_dir():
            targets.append((name, p_home))
    return targets


def run_daemon_command(args: List[str], codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    as_json = False
    positional: List[str] = []
    for arg in args:
        if arg == "--json":
            as_json = True
        elif arg.startswith("-"):
            raise SwitcherError(f"daemon 不支持参数：{arg}（用法：codex-switcher daemon <status|stop> [profile] [--json]）")
        else:
            positional.append(arg)

    if not positional:
        action = "status"
        target = ""
    elif positional[0] in ("status", "stop"):
        action = positional[0]
        target = positional[1] if len(positional) > 1 else ""
        if len(positional) > 2:
            raise SwitcherError("daemon 最多指定一个 profile 名称。")
    else:
        raise SwitcherError(f"daemon 不支持子命令 '{positional[0]}'（可选：status, stop）。")

    targets = _target_homes(home, target)
    if action == "status":
        rows = []
        for name, p_home in targets:
            entries = read_daemon_entries(p_home)
            if not entries and not target:
                continue
            rows.append(
                {
                    "profile": name,
                    "home": str(p_home),
                    "running_pids": [int(e["pid"]) for e in entries if e["alive"]],
                    "stale_pids": [int(e["pid"]) for e in entries if not e["alive"] and int(e["pid"]) > 0],
                }
            )
        if as_json:
            print(json.dumps({"profiles": rows}, ensure_ascii=False, indent=2))
            return 0
        if not rows:
            print("当前没有运行中的或遗留的 Codex app-server 守护进程。")
            return 0
        for row in rows:
            run_s = ", ".join(str(p) for p in row["running_pids"]) or "无"
            stale_s = ", ".join(str(p) for p in row["stale_pids"]) or "无"
            print(f"{row['profile']:<16} 运行中 PID: {run_s:<12} 过期 PID: {stale_s}")
        return 0

    # action == "stop"
    results = []
    had_fail = False
    for name, p_home in targets:
        entries = read_daemon_entries(p_home)
        if not entries and not target:
            continue
        res = stop_profile_daemon(p_home)
        if res["failed"]:
            had_fail = True
        results.append(
            {
                "profile": name,
                "stopped_pids": res["stopped"],
                "failed_pids": res["failed"],
                "cleaned_pid_files": res["cleaned"][0],
            }
        )
    if as_json:
        print(json.dumps({"ok": not had_fail, "results": results}, ensure_ascii=False, indent=2))
        return 1 if had_fail else 0
    if not results:
        print("没有需要停止或清理的 Codex app-server 守护进程。")
        return 0
    for item in results:
        print(
            f"{item['profile']}: 已停止 {len(item['stopped_pids'])} 个"
            f"（清理过期 PID 文件 {item['cleaned_pid_files']} 个）"
        )
        if item["failed_pids"]:
            print(f"  [警告] 未能停止 PID：{item['failed_pids']}")
    return 1 if had_fail else 0
