"""Process launching for Codex CLI (official / isolated / shared) and VS Code."""

import os
from pathlib import Path
import signal
import subprocess
from typing import Callable, Dict, List, Optional

from .catalog import sync_models
from .errors import SwitcherError, write_text_atomic
from .homes import prepare_profile_home
from .paths import find_codex, find_vscode, get_codex_home, get_profile_config_path, get_proxy_config_path, is_windows
from .profiles import get_catalog_name, is_official_alias, list_profiles, reject_reserved_name, validate_name
from .session_tagger import tag_sessions
from .shared_config import build_shared_cli_overrides, set_shared_active_profile, sync_shared_config
from .toml_edit import get_toml_string

_PROVIDER_ENV_VARS = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "OPENAI_BASE_URL",
    "OPENAI_API_KEY",
)

_OFFICIAL_CLEAR_ENV_VARS = (
    "CODEX_SWITCHER_HOME",
    "CODEX_SWITCHER_CODEX_BIN",
    "CODEX_SWITCHER_VSCODE_BIN",
    "CODEX_SWITCHER_EDITOR",
)

_EXISTING_PROXY_ENV_VARS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "ALL_PROXY",
    "all_proxy",
)


def _clear_provider_env(env: Dict[str, str]) -> None:
    for var in _PROVIDER_ENV_VARS:
        env.pop(var, None)


def _apply_official_proxy(env: Dict[str, str]) -> None:
    proxy_url = env.get("CODEX_SWITCHER_PROXY", "").strip()
    if not proxy_url:
        if any(env.get(k) for k in _EXISTING_PROXY_ENV_VARS):
            return
        proxy_file = get_proxy_config_path()
        if not proxy_file.is_file():
            return
        try:
            with proxy_file.open(encoding="utf-8", errors="replace") as f:
                proxy_url = f.readline().strip()
        except OSError:
            return
    if not proxy_url:
        return
    if not proxy_url.startswith(("http://", "https://")):
        raise SwitcherError("代理地址需以 http:// 或 https:// 开头。")
    env["HTTP_PROXY"] = proxy_url
    env["HTTPS_PROXY"] = proxy_url


def _exec_or_run(
    cmd: List[str],
    env: Dict[str, str],
    on_exit: Optional[Callable[[], None]] = None,
) -> int:
    env.pop("ELECTRON_RUN_AS_NODE", None)
    if on_exit is not None:
        prev_sigint = None
        if not is_windows():
            try:
                prev_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
            except (ValueError, OSError):
                prev_sigint = None
        try:
            res = subprocess.run(cmd, env=env, check=False)
            rc = res.returncode
        finally:
            if prev_sigint is not None:
                try:
                    signal.signal(signal.SIGINT, prev_sigint)
                except (ValueError, OSError):
                    pass
            try:
                on_exit()
            except Exception:
                pass
        return rc
    if is_windows():
        res = subprocess.run(cmd, env=env, check=False)
        return res.returncode
    os.execvpe(cmd[0], cmd, env)
    return 0  # pragma: no cover - execvpe replaces process


def _last_state_path(codex_home: Path) -> Path:
    return codex_home / "cache" / "codex-switcher-last"


def get_last_target(codex_home: Optional[Path] = None) -> str:
    """Return the last launched target ('official' or profile name), or empty string."""
    home = codex_home or get_codex_home()
    path = _last_state_path(home)
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def save_last_target(target: str, codex_home: Optional[Path] = None) -> None:
    """Persist the last launched target (best-effort, never blocks launch)."""
    home = codex_home or get_codex_home()
    try:
        write_text_atomic(_last_state_path(home), target.strip() + "\n", mode=0o600)
    except OSError:
        pass


