"""Hand-written CLI dispatcher ensuring Codex arguments pass through untouched."""

import os
import sys
from typing import List, Optional

from . import __version__
from .catalog import sync_all_models, sync_models
from .completion import completion_candidates, print_completion_script
from .errors import SwitcherError
from .launch import launch_official, launch_profile, launch_vscode
from .paths import get_codex_home, get_profile_config_path, safe_write_stdout
from .probe import test_profiles
from .profiles import (
    create_profile,
    delete_profile,
    edit_profile,
    is_official_alias,
    list_profile_models,
    list_profiles,
    list_profiles_json,
    reject_reserved_name,
    run_doctor,
    set_profile_model,
    show_profile,
    validate_name,
)
from .sessions import (
    list_sessions_output,
    organize_sessions,
    print_stats,
    remove_session,
    rename_session,
    transfer_session,
)
from .toml_edit import get_toml_string

USAGE = """用法：
  codex-switcher                                           交互选择 profile 并启动 Codex
  codex-switcher official                                  使用默认/官方配置启动 Codex
  codex-switcher <名称> [--shared] [Codex参数...]           在独立会话空间启动指定 profile
  codex-switcher vscode <名称> [--isolated]                带指定供应商独立环境启动 VS Code Codex
  codex-switcher list [--json]                             列出已有 profile（--json 输出机器可读格式）
  codex-switcher show <名称> [--json]                      查看 profile 详情（API Key 自动脱敏）
  codex-switcher sessions [--profile <名称>] [--search <词>] [--json]
                                                           列出或搜索会话（跨全部 profile）
  codex-switcher sessions organize [--apply] [--json]      预览/执行旧第三方会话归位与重复清理
  codex-switcher sessions copy <ID> <目标profile>          复制会话到另一个 profile（保留原会话）
  codex-switcher sessions move <ID> <目标profile>          移动会话到另一个 profile
  codex-switcher sessions remove <ID>                      删除指定会话（rm 亦可，删除前确认）
  codex-switcher sessions rename <ID> [主题]               重命名会话（主题留空则清除自定义名）
  codex-switcher stats [--json]                            统计全部会话（按 Profile 与 Provider 分组）
  codex-switcher test [名称] [--all-models] [--fix] [--json]
                                                           双协议探测 /responses 与 /chat/completions；--fix 自动修复默认模型
  codex-switcher create <名称>                             创建新的 profile（干净模板，不会复制主配置）
  codex-switcher edit <名称>                               用编辑器打开对应 TOML，退出后自动同步模型
  codex-switcher sync-models <名称|--all>                  查询 <base_url>/models 并同步模型目录
  codex-switcher model <名称> [模型名]                     查看/切换 profile 的默认模型
  codex-switcher doctor [名称] [--json]                    诊断 Codex 与 profile 环境
  codex-switcher delete <名称> [--yes] [--purge]           删除 profile（--purge 同时清理独立会话目录）
  codex-switcher completion <shell>                        输出 bash/zsh/fish/powershell 补全脚本

会话隔离说明：
  每个第三方 profile 默认使用独立 CODEX_HOME（~/.codex/profiles/<名称>），CLI 与 VS Code 共用
  同一 profile 会话，避免不同供应商的会话混在左侧栏；skills/rules/AGENTS.md/plugins 自动软链共享。
  如需临时回到旧版共享会话目录，启动时加 --shared 或设置 CODEX_SWITCHER_SHARED_HOME=1。
  跨供应商续聊可用：codex-switcher sessions copy <会话ID> <目标profile>

官方回退别名：official、default、reset、restore
环境变量：
  CODEX_SWITCHER_NO_AUTO_SYNC=1   关闭自动同步，只保留手动 sync-models
  CODEX_SWITCHER_SHARED_HOME=1    默认使用共享 CODEX_HOME（不按 profile 隔离会话）
  CODEX_SWITCHER_PROXY            覆盖 official 代理地址（或写入 ~/.config/codex-switcher/proxy）
  CODEX_SWITCHER_EDITOR           指定 edit 使用的编辑器（其次 VISUAL/EDITOR）
  CODEX_SWITCHER_CODEX_HOME       覆盖主 Codex 目录（默认 ~/.codex）"""


