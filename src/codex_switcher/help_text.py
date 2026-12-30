"""Grouped bilingual (ZH / EN) help text for codex-switcher and every subcommand."""

from typing import Dict, List, Optional, Tuple

MAIN_HELP = """codex-switcher (简写 / alias: csw) — Codex CLI / VS Code 多供应商切换工具 / Multi-provider switcher for Codex CLI & VS Code

用法 / Usage:
  codex-switcher [command] [options]
  csw [command] [options]
  csw <profile> [--isolated] [Codex args...]

启动 / Launch:
  (无参数 / no args)    交互选择 official/profile（回车继续上次）/ Interactive picker (Enter=last)
  <profile>             在共享会话空间启动 Codex（加 --isolated 隔离）/ Launch in shared CODEX_HOME
  last, -               启动上次使用的 profile 或 official / Relaunch last used target
  official              使用官方 OpenAI Codex（别名 / aliases: default, reset, restore）
  vscode <profile>      使用共享环境启动 VS Code（加 --isolated 隔离）/ Launch VS Code with profile

自动化 / Automation:
  agent                 配置角色和执行器 / Configure roles and executors
  workflow              编排开发与测试步骤 / Define reusable workflows
  task                  启动、监控和验收任务 / Run, monitor and review tasks
  skill                 安装或查看配套 Agent Skill / Install or inspect bundled Agent Skill

Profile 管理 / Profile Management:
  list [--json]         列出所有 profile / List configured profiles
  show <profile>        查看 profile 详情（Key 脱敏）/ Inspect profile (API key masked)
  create <profile>      创建干净模板 / Create a new clean profile template
  edit <profile>        编辑配置并自动同步模型 / Edit TOML and auto-sync models
  model <profile> [m]   查看或切换默认模型 / View or switch default model
  sync-models <p|--all> 同步远端 /models 目录 / Sync model catalog(s) from /models
  delete <profile>      删除 profile（别名 / aliases: remove, rm）

探测与诊断 / Probe & Diagnostics:
  test [profile]        双协议探测连通性，支持 --fix / Probe /responses & /chat/completions
  doctor [profile]      检查并可选修复配置 (--fix) / Diagnose & optionally fix (--fix)
  daemon <status|stop>  查看或停止后台 app-server / Inspect or stop app-server daemons

会话管理 / Session Management:
  sessions              列出或搜索跨 profile 会话 / List or search sessions across profiles
  sessions show         预览会话元数据与前后对话内容 / Preview session metadata & messages
  sessions resume       按 ID 前缀或 --last 自动恢复会话 / Resume session across profiles
  sessions tag          为会话名批量添加或剥离 <profile> - 前缀 / Tag or strip session prefixes
  sessions merge        预览/合并旧隔离目录会话回主目录 / Merge isolated sessions to shared home
  sessions organize     预览/执行旧会话归位与去重 / Preview or apply migration & dedup
  sessions copy         复制会话到目标 profile / Copy session to another profile
  sessions move         移动会话到目标 profile / Move session to another profile
  sessions rename       重命名或清除自定义标题 / Rename session or clear custom title
  sessions remove       删除指定会话（别名 / alias: rm）/ Delete a session with confirmation
  stats [--json]        按 Profile 与 Provider 统计 / Session stats by profile & provider

其他 / Utilities:
  import cc-switch      从 CC Switch 只读导入配置 / Import providers from CC Switch (dry-run)
  completion <shell>    输出补全脚本 (bash/zsh/fish/powershell) / Print completion script
  help [command]        显示总帮助或子命令帮助 / Show general or subcommand help
  version, -V           显示版本号 / Show version

共享会话与前缀标识 / Shared Sessions & Prefix Tagging (v5.0+):
  默认使用共享 CODEX_HOME（~/.codex），各 provider 互相可见所有会话，并通过 notify 回调与退出兜底
  自动将 Codex 侧边栏会话名标记为 `<profile> - <原名称>`（如 `opencode - ...`、`official - ...`）。
  如需回退旧版按目录隔离，可传 `--isolated` 或设置 `CODEX_SWITCHER_ISOLATED_HOME=1`。
  Shared CODEX_HOME (~/.codex) is the default in v5.0+ so sessions are visible across providers
  and auto-prefixed as `<profile> - <name>`. Pass `--isolated` for isolated per-profile homes.

常用环境变量 / Environment Variables:
  CODEX_SWITCHER_ISOLATED_HOME=1  启用独立目录隔离模式 / Default to isolated per-profile CODEX_HOME
  CODEX_SWITCHER_NO_NOTIFY=1      禁用自动写入 Codex notify 回调 / Disable notify auto-tagging
  CODEX_SWITCHER_NO_AUTO_SYNC=1   关闭自动同步 / Disable automatic model catalog sync
  CODEX_SWITCHER_PROXY            official 代理覆盖 / Override proxy URL for official mode
  CODEX_SWITCHER_EDITOR           edit 默认编辑器 / Override editor (fallback: VISUAL/EDITOR)
  CODEX_SWITCHER_CODEX_HOME       覆盖 Codex 主目录 / Override primary CODEX_HOME

查看子命令详细用法 / Detailed help for any command:
  codex-switcher help <command>
  codex-switcher <command> --help
  例 / e.g.: codex-switcher test --help | codex-switcher sessions organize --help

透传说明 / Pass-through:
  codex-switcher <profile> --help 会原样透传给原生 Codex CLI。
  <profile> --help is passed through unchanged to Codex CLI."""