def launch_last(extra_args: List[str], codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    last = get_last_target(home)
    if not last:
        raise SwitcherError("还没有上次启动记录；请先运行 codex-switcher <profile> 或 codex-switcher official。")
    if is_official_alias(last):
        return launch_official(extra_args, home)
    if not get_profile_config_path(home, last).is_file():
        raise SwitcherError(f"上次使用的 profile '{last}' 已不存在；请运行 codex-switcher 重新选择。")
    return launch_profile(last, extra_args, home)


def launch_official(extra_args: List[str], codex_home: Optional[Path] = None) -> int:
    home = codex_home or get_codex_home()
    codex_bin = find_codex()
    cfg_path = home / "config.toml"
    if cfg_path.is_file():
        active_prov = get_toml_string(cfg_path, "model_provider").strip()
        if active_prov and active_prov.lower() != "openai" and active_prov in set(list_profiles(home)):
            # Restore official top-level model & clear third-party catalog left by `csw vscode <profile>`
            set_shared_active_profile(home, "official")
        else:
            sync_shared_config(home)
    else:
        sync_shared_config(home)
    env = os.environ.copy()
    for var in _OFFICIAL_CLEAR_ENV_VARS:
        env.pop(var, None)
    _clear_provider_env(env)
    _apply_official_proxy(env)
    env["CODEX_HOME"] = str(home)
    save_last_target("official", home)
    print("已清理第三方 Provider 环境，正在使用官方 OpenAI Codex。")
    cmd = [codex_bin, "-c", 'model_provider="openai"'] + list(extra_args)
    return _exec_or_run(
        cmd,
        env,
        on_exit=lambda: tag_sessions(codex_home=home, apply=True, quiet=True),
    )


def launch_profile(name: str, extra_args: List[str], codex_home: Optional[Path] = None) -> int:
    validate_name(name)
    reject_reserved_name(name)
    home = codex_home or get_codex_home()
    profile_file = get_profile_config_path(home, name)
    if not profile_file.is_file():
        raise SwitcherError(f"不存在 profile：{name}")

    args = list(extra_args)
    isolated_mode = os.environ.get("CODEX_SWITCHER_ISOLATED_HOME") == "1"
    if args and args[0] == "--isolated":
        isolated_mode = True
        args = args[1:]
    elif args and args[0] == "--shared":
        isolated_mode = False
        args = args[1:]

    if os.environ.get("CODEX_SWITCHER_NO_AUTO_SYNC") != "1":
        catalog_path = home / get_catalog_name(profile_file, name)
        if not catalog_path.is_file():
            try:
                sync_models(name, home)
                print(f"已自动生成模型目录：{catalog_path}")
            except SwitcherError as exc:
                print(f"警告：模型同步失败，/model 可能不可用；可执行 codex-switcher sync-models {name} 重试。{exc}")

    codex_bin = find_codex()
    env = os.environ.copy()
    _clear_provider_env(env)

    if isolated_mode:
        p_home = prepare_profile_home(home, name)
        env["CODEX_HOME"] = str(p_home)
        cmd = [codex_bin] + args
    else:
        sync_shared_config(home)
        env["CODEX_HOME"] = str(home)
        cmd = [codex_bin] + build_shared_cli_overrides(home, name, extra_args=args) + args
    save_last_target(name, home)
    return _exec_or_run(
        cmd,
        env,
        on_exit=lambda: tag_sessions(codex_home=home, apply=True, quiet=True),
    )


def launch_vscode(name: str, extra_args: List[str], codex_home: Optional[Path] = None) -> int:
    validate_name(name)
    home = codex_home or get_codex_home()
    env = os.environ.copy()

    args = list(extra_args)
    isolated = os.environ.get("CODEX_SWITCHER_ISOLATED_HOME") == "1"
    if args and args[0] == "--isolated":
        isolated = True
        args = args[1:]
    elif args and args[0] == "--shared":
        isolated = False
        args = args[1:]

    if is_official_alias(name):
        for var in _OFFICIAL_CLEAR_ENV_VARS:
            env.pop(var, None)
        _clear_provider_env(env)
        _apply_official_proxy(env)
        if not isolated:
            set_shared_active_profile(home, "official")
        vscode_home = home
    else:
        reject_reserved_name(name)
        if not get_profile_config_path(home, name).is_file():
            raise SwitcherError(f"不存在 profile：{name}")
        _clear_provider_env(env)
        if isolated:
            vscode_home = prepare_profile_home(home, name)
        else:
            set_shared_active_profile(home, name)
            vscode_home = home

    vscode_bin = find_vscode()
    env["CODEX_HOME"] = str(vscode_home)
    mode_label = "独立目录模式" if isolated else "共享会话模式"
    print(f"正在启动 VS Code Codex（{mode_label}），供应商：{name}")
    print(f"CODEX_HOME={vscode_home}")
    if not isolated:
        print("如果 VS Code 已经打开，请先完全退出或重新加载窗口，以应用新激活的供应商配置。")
        cmd = [vscode_bin, "--new-window"] + args
    else:
        data_home = home / "codex-switcher-vscode-data" / name
        data_home.mkdir(parents=True, exist_ok=True)
        print(f"使用独立 VS Code 用户数据目录：{data_home}")
        cmd = [vscode_bin, "--new-window", "--user-data-dir", str(data_home)] + args
    return _exec_or_run(cmd, env)