def _cmd_model(args: List[str]) -> int:
    name = args[0] if args else ""
    if not name:
        raise SwitcherError("请指定 profile，例如：codex-switcher model provider-a")
    validate_name(name)
    reject_reserved_name(name)
    home = get_codex_home()
    target = get_profile_config_path(home, name)
    if not target.is_file():
        raise SwitcherError(f"不存在 profile：{name}")

    if len(args) >= 2:
        new_model = args[1]
        validate_name(new_model, "模型名")
        try:
            catalog_models = list_profile_models(name, home)
        except SwitcherError:
            catalog_models = []
        if new_model not in catalog_models:
            print(f"警告：{new_model} 不在 {name} 的模型目录中；可执行 codex-switcher sync-models {name} 刷新。", file=sys.stderr)
        set_profile_model(name, new_model, home)
        print(f"已将 {name} 的 model 切换为：{new_model}")
        return 0

    current = get_toml_string(target, "model")
    print(f"当前 model：{current or '（未设置）'}")
    models = list_profile_models(name, home)
    if not models:
        raise SwitcherError(f"模型目录为空：{name}-models.json")
    for idx, m in enumerate(models, 1):
        print(f"  {idx}) {m}")
    try:
        choice = input("选择编号切换（回车取消）：").strip()
    except EOFError:
        choice = ""
    if not choice:
        print("已取消。")
        return 0
    if not choice.isdigit() or not (1 <= int(choice) <= len(models)):
        raise SwitcherError("无效选择。")
    new_model = models[int(choice) - 1]
    set_profile_model(name, new_model, home)
    print(f"已将 {name} 的 model 切换为：{new_model}")
    return 0


def _cmd_show(args: List[str]) -> int:
    name = ""
    as_json = False
    for arg in args:
        if arg == "--json":
            as_json = True
        elif arg.startswith("-"):
            raise SwitcherError(f"show 不支持参数：{arg}")
        elif not name:
            name = arg
        else:
            raise SwitcherError("show 只能指定一个 profile 名称。")
    if not name:
        raise SwitcherError("请指定 profile 名称，例如：codex-switcher show deepseek")
    show_profile(name, as_json=as_json)
    return 0


def _cmd_doctor(args: List[str]) -> int:
    only = ""
    as_json = False
    for arg in args:
        if arg == "--json":
            as_json = True
        elif arg.startswith("-"):
            raise SwitcherError(f"doctor 不支持参数：{arg}")
        elif not only:
            only = arg
        else:
            raise SwitcherError("doctor 最多指定一个 profile 名称。")
    return run_doctor(only=only, as_json=as_json)


def _cmd_delete(args: List[str]) -> int:
    name = ""
    yes = False
    purge = False
    for arg in args:
        if arg in ("--yes", "-y"):
            yes = True
        elif arg == "--purge":
            purge = True
        elif arg.startswith("-"):
            raise SwitcherError(f"delete 不支持参数：{arg}")
        elif not name:
            name = arg
        else:
            raise SwitcherError("delete 只能指定一个 profile 名称。")
    if not name:
        raise SwitcherError("请指定要删除的 profile，例如：codex-switcher delete provider-a")
    delete_profile(name, yes=yes, purge=purge)
    return 0


def _cmd_sessions(args: List[str]) -> int:
    if not args:
        list_sessions_output()
        return 0
    sub = args[0]
    if sub in ("remove", "rm"):
        remove_session(args[1] if len(args) > 1 else "")
        return 0
    if sub == "rename":
        rename_session(args[1] if len(args) > 1 else "", args[2] if len(args) > 2 else "")
        return 0
    if sub in ("copy", "move"):
        transfer_session(sub, args[1] if len(args) > 1 else "", args[2] if len(args) > 2 else "")
        return 0
    if sub == "organize":
        apply = False
        as_json = False
        for arg in args[1:]:
            if arg == "--apply":
                apply = True
            elif arg == "--json":
                as_json = True
            else:
                raise SwitcherError(f"sessions organize 不支持参数：{arg}")
        return organize_sessions(apply=apply, as_json=as_json)

    # Listing flags: --profile/-p, --search/-s, --json
    profile_filter: Optional[str] = None
    search = ""
    as_json = False
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg in ("--profile", "-p"):
            if idx + 1 >= len(args) or not args[idx + 1]:
                raise SwitcherError("请指定 profile 名称，例如：codex-switcher sessions --profile deepseek")
            profile_filter = args[idx + 1]
            idx += 2
        elif arg in ("--search", "-s"):
            if idx + 1 >= len(args) or not args[idx + 1]:
                raise SwitcherError("请指定搜索关键词，例如：codex-switcher sessions --search 网关")
            search = args[idx + 1]
            idx += 2
        elif arg == "--json":
            as_json = True
            idx += 1
        else:
            raise SwitcherError(
                f"sessions 不支持参数 '{arg}'。用法：codex-switcher sessions [--profile <名称>|--search <词>|--json|organize|copy|move|remove|rename ...]"
            )
    list_sessions_output(profile_filter=profile_filter, search=search, as_json=as_json)
    return 0