SUBCOMMAND_HELP: Dict[str, str] = {
    "agent": "说明 / Description\n管理角色 / Manage agent profiles and commands\n用法 / Usage\ncsw agent setup|add|edit|list|remove|test|path [name] [--project] [--config @file]",
    "workflow": "说明 / Description\n组合步骤 / Chain roles and checks\n用法 / Usage\ncsw workflow add|edit|list|remove|test|path [name] [--steps role ...] [--repair role]",
    "task": "说明 / Description\n运行隔离任务 / Run detached Git tasks\n用法 / Usage\ncsw task run --workflow NAME [--background] [prompt] / list|status|logs|report|stats|cancel|resume|retry|diff|apply|clean",
    "skill": "说明 / Description\n安装或查看配套 Agent Skill / Install, inspect, or remove the bundled codex-switcher Agent Skill\n用法 / Usage\ncsw skill install|uninstall|path|show [--target codex|claude|agents|all] [--dir PATH]",
    "last": """用法 / Usage:
  codex-switcher last [Codex args...]
  codex-switcher - [Codex args...]

说明 / Description:
  直接重新启动上一次使用的 profile 或 official，支持原样透传 Codex 参数。
  Relaunches the most recently used profile or official, passing through Codex args.

示例 / Examples:
  codex-switcher last
  codex-switcher - resume --last""",
    "official": """用法 / Usage:
  codex-switcher official [Codex args...]
  别名 / Aliases: default, reset, restore

说明 / Description:
  清理第三方 Provider 环境变量，使用主目录 ~/.codex 启动官方 OpenAI Codex。
  Clears third-party provider environment variables and launches official OpenAI Codex.

代理 / Proxy:
  若官方账号读取超时，可在 ~/.config/codex-switcher/proxy 写入 HTTP 代理地址，
  或设置 CODEX_SWITCHER_PROXY；已有代理环境变量优先。仅影响 official 模式。
  Set an HTTP proxy in ~/.config/codex-switcher/proxy or CODEX_SWITCHER_PROXY.
  Existing proxy env vars take precedence. Applies only to official mode.

示例 / Examples:
  codex-switcher official
  codex-switcher official resume --last
  CODEX_SWITCHER_PROXY=http://127.0.0.1:7897 codex-switcher official""",
    "vscode": """用法 / Usage:
  codex-switcher vscode <profile|official> [--isolated] [VS Code args...]

说明 / Description:
  默认在共享 CODEX_HOME（~/.codex）中激活指定供应商并启动 VS Code（与 CLI 会话互通且互相可见）。
  Activates the provider in shared CODEX_HOME (~/.codex) and launches VS Code by default.

选项 / Options:
  --isolated    使用独立 CODEX_HOME 与独立 VS Code 用户数据目录 / Use isolated home & user-data-dir

示例 / Examples:
  csw vscode loctek_gate
  csw vscode loctek_gate --isolated
  csw vscode official""",
    "list": """用法 / Usage:
  codex-switcher list [--json]

说明 / Description:
  列出全部已配置的第三方 profile。
  List all configured third-party profiles.

选项 / Options:
  --json    输出机器可读 JSON（含模型、地址、Key 状态、独立目录、会话数，不含明文 Key）
            Output machine-readable JSON (never exposes raw API keys)

示例 / Examples:
  codex-switcher list
  codex-switcher list --json""",
    "show": """用法 / Usage:
  codex-switcher show <profile> [--json]

说明 / Description:
  查看单个 profile 的配置详情，API Key 自动脱敏显示。
  Inspect configuration details for a single profile with the API key masked.

选项 / Options:
  --json    输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  codex-switcher show loctek_gate
  codex-switcher show deepseek --json""",
    "create": """用法 / Usage:
  codex-switcher create <profile>

说明 / Description:
  创建干净的 profile TOML 模板（~/.codex/<profile>.config.toml），权限设为 600。
  Creates a clean profile TOML template with mode 600 (never overwrites existing files).

示例 / Examples:
  codex-switcher create my-relay
  codex-switcher edit my-relay""",
    "edit": """用法 / Usage:
  codex-switcher edit <profile|official>

说明 / Description:
  用编辑器打开 profile 配置文件（官方为 config.toml）；第三方配置退出后自动同步模型目录。
  Opens the profile TOML in your editor and auto-syncs models on exit (unless disabled).

环境变量 / Environment:
  CODEX_SWITCHER_EDITOR / VISUAL / EDITOR    指定编辑器 / Preferred editor
  CODEX_SWITCHER_NO_AUTO_SYNC=1              退出后跳过自动同步 / Skip auto-sync on exit

示例 / Examples:
  codex-switcher edit loctek_gate
  CODEX_SWITCHER_EDITOR=nano codex-switcher edit deepseek""",
    "model": """用法 / Usage:
  codex-switcher model <profile> [model-name]

说明 / Description:
  查看或切换 profile 的默认模型；不传模型名时进入交互编号选择。
  View or switch the default model for a profile (interactive picker if omitted).

示例 / Examples:
  codex-switcher model loctek_gate
  codex-switcher model loctek_gate gpt-6.1-sol""",
    "sync-models": """用法 / Usage:
  codex-switcher sync-models <profile|--all>

说明 / Description:
  查询中转站 <base_url>/models，按远端最新列表增删并合并模型元数据（变更前自动备份 .bak）。
  Queries <base_url>/models and updates the model catalog with automatic .bak backup.

选项 / Options:
  --all, -a    批量同步所有已配置 profile / Sync every configured profile

示例 / Examples:
  codex-switcher sync-models loctek_gate
  codex-switcher sync-models --all""",
    "delete": """用法 / Usage:
  codex-switcher delete <profile> [--yes] [--purge]
  别名 / Aliases: remove, rm

说明 / Description:
  删除 profile 配置文件；默认保留独立会话目录与 auth.json。
  Deletes a profile config file; keeps isolated sessions and auth.json by default.

选项 / Options:
  --yes, -y    跳过确认提示 / Skip confirmation prompt
  --purge      同时删除独立会话目录与模型目录 / Also delete isolated home and catalog

示例 / Examples:
  codex-switcher delete old-relay
  codex-switcher delete old-relay --yes --purge""",
    "test": """用法 / Usage:
  codex-switcher test [profile] [--all-models] [--fix] [--json]

说明 / Description:
  实测中转站 GET /models 与 POST /responses；/responses 失败时自动回退探测 /chat/completions。
  Probes GET /models and POST /responses, falling back to /chat/completions on failure.

选项 / Options:
  --all-models    并发测试模型目录内全部模型 / Probe every model in the catalog concurrently
  --fix           默认模型不可用时，仅将其切换到最快可用 /responses 模型（不删目录条目）
                  Switch default model to fastest working /responses model (keeps catalog)
  --json          输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  codex-switcher test
  codex-switcher test loctek-llm --all-models
  codex-switcher test loctek_gate --fix""",
    "doctor": """用法 / Usage:
  codex-switcher doctor [profile] [--fix] [--json]

说明 / Description:
  离线诊断 Codex CLI、各 profile 的 base_url / Key / 模型目录 / 默认模型、废弃键、
  OpenAI 认证冲突、遗留 auth.json 软链、过期 app-server PID 及独立会话目录状态。
  Diagnoses CLI, configs, deprecated keys, auth conflicts, stale links/PIDs, and homes.

选项 / Options:
  --fix     安全自动修复（移除废弃键并备份 .bak、修正 requires_openai_auth、清理遗留 auth.json 软链）
            Apply safe backed-up fixes (never deletes legacy codex-switcher-vscode/ dirs)
  --json    输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  codex-switcher doctor
  codex-switcher doctor --fix
  codex-switcher doctor loctek_gate --json""",
    "daemon": """用法 / Usage:
  codex-switcher daemon <status|stop> [profile|official] [--json]

说明 / Description:
  跨平台查看或停止各独立目录后台运行的 Codex app-server 守护进程，并清理过期 PID 文件。
  Cross-platform inspection and stopping of per-profile app-server daemons & stale PIDs.

子命令 / Subcommands:
  status [profile]   查看运行中与过期 PID（默认）/ Show live and stale PIDs (default)
  stop [profile]     停止运行中的进程并清理过期 PID / Stop live daemons and clean stale PIDs

选项 / Options:
  --json    输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  codex-switcher daemon status
  codex-switcher daemon stop codex-5288
  codex-switcher daemon status --json""",
    "import": """用法 / Usage:
  codex-switcher import cc-switch [--db <path>] [--probe] [--apply] [--json]

说明 / Description:
  从外部工具导入非官方供应商配置（目前支持 CC Switch，严格只读访问，默认仅预览）。
  Import non-official provider configs from external tools (read-only, dry-run by default).

子命令 / Subcommands:
  cc-switch    从 ~/.cc-switch/cc-switch.db 只读导入 / Read-only import from CC Switch DB

示例 / Examples:
  codex-switcher import cc-switch
  codex-switcher import cc-switch --probe --apply
  codex-switcher help import cc-switch""",
    "import cc-switch": """用法 / Usage:
  codex-switcher import cc-switch [--db <path>] [--probe] [--apply] [--json]

说明 / Description:
  以只读 URI（?mode=ro）读取 CC Switch SQLite 数据库中的非官方 Codex 供应商配置。
  默认仅预览（dry-run），自动跳过官方、重复、缺少地址或 Key 的项；JSON 输出不含明文 Key。
  Reads CC Switch DB strictly read-only (?mode=ro). Dry-run by default; skips official,
  duplicate, and incomplete entries. Never prints raw API keys in JSON output.

选项 / Options:
  --db <path>   指定 cc-switch.db 路径 / Custom path to cc-switch.db
  --probe       导入前探测 /responses 并自动选择可用模型 / Probe /responses before import
  --apply       真正写入新 profile 文件（不覆盖已有文件）/ Write new profile TOML files
  --json        输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  codex-switcher import cc-switch
  codex-switcher import cc-switch --db /path/to/cc-switch.db --json
  codex-switcher import cc-switch --probe --apply""",
    "sessions": """用法 / Usage:
  codex-switcher sessions [--profile <name>] [--search <keyword>] [--json]
  codex-switcher sessions <show|resume|tag|merge|organize|copy|move|rename|remove> ...

说明 / Description:
  跨官方与全部独立 profile 目录查看、搜索、预览、恢复、归位、去重、迁移、重命名与删除会话。
  List, search, preview, resume, organize, dedup, transfer, rename, and remove sessions.

子命令 / Subcommands:
  show <id> [--limit N]         预览会话元数据与对话内容 / Preview conversation messages
  resume <id|--last>            按短前缀或 --last 自动切 profile 恢复 / Resume across profiles
  tag [--apply] [--strip]       批量添加或剥离 `<profile> - ` 名称前缀 / Tag or strip prefixes
  merge [--apply] [--json]      合并旧隔离目录会话回主目录并去重 / Merge isolated homes to shared
  organize [--apply] [--json]   隔离模式下归位与重复清理 / Migrate & dedup in isolated mode
  copy <id> <target-profile>    复制会话到另一 profile / Copy session to another profile
  move <id> <target-profile>    移动会话到另一 profile / Move session to another profile
  rename <id> [new-title]       重命名或清除自定义标题 / Rename or clear custom title
  remove <id> (alias: rm)       删除指定会话 / Delete a session with confirmation

选项 / Options:
  --profile, -p <name>     按 profile 筛选或消歧 / Filter or disambiguate duplicate sessions
  --search, -s <keyword>   按主题/目录/ID/Provider 关键词搜索 / Case-insensitive search
  --json                   输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  csw sessions
  csw sessions show 01a2a080
  csw sessions resume 01a2a080
  csw sessions resume --last
  csw help sessions show""",
    "sessions show": """用法 / Usage:
  codex-switcher sessions show <id-or-prefix> [--profile <name>] [--shared|--isolated] [--limit <N>] [--json]

说明 / Description:
  查看指定会话的元信息及前后对话预览（默认最多展示 6 条，跳过系统上下文包装），一眼看清之前聊了什么。
  Shows session metadata and a preview of user/assistant messages (default: up to 6 turns).

选项 / Options:
  --limit, -n <N>       最多展示的消息条数（默认 6）/ Max messages to preview (default: 6)
  --profile, -p <name>  同 ID 多副本时显式消歧 / Disambiguate duplicate session IDs
  --shared / --isolated 指定共享目录或旧隔离目录副本 / Disambiguate shared vs isolated copy
  --json                输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  csw sessions show 01a2a080
  csw sessions show 01a2a156 -p opencode --limit 10""",
    "sessions resume": """用法 / Usage:
  codex-switcher sessions resume <id-or-prefix> [--profile <name>] [--shared|--isolated] [Codex args...]
  codex-switcher sessions resume --last [--profile <name>] [--shared|--isolated] [Codex args...]

说明 / Description:
  跨 official 与所有独立 profile 自动定位会话（支持 UUID 短前缀），并用对应 profile 调起 `codex resume`。
  若同 ID 存在于多个 profile 或短前缀命中多条记录，会列出候选并提示加 `--profile` / `--shared` / `--isolated` 消歧。
  Locates a session across all profiles (by full UUID, unique prefix, or --last) and runs `codex resume`.

选项 / Options:
  --last                恢复最近修改的一条会话 / Resume the most recently modified session
  --profile, -p <name>  限定所属 profile 或消歧 / Scope to a profile or disambiguate duplicates
  --shared / --isolated 指定共享目录或旧隔离目录副本 / Disambiguate shared vs isolated copy

示例 / Examples:
  csw sessions resume 01a2a080
  csw sessions resume 01a2a156 --profile opencode
  csw sessions resume --last""",
    "sessions tag": """用法 / Usage:
  codex-switcher sessions tag [--apply] [--strip] [--json]

说明 / Description:
  扫描 Codex 的 `state_5.sqlite` 与 `session_index.jsonl`，根据每条会话的 `model_provider`
  自动添加 `<profile> - <原名称>` 前缀（幂等，不重复拼接）；默认仅预览（dry-run）。
  Previews or applies `<profile> - <name>` prefixes in state_5.sqlite & session_index.jsonl.

选项 / Options:
  --apply    真正写入修改 / Apply prefix updates
  --strip    剥离已添加的 `<profile> - ` 前缀 / Strip existing `<profile> - ` prefixes
  --json     输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  csw sessions tag
  csw sessions tag --apply
  csw sessions tag --strip --apply""",
    "sessions merge": """用法 / Usage:
  codex-switcher sessions merge [--apply] [--json]

说明 / Description:
  将旧版隔离目录（`~/.codex/profiles/*/sessions/`）中的历史会话安全合并回共享主目录 `~/.codex/sessions/`，
  自动按大小/时间去重、修正 `model_provider` 为对应 profile 名，并同步为会话名称打标。默认仅预览（dry-run）。
  Safely merges legacy isolated profile sessions into shared `~/.codex/sessions/` (dry-run by default).

选项 / Options:
  --apply    真正执行合并与去重 / Apply planned merges and duplicate removals
  --json     输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  csw sessions merge
  csw sessions merge --apply""",
    "sessions organize": """用法 / Usage:
  codex-switcher sessions organize [--apply] [--json]

说明 / Description:
  整理升级前遗留在 official 目录的第三方会话，并清理跨目录重复的会话 ID。
  默认仅预览（dry-run），不会修改或删除任何文件；重复项保留更大（或更新）的副本。
  Migrates legacy third-party sessions from official and deduplicates session IDs.
  Dry-run by default; keeps the larger (tie-break: newer) copy on duplicates.

选项 / Options:
  --apply    真正执行归位与去重 / Apply planned moves and duplicate removals
  --json     输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  codex-switcher sessions organize
  codex-switcher sessions organize --apply""",
    "sessions copy": """用法 / Usage:
  codex-switcher sessions copy <id-or-prefix> <target-profile|official> [--profile <src>] [--shared|--isolated]

说明 / Description:
  复制会话到另一个 profile（保留原会话），自动同步 .name 标题并更新 model_provider。
  Copies a session to another profile, preserving the original and updating model_provider.

示例 / Examples:
  csw sessions copy 01a2a080 loctek_gate""",
    "sessions move": """用法 / Usage:
  codex-switcher sessions move <id-or-prefix> <target-profile|official> [--profile <src>] [--shared|--isolated]

说明 / Description:
  移动会话到另一个 profile，自动同步 .name 标题并更新 model_provider。
  Moves a session to another profile, preserving .name title and updating model_provider.

示例 / Examples:
  csw sessions move 01a2a080 official""",
    "sessions rename": """用法 / Usage:
  codex-switcher sessions rename <id-or-prefix> [new-title] [--profile <name>] [--shared|--isolated]

说明 / Description:
  写入 *.jsonl.name 并同步更新 Codex 侧边栏（state_5.sqlite 与 session_index.jsonl）；不传标题则清除自定义名。
  Updates *.jsonl.name, state_5.sqlite, and session_index.jsonl; omit title to clear it.

示例 / Examples:
  csw sessions rename 01a2a080 网关排查
  csw sessions rename 01a2a080""",
    "sessions remove": """用法 / Usage:
  codex-switcher sessions remove <id-or-prefix> [--profile <name>] [--shared|--isolated]
  别名 / Alias: rm

说明 / Description:
  交互确认后删除指定会话文件、.name 旁注文件及 Codex 索引记录（state_5.sqlite 与 session_index.jsonl）。
  Deletes a session file, .name sidecar, and Codex sqlite/index entries after confirmation.

示例 / Examples:
  csw sessions rm 01a2a080""",
    "stats": """用法 / Usage:
  codex-switcher stats [--json]

说明 / Description:
  按 Profile 与 Provider 两个维度统计全部会话数量、磁盘占用和时间跨度。
  Shows session count, disk usage, and date range grouped by profile and provider.

选项 / Options:
  --json    输出机器可读 JSON / Output machine-readable JSON

示例 / Examples:
  codex-switcher stats
  codex-switcher stats --json""",
    "completion": """用法 / Usage:
  codex-switcher completion <bash|zsh|fish|powershell>

说明 / Description:
  向标准输出打印对应 Shell 的动态补全脚本。
  Prints the dynamic shell completion script to stdout.

示例 / Examples:
  codex-switcher completion bash
  codex-switcher completion zsh""",
}

_ALIASES: Dict[str, str] = {
    "-": "last",
    "default": "official",
    "reset": "official",
    "restore": "official",
    "remove": "delete",
    "rm": "delete",
    "sessions rm": "sessions remove",
}

HELP_TOPICS: Tuple[str, ...] = tuple(
    sorted(
        {
            "agent", "workflow", "task", "skill",
            "last",
            "official",
            "vscode",
            "list",
            "show",
            "create",
            "edit",
            "model",
            "sync-models",
            "delete",
            "test",
            "doctor",
            "daemon",
            "import",
            "sessions",
            "stats",
            "completion",
        }
    )
)


def is_help_flag(arg: str) -> bool:
    return arg in ("-h", "--help")


def get_help_text(args: Optional[List[str]] = None) -> Optional[str]:
    """Resolve help text for `args` (empty -> main help, unknown -> None)."""
    if not args:
        return MAIN_HELP
    key = " ".join(part.strip() for part in args if part.strip())
    if not key:
        return MAIN_HELP
    canonical = _ALIASES.get(key, key)
    return SUBCOMMAND_HELP.get(canonical)
