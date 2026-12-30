"""Install, inspect, and uninstall the bundled codex-switcher Agent Skill."""

import argparse
from pathlib import Path
from typing import List, Optional

from .errors import SwitcherError, write_text_atomic
from .paths import get_codex_home

SKILL_NAME = "codex-switcher"
SKILL_FILES = (
    ("SKILL.md", 0o644),
    ("scripts/csw_call.py", 0o755),
)


def bundled_skill_dir() -> Path:
    candidates = [
        Path(__file__).resolve().parent / "skills" / SKILL_NAME,
        Path("/usr/share/codex-switcher/skills") / SKILL_NAME,
        Path("/usr/local/share/codex-switcher/skills") / SKILL_NAME,
    ]
    for path in candidates:
        if (path / "SKILL.md").is_file():
            return path
    raise SwitcherError("未找到内置 Skill 文件，请重新安装 codex-switcher。")


def bundled_skill_path() -> Path:
    return bundled_skill_dir() / "SKILL.md"


def target_dirs(
    target: str = "codex",
    custom_dir: Optional[str] = None,
    codex_home: Optional[Path] = None,
) -> List[Path]:
    if custom_dir:
        base = Path(custom_dir).expanduser().resolve()
        return [base if base.name == SKILL_NAME else base / SKILL_NAME]

    home = (codex_home or get_codex_home()).resolve()
    user_home = Path.home().resolve()
    mapping = {
        "codex": [home / "skills" / SKILL_NAME],
        "claude": [user_home / ".claude" / "skills" / SKILL_NAME],
        "agents": [user_home / ".agents" / "skills" / SKILL_NAME],
    }
    if target == "all":
        seen = set()
        result: List[Path] = []
        for key in ("codex", "claude", "agents"):
            for d in mapping[key]:
                if d not in seen:
                    seen.add(d)
                    result.append(d)
        return result
    if target not in mapping:
        raise SwitcherError(f"不支持的目标：{target}（可选：codex、claude、agents、all）")
    return mapping[target]


def install_skill(
    target: str = "codex",
    custom_dir: Optional[str] = None,
    codex_home: Optional[Path] = None,
) -> List[Path]:
    src_dir = bundled_skill_dir()
    installed: List[Path] = []
    for dest_dir in target_dirs(target=target, custom_dir=custom_dir, codex_home=codex_home):
        for rel_path, mode in SKILL_FILES:
            src_file = src_dir / rel_path
            if not src_file.is_file():
                continue
            dest_file = dest_dir / rel_path
            write_text_atomic(dest_file, src_file.read_text(encoding="utf-8"), mode=mode)
            if rel_path == "SKILL.md":
                installed.append(dest_file)
    return installed


def uninstall_skill(
    target: str = "codex",
    custom_dir: Optional[str] = None,
    codex_home: Optional[Path] = None,
) -> List[Path]:
    removed: List[Path] = []
    for dest_dir in target_dirs(target=target, custom_dir=custom_dir, codex_home=codex_home):
        for rel_path, _ in SKILL_FILES:
            dest_file = dest_dir / rel_path
            if dest_file.is_file() or dest_file.is_symlink():
                dest_file.unlink()
                if rel_path == "SKILL.md":
                    removed.append(dest_file)
        scripts_dir = dest_dir / "scripts"
        try:
            scripts_dir.rmdir()
        except OSError:
            pass
        try:
            dest_dir.rmdir()
        except OSError:
            pass
    return removed


def dispatch(args: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="csw skill")
    parser.add_argument("action", choices=["install", "uninstall", "path", "show"])
    parser.add_argument(
        "--target",
        choices=["codex", "claude", "agents", "all"],
        default="codex",
        help="安装目标目录（默认 codex，即 ~/.codex/skills/codex-switcher）",
    )
    parser.add_argument("--dir", dest="custom_dir", help="自定义 skills 目录路径")
    opts = parser.parse_args(args)

    if opts.action == "show":
        print(bundled_skill_path().read_text(encoding="utf-8"), end="")
        return 0
    if opts.action == "path":
        src = bundled_skill_path()
        print(f"bundled: {src}")
        for dest_dir in target_dirs(target=opts.target, custom_dir=opts.custom_dir):
            dest_file = dest_dir / "SKILL.md"
            status = "installed" if dest_file.is_file() else "not installed"
            print(f"target:  {dest_file} ({status})")
        return 0
    if opts.action == "install":
        for path in install_skill(target=opts.target, custom_dir=opts.custom_dir):
            print(f"已安装 Skill：{path}")
        return 0
    removed = uninstall_skill(target=opts.target, custom_dir=opts.custom_dir)
    if not removed:
        print("未找到已安装的 codex-switcher Skill。")
        return 0
    for path in removed:
        print(f"已移除 Skill：{path}")
    return 0
