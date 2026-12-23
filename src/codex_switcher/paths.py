"""Filesystem paths, binary discovery, and cross-platform link helpers."""

import os
from pathlib import Path
import shutil
import subprocess
from typing import Optional

from .errors import SwitcherError


def is_windows() -> bool:
    return os.name == "nt"


def get_codex_home() -> Path:
    override = os.environ.get("CODEX_SWITCHER_CODEX_HOME", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".codex"


def get_profile_home(codex_home: Path, name: str) -> Path:
    return codex_home / "profiles" / name


def get_profile_config_path(codex_home: Path, name: str) -> Path:
    return codex_home / f"{name}.config.toml"


def get_proxy_config_path() -> Path:
    if is_windows():
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "codex-switcher" / "proxy"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "codex-switcher" / "proxy"


def get_completion_search_dirs() -> list:
    here = Path(__file__).resolve().parent
    repo_root = here.parents[1] if len(here.parents) > 1 else here
    dirs = [
        here.parent / "completions",
        here.parents[1] / "completions" if len(here.parents) > 1 else here,
        repo_root / "platforms" / "unix" / "completions",
        repo_root / "platforms" / "windows" / "completions",
        Path.home() / ".local" / "share" / "codex-switcher" / "completions",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        dirs.append(Path(local_app_data) / "codex-switcher" / "completions")
    return dirs


def find_codex() -> str:
    override = os.environ.get("CODEX_SWITCHER_CODEX_BIN", "").strip()
    if override and os.path.isfile(override) and (is_windows() or os.access(override, os.X_OK)):
        return override

    found = shutil.which("codex")
    if found:
        return found

    home = Path.home()
    candidates = []
    if is_windows():
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        app_data = os.environ.get("APPDATA", "")
        if local_app_data:
            candidates.append(Path(local_app_data) / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe")
        if app_data:
            candidates.append(Path(app_data) / "npm" / "codex.cmd")
        candidates.append(home / ".codex" / "packages" / "standalone" / "current" / "bin" / "codex.exe")
        for root in (home / ".vscode", home / ".vscode-insiders"):
            if root.is_dir():
                for ext in sorted(root.glob("extensions/openai.chatgpt-*")):
                    for arch in ("windows-x86_64", "windows-aarch64", "windows-arm64"):
                        candidates.append(ext / "bin" / arch / "codex.exe")
    else:
        ext_root = home / ".vscode" / "extensions"
        if ext_root.is_dir():
            candidates.extend(sorted(ext_root.glob("openai.chatgpt-*/bin/*/codex")))
            candidates.extend(sorted(ext_root.glob("openai.chatgpt-*/codex")))

    for cand in candidates:
        if cand.is_file() and (is_windows() or os.access(str(cand), os.X_OK)):
            return str(cand)

    raise SwitcherError("找不到 Codex CLI。请先安装 Codex，或设置 CODEX_SWITCHER_CODEX_BIN。")


def find_vscode() -> str:
    override = os.environ.get("CODEX_SWITCHER_VSCODE_BIN", "").strip()
    if override and os.path.isfile(override) and (is_windows() or os.access(override, os.X_OK)):
        return override

    for cmd in ("code", "code-insiders"):
        found = shutil.which(cmd)
        if found:
            return found

    home = Path.home()
    candidates = []
    if is_windows():
        pf = os.environ.get("ProgramFiles", "")
        pf86 = os.environ.get("ProgramFiles(x86)", "")
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        for base in (pf, local_app_data + r"\Programs" if local_app_data else "", pf86):
            if base:
                candidates.append(Path(base) / "Microsoft VS Code" / "bin" / "code.cmd")
                candidates.append(Path(base) / "Microsoft VS Code Insiders" / "bin" / "code-insiders.cmd")
    else:
        candidates.extend(
            [
                Path("/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"),
                home / "Applications" / "Visual Studio Code.app" / "Contents" / "Resources" / "app" / "bin" / "code",
                Path("/Applications/Visual Studio Code - Insiders.app/Contents/Resources/app/bin/code"),
            ]
        )

    for cand in candidates:
        if cand.is_file() and (is_windows() or os.access(str(cand), os.X_OK)):
            return str(cand)

    raise SwitcherError("找不到 VS Code 命令。请安装 code 命令，或设置 CODEX_SWITCHER_VSCODE_BIN。")


def link_shared_asset(src: Path, dst: Path) -> None:
    """Link a shared file or directory into an isolated profile CODEX_HOME.

    POSIX uses symlinks (updating stale links and replacing empty placeholder dirs).
    Windows uses directory junctions for folders and hard links for files, falling
    back to copy for files when hard linking is not supported.
    """
    if not src.exists():
        return

    if is_windows():
        _link_windows(src, dst)
        return

    if dst.is_symlink():
        try:
            dst.unlink()
        except OSError:
            pass
        os.symlink(str(src), str(dst))
        return

    if not dst.exists():
        os.symlink(str(src), str(dst))
        return

    if dst.is_dir():
        try:
            if not any(dst.iterdir()):
                dst.rmdir()
                os.symlink(str(src), str(dst))
        except OSError:
            pass


def _link_windows(src: Path, dst: Path) -> None:
    is_dir = src.is_dir()
    if dst.exists() or dst.is_symlink():
        try:
            st = os.lstat(str(dst))
            if getattr(st, "st_file_attributes", 0) & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
                return
        except OSError:
            return
        if is_dir and dst.is_dir():
            try:
                if not any(dst.iterdir()):
                    dst.rmdir()
                else:
                    return
            except OSError:
                return
        else:
            return

    if is_dir:
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.link(str(src), str(dst))
        except OSError:
            shutil.copy2(str(src), str(dst))


def safe_write_stdout(text: str) -> None:
    import sys

    try:
        sys.stdout.write(text)
    except BrokenPipeError:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass


def bundled_deepseek_catalog() -> Optional[Path]:
    cand = Path("/usr/share/codex-switcher/assets/deepseek-models.json")
    if cand.is_file():
        return cand
    return None