def _interactive_select() -> int:
    profiles = list_profiles()
    if not profiles:
        raise SwitcherError("还没有 profile。先运行：codex-switcher create <名称>")
    print("选择 Codex profile：")
    for idx, item in enumerate(profiles, 1):
        print(f"  {idx}) {item}")
    try:
        choice = input("编号：").strip()
    except EOFError:
        choice = ""
    if not choice.isdigit() or not (1 <= int(choice) <= len(profiles)):
        raise SwitcherError("无效选择。")
    return launch_profile(profiles[int(choice) - 1], [])


def _dispatch(argv: List[str]) -> int:
    if not argv:
        return _interactive_select()

    cmd = argv[0]
    rest = argv[1:]

    if cmd in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    if cmd in ("-V", "--version", "version"):
        print(f"codex-switcher {__version__}")
        return 0
    if cmd == "list":
        if rest == ["--json"]:
            print(list_profiles_json())
            return 0
        if rest:
            raise SwitcherError("list 命令只支持 --json 参数。")
        for name in list_profiles():
            print(name)
        return 0
    if cmd == "show":
        return _cmd_show(rest)
    if cmd == "model":
        return _cmd_model(rest)
    if cmd == "stats":
        if rest == ["--json"]:
            print_stats(as_json=True)
            return 0
        if rest:
            raise SwitcherError("stats 命令只支持 --json 参数。")
        print_stats()
        return 0
    if cmd == "test":
        return test_profiles(rest)
    if cmd == "doctor":
        return _cmd_doctor(rest)
    if cmd == "__complete":
        cands = completion_candidates(rest)
        if cands:
            safe_write_stdout("\n".join(cands) + "\n")
        return 0
    if cmd == "completion":
        if not rest:
            raise SwitcherError("请指定 shell：bash、zsh、fish 或 powershell。")
        safe_write_stdout(print_completion_script(rest[0]))
        return 0
    if cmd == "sessions":
        return _cmd_sessions(rest)
    if cmd == "create":
        if not rest:
            raise SwitcherError("请指定 profile 名称，例如：codex-switcher create provider-a")
        target = create_profile(rest[0])
        print(f"已创建干净模板：{target}")
        print(f"下一步：codex-switcher edit {rest[0]}  填写 base_url 与 Key；退出编辑后会自动同步模型目录。")
        return 0
    if cmd == "sync-models":
        if not rest:
            raise SwitcherError("请指定 profile 名称或 --all，例如：codex-switcher sync-models provider-a")
        if rest[0] in ("--all", "-a"):
            return sync_all_models()
        validate_name(rest[0])
        sync_models(rest[0])
        return 0
    if cmd == "edit":
        if not rest:
            raise SwitcherError("请指定 profile 名称，例如：codex-switcher edit provider-a")
        name = rest[0]
        rc = edit_profile(name)
        if rc != 0:
            return rc
        if is_official_alias(name):
            return 0
        if os.environ.get("CODEX_SWITCHER_NO_AUTO_SYNC") != "1":
            print("编辑完成，正在同步模型目录...")
            try:
                sync_models(name)
                print("模型目录同步完成。")
            except SwitcherError as exc:
                print(
                    f"错误：模型同步失败；请根据上面的提示修复，或稍后执行 codex-switcher sync-models {name}。\n{exc}",
                    file=sys.stderr,
                )
                return 1
        return 0
    if cmd in ("delete", "remove", "rm"):
        return _cmd_delete(rest)
    if cmd == "vscode":
        if not rest:
            raise SwitcherError("请指定供应商，例如：codex-switcher vscode provider-a")
        return launch_vscode(rest[0], rest[1:])
    if is_official_alias(cmd):
        return launch_official(rest)
    if cmd.startswith("-"):
        raise SwitcherError("请先指定 profile 名称；使用 codex-switcher --help 查看用法。")
    return launch_profile(cmd, rest)


def main(argv: List[str]) -> int:
    try:
        return _dispatch(argv)
    except SwitcherError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        return 130
