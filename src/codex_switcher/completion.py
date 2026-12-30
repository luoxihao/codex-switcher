"""Dynamic shell completion candidates and script printing."""

from pathlib import Path
from typing import List, Optional

from .errors import SwitcherError
from .help_text import HELP_TOPICS
from .paths import get_codex_home, get_completion_search_dirs
from .profiles import list_profile_models, list_profiles
from .sessions import session_completions

TOP_LEVEL_COMMANDS = (
    "agent",
    "task",
    "workflow",
    "skill",
    "list",
    "create",
    "edit",
    "delete",
    "remove",
    "rm",
    "sync-models",
    "sessions",
    "model",
    "doctor",
    "daemon",
    "import",
    "stats",
    "test",
    "show",
    "vscode",
    "official",
    "default",
    "reset",
    "restore",
    "last",
    "help",
    "version",
    "completion",
    "-h",
    "--help",
    "-V",
    "--version",
)


def completion_candidates(words: List[str], codex_home: Optional[Path] = None) -> List[str]:
    home = codex_home or get_codex_home()
    if len(words) <= 1:
        return list(TOP_LEVEL_COMMANDS) + list_profiles(home)

    first = words[0]
    if first in ("create", "official", "default", "reset", "restore", "last", "version", "__complete"):
        return []
    if first == "help":
        if len(words) == 2:
            return list(HELP_TOPICS)
        if len(words) == 3 and words[1] == "sessions":
            return ["show", "resume", "tag", "merge", "organize", "copy", "move", "rename", "remove", "rm"]
        if len(words) == 3 and words[1] == "import":
            return ["cc-switch"]
        return []
    if first in ("agent", "workflow", "task"):
        if len(words) == 2:
            if first == "task":
                return "run list status logs report stats stop cancel retry resume diff apply clean".split()
            return "list add edit test remove path".split() + (["setup"] if first == "agent" else [])
        if words[-2] == "--profile":
            return ["official"] + list_profiles(home)
        return []
    if first == "skill":
        if len(words) == 2:
            return ["install", "uninstall", "path", "show"]
        if words[-2] == "--target":
            return ["codex", "claude", "agents", "all"]
        return ["--target", "--dir"]
    if first == "list":
        return ["--json"] if len(words) == 2 else []
    if first == "edit":
        return list_profiles(home) if len(words) == 2 else []
    if first == "doctor":
        if len(words) == 2:
            return ["--fix", "--json"] + list_profiles(home)
        if len(words) in (3, 4):
            return ["--fix", "--json"]
        return []
    if first == "daemon":
        if len(words) == 2:
            return ["status", "stop", "--json"]
        if len(words) == 3 and words[1] in ("status", "stop"):
            return ["official", "--json"] + list_profiles(home)
        if len(words) == 4 and words[1] in ("status", "stop"):
            return ["--json"]
        return []
    if first == "import":
        if len(words) == 2:
            return ["cc-switch"]
        if words[1] == "cc-switch":
            return ["--db", "--probe", "--apply", "--json"]
        return []
    if first == "show":
        if len(words) == 2:
            return list_profiles(home)
        if len(words) == 3:
            return ["--json"]
        return []
    if first == "stats":
        return ["--json"] if len(words) == 2 else []
    if first == "sync-models":
        return ["--all"] + list_profiles(home) if len(words) == 2 else []
    if first == "model":
        if len(words) == 2:
            return list_profiles(home)
        if len(words) == 3:
            try:
                return list_profile_models(words[1], home)
            except SwitcherError:
                return []
        return []
    if first == "test":
        if len(words) == 2:
            return ["--all-models", "--fix", "--json"] + list_profiles(home)
        if len(words) in (3, 4):
            return ["--all-models", "--fix", "--json"]
        return []
    if first == "vscode":
        if len(words) == 2:
            return ["official"] + list_profiles(home)
        if len(words) == 3:
            return ["--isolated"]
        return []
    if first in ("delete", "remove", "rm"):
        if len(words) == 2:
            return ["--yes", "--purge"] + list_profiles(home)
        if len(words) in (3, 4):
            return ["--yes", "--purge"]
        return []
    if first == "sessions":
        if len(words) == 2:
            return ["show", "resume", "tag", "merge", "remove", "rm", "rename", "copy", "move", "organize", "--profile", "--search", "--json"]
        if len(words) == 3:
            if words[1] == "show":
                return ["--profile", "--shared", "--isolated", "--limit", "--json"] + session_completions(home)
            if words[1] == "resume":
                return ["--last", "--profile", "--shared", "--isolated"] + session_completions(home)
            if words[1] == "tag":
                return ["--apply", "--strip", "--json"]
            if words[1] in ("merge", "organize"):
                return ["--apply", "--json"]
            if words[1] in ("remove", "rm", "rename", "copy", "move"):
                return ["--profile", "--shared", "--isolated"] + session_completions(home)
            if words[1] in ("--profile", "-p"):
                return ["official"] + list_profiles(home)
        if len(words) == 4:
            if words[1] in ("copy", "move"):
                return ["official"] + list_profiles(home)
            if words[1] in ("resume", "show") and words[2] in ("--profile", "-p"):
                return ["official"] + list_profiles(home)
            if words[1] == "tag":
                return ["--apply", "--strip", "--json"]
            if words[1] in ("merge", "organize"):
                return ["--apply", "--json"]
        return []
    if first == "completion":
        return ["bash", "zsh", "fish", "powershell"] if len(words) == 2 else []
    if len(words) == 2 and first in list_profiles(home):
        return ["--isolated", "--shared"]
    return []


def print_completion_script(shell: str) -> str:
    names = {
        "bash": "codex-switcher.bash",
        "zsh": "_codex-switcher.zsh",
        "fish": "codex-switcher.fish",
        "powershell": "codex-switcher-completion.ps1",
    }
    filename = names.get(shell)
    if not filename:
        raise SwitcherError("请指定 shell：bash、zsh、fish 或 powershell。")
    for directory in get_completion_search_dirs():
        cand = directory / filename
        if cand.is_file():
            return cand.read_text(encoding="utf-8")
    raise SwitcherError(f"找不到 {filename}；请从源码目录运行，或重新执行安装脚本安装补全文件。")
