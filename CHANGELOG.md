# Changelog

## v5.1.0 — 2026-12-30

### Added / 新增
- **Agent 角色、工作流与隔离 Git 任务调度**：新增 `csw agent`、`csw workflow`、`csw task` 命令（[agent-workflows.md](docs/agent-workflows.md)），支持多角色编排、隔离 detached `git worktree`、`--ephemeral` 执行、测试-修复-审核自动闭环、预算与费用统计、后台并发队列、候选 `diff`/`apply` 人工确认与脱敏日志。
- **内置配套 Agent Skill 与安装管理**：内置 `codex-switcher` Skill 及 `csw skill <install|uninstall|path|show>` 命令（支持 `--target codex|claude|agents|all` 与 `--dir`），随 `install.sh` / `install.ps1` / `.deb` 自动安装（可用 `CODEX_SWITCHER_NO_SKILL=1` 跳过）。
- **合并 Provider 探测与自定义 Prompt 调用脚本**：将 `csw test` 双协议连通性探测（`/responses` 与 `/chat/completions` 回退）及零依赖脚本 `scripts/csw_call.py`（支持自定义 prompt、`--all` 多供应商对比、SSE 流式解析与 API Key 脱敏）统一并入内置 `codex-switcher` Skill，端到端 Codex 调用默认强制隔离不污染共享会话。
- **Debian/Ubuntu `.deb` 打包**：新增 `scripts/build-deb.sh` 并接入 GitHub Release 产物（`.tar.gz` / `.zip` / `.whl` / `.deb` / `SHA256SUMS.txt`）。

### Changed / 改进
- **完善内置 Skill 对话式配置引导**：明确主 Agent 与 `csw` 后台子 Agent 角色边界，强制先探测模型目录与支持的思考强度、清晰说明各工作流用途与触发方式，并等待用户确认后再落盘配置。
- **补齐测试覆盖**：新增 `tests/unit/test_tasks.py` 并在 Unix/Windows 安装卸载测试中校验 `SKILL.md` 与 `scripts/csw_call.py`。

---

## v5.0.2 — 2026-12-28

### Fixed / 修复
- **`sessions rename` 同步更新 Codex 侧边栏名称**：写入 `.jsonl.name` 的同时，同步更新对应目录下的 `state_5.sqlite`（`threads.name`，自动带 `<profile> - ` 前缀）与 `session_index.jsonl`（`thread_name`）；清除自定义名称时自动回退原始主题。
- **`sessions remove (rm)` 同步清理 Codex 索引**：删除 `.jsonl` 时一并清理 `state_5.sqlite` 中的 `threads` 行与 `session_index.jsonl` 条目，避免侧边栏残留僵尸会话。
- **修复 `toml_edit.py` 字符串转义与回退数组解析**：单次正则反转义避免以 `\` 结尾的 Windows 路径损坏；`quote_toml_string` 补齐 `\n`/`\r`/`\t` 转义；Python 3.8–3.10 回退解析器补齐单行数组（如 `notify = [...]`）解析。
- **修复 Windows `daemon` PID 存活检测子串误判**：改用 `tasklist /FO CSV /NH` 精确匹配第 2 列 PID。
- **修复 `import cc-switch` 同批导入重名覆盖**：清洗后同批出现相同 slug 时自动追加 `-2` / `-3` 后缀，去重指纹改用 `resolve_profile_key` 兼容 `env_key`。
- **完善帮助、补全与配置排版**：`sessions` 帮助补齐 `tag|merge` 与 `--shared`/`--isolated`；补全新增 `<profile> --isolated/--shared` 与 `sessions --shared/--isolated`；共享 `config.toml` 插入 `notify` 时在节头前保留空行。

---

## v5.0.1 — 2026-12-28

### Fixed / 修复
- **同 Profile 共享/隔离双副本可消歧**：`sessions show / resume / copy / move / rename / remove` 新增 `--shared` / `--isolated` 显式消歧，报错候选会清晰标注 `(shared)` 与 `(isolated:<name>)` 并提示 `csw sessions merge --apply`。
- **`sessions merge --apply` 保留隔离库最新标题**：合并时同步带回 `profiles/<name>/state_5.sqlite` / `session_index.jsonl` 中更新过的会话名称，即使主库尚无 `threads` 行也会写入主目录 `session_index.jsonl`。
- **修复 `list --json` 与 `show` 会话计数及 `env_key` 误判**：统计口径对齐共享模式（统计共享 + 隔离全部会话），且 `list --json` 改用 `resolve_profile_key` 正确识别 `env_key`。
- **防止 `csw vscode <profile>` 后再运行 `csw official` 带错第三方模型/目录**：`launch_official` 检测到 `config.toml` 顶层残留第三方激活项时自动还原官方配置；`set_shared_active_profile("official")` 不再误删用户自定义 `review_model`。
- **`delete <profile>` 同步清理共享 `config.toml` 托管块**：删除 profile 后立即移除其 `[model_providers.<name>]`（含 Key）及悬空激活项。
- **`sync-models` 尊重自定义 `model_catalog_json` 文件名**，不再硬编码 `<name>-models.json`。
- **`doctor` 适配 v5.0 共享模式**：移除误导性的「独立会话目录尚未初始化」提示，新增未合并隔离会话提示与自定义 `notify` 检查。
- **跨平台与健壮性细节**：修复 Windows 下 `notify` 兜底路径缺少 `.cmd` 后缀、跳过占位符 Key 写入共享 `config.toml`、`write_text_atomic` 改用唯一临时文件、`sessions` 子命令拒绝未知 `--flag`。

---

## v5.0.0 — 2026-12-28

### Changed / Breaking Behavior
- **默认切换为共享会话模式（Shared Mode）**：`csw <profile>` 与 `csw vscode <profile>` 默认共用 `~/.codex`，各供应商在 Codex 侧边栏互相可见全部会话；如需继续使用按目录隔离模式，可传 `--isolated` 或设置 `CODEX_SWITCHER_ISOLATED_HOME=1`（旧 `--shared` 参数保留兼容）。
- 自动将各第三方配置同步到 `~/.codex/config.toml` 底部托管块 `# >>> codex-switcher managed providers >>>`，以 profile 名称作为独立 provider ID 并强制 `requires_openai_auth = false`，彻底避免与主目录官方 `auth.json` 冲突；CLI 启动采用单进程 `-c` 覆盖，支持多终端并行运行不同供应商互不覆盖。

### Added / 新增
- **自动会话名称前缀 `<profile> - <原名称>`**（覆盖 `official` 与全部第三方 profile）：
  - 在共享 `config.toml` 自动注册 Codex `notify = ["codex-switcher", "__on-turn-complete"]` 回调（已有自定义 `notify` 时保留不覆盖），每轮对话结束自动幂等更新 `state_5.sqlite`（`threads.name`）与 `session_index.jsonl`（`thread_name`）；
  - CLI 退出 Codex 时附带一次退出兜底打标，覆盖刚生成的异步 AI 标题；
  - 新增 `csw sessions tag [--apply] [--strip] [--json]`，支持预览/批量打标及一键剥离前缀还原。
- **旧隔离会话安全合并 `csw sessions merge [--apply] [--json]`**：默认 dry-run 预览，加 `--apply` 将 `~/.codex/profiles/*/sessions/` 历史会话安全合并回共享 `~/.codex/sessions/`，自动去重、重写 `model_provider` 并同步加前缀。
- `csw sessions resume` 智能识别会话存储位置：已合并的共享会话在默认共享模式下恢复，未合并的旧隔离会话自动附带 `--isolated` 恢复。
- 新增 `shared_config.py` / `session_tagger.py` 单元测试、契约测试以及真实 Codex 二进制「默认共享模式 + 官方 `auth.json` 共存 + `notify` 自动打标」端到端冒烟测试。

---

## v4.4.0 — 2026-12-25

### Added / 新增
- **官方简写命令 `csw`**：Unix（软链）、Windows（`csw.cmd`）、`pyproject.toml` 及 bash / zsh / fish / PowerShell 补全全平台同步安装与卸载。
- **`sessions show <id前缀> [--profile <name>] [--limit N] [--json]`**：查看指定会话的元信息及前后对话预览（默认展示前 3 + 后 3 条真实用户/助手消息），一眼看清当时聊了什么。
- **`sessions resume <id前缀|--last> [--profile <name>] [Codex args...]`**：支持 UUID 短前缀或 `--last` 跨 `official` 与所有独立 profile 自动定位会话并直接拉起 `codex resume`。

### Fixed / 修复
- **修复新版 Codex（`response_item` 格式）会话列表「主题」列空白的问题**：兼容新版 `response_item`（`role="user"`）并跳过 `<environment_context>` 等系统上下文包装；同步升级会话缓存版本使旧空白缓存自动失效刷新。
- **全套会话短前缀匹配与安全消歧**：`sessions resume / copy / move / rename / remove` 均支持 UUID 短前缀；当短前缀或重复 UUID 命中多条记录时，列出所有候选（含 profile / 体积 / 时间 / 主题）并支持 `--profile <name>` 显式消歧。
- **升级无参数交互菜单 + `last` / `-` 快捷启动**：直接运行 `codex-switcher` 展示 `official` 与全部 profile 的模型、Key 状态和会话数，高亮上次使用的目标并支持直接回车启动；同时新增 `codex-switcher last` 与 `codex-switcher -`（支持原样透传 Codex 参数）。
- **`import cc-switch` 保留 `http_headers`**：导入 CC Switch 配置时自动提取、测活透传并写入 `[model_providers.<name>]` 的自定义 `http_headers`。
- **Release 与测试加固**：
  - `.github/workflows/release.yml` 增加 tag 与 `__version__` / `pyproject.toml` 一致性校验、`ruff` 检查、打包 `pyproject.toml`、构建 Python `.whl` 并生成 `SHA256SUMS.txt`。
  - 真实 Codex 冒烟测试新增「官方会话短前缀 `move` 到 `OpenAI` 中转站（含旧 `state_5.sqlite` 小写记录）后再 `exec resume`」端到端用例。
  - 新增仓库多处版本号一致性单元测试与 Windows 安装脚本版本断言；同步 `docs/development/roadmap.md`。

---

## v4.3.0 — 2026-12-25

### Added / 新增
- **`doctor --fix` 与废弃键清理**：`create` 模板不再写入新版 Codex 已忽略的 `disable_response_storage`、`network_access`、`windows_wsl_setup_acknowledged`；`doctor` 检测上述废弃键、`model_provider = "OpenAI"` + `requires_openai_auth = true` 冲突、遗留 `auth.json` 软链、过期 `app-server` PID 以及旧版 `codex-switcher-vscode/` 目录。`--fix` 在修改前自动备份 `.bak`，绝不自动删除 `codex-switcher-vscode/`。
- **`daemon <status|stop> [profile] [--json]`**：跨平台查看或停止各独立目录后台 `app-server` 守护进程，并清理过期 PID 文件。
- **`import cc-switch [--db <path>] [--probe] [--apply] [--json]`**：以严格只读 SQLite URI（`?mode=ro`）导入 CC Switch 中的非官方 Codex 供应商配置，默认 dry-run 预览，自动跳过官方、重复与缺失 Key 的条目，JSON 永不输出明文 Key。
- **自定义 `http_headers` 透传**：`sync-models` 与 `test` 自动读取并透传 `[model_providers.<active>.http_headers]`。
- **`pyproject.toml`**：新增 PEP 621 标准包配置（零依赖，`requires-python >= 3.8`、`codex-switcher` 控制台入口与 `[tool.ruff]` 配置），与 `install.sh` / `install.ps1` 并存。
- **CI 质量门槛**：`.github/workflows/test.yml` 新增 `ruff check src tests` lint 检查任务，以及安装真实 `@openai/codex` 对接本地 mock `/v1/responses` 的端到端冒烟测试任务（`tests/integration/test_real_codex_smoke.py`）。

### Refactored / 重构
- 拆分 `profiles.py` → `profiles.py` + `doctor.py`，保留 `profiles.run_doctor` 兼容导出。
- 拆分 `sessions.py` → `sessions.py` + `sessions_store.py`，新增按 `(size, mtime_ns, name_mtime_ns)` 失效的元数据缓存（`<codex_home>/cache/codex-switcher-sessions.json`）。
- `homes.py` 复用 `daemon.find_running_daemon_pids`，消除重复实现并提示 `codex-switcher daemon stop <name>`。

---

## v4.2.1 — 2026-12-24

### Fixed / 修复
- **第三方独立目录不再软链官方 `auth.json`**：防止 `model_provider = "OpenAI"` 且 `requires_openai_auth = true` 的中转站被 Codex 误走 ChatGPT 官方 OAuth（含自动清理旧版遗留软链，绝不触碰主目录 `~/.codex/auth.json`）。
- **同步独立配置时自动改写 `requires_openai_auth = false`**：解决 Codex TUI 在无 `auth.json` 时弹出官方登录框的问题；新建模板默认改为 `requires_openai_auth = false`。
- **迁移会话时同步更新 `state_5.sqlite`**：当目标独立目录已索引旧的 `model_provider`（如小写 `openai`）时自动更新为目标 provider，避免 `resume` 误打到 `api.openai.com` 报 `401`。
- **旧 `app-server` 守护进程告警与 `doctor` 冲突提示**：认证配置变动且检测到后台 `daemon.pid` 仍存活时打印 PID 提示；`doctor` 主动提示 `OpenAI` + `requires_openai_auth = true` 潜在冲突。
- 补齐上述场景的单元与契约回归测试（含 `env_key`、行内注释与 `sessions move` 端到端用例）。

---

## v4.2.0 — 2026-12-24

### Added / 新增
- **中英文双语分组帮助 / Grouped bilingual help**：`codex-switcher --help` 按「启动 / Profile 管理 / 探测与诊断 / 会话管理 / 其他」分组展示，中英同行对照。
- **子命令级帮助 / Per-subcommand help**：所有内置子命令与嵌套命令（如 `test --help`、`sessions --help`、`sessions organize --help`、`help show`）均支持用法、说明、选项与示例。
- `<profile> --help` 与 `official resume --help` 继续原样透传给原生 Codex CLI。
- `codex-switcher help <Tab>` 动态补全支持。
- **GitHub Actions 自动发布 / Automated Release workflow**：新增 `.github/workflows/release.yml`，推送 `v*` 标签后自动跑测、打包 `.tar.gz` / `.zip` 并发布 GitHub Release。

---

## v4.1.0 — 2026-12-24

### Added / 新增
- `show <profile> [--json]`：查看单个 Profile 配置详情，API Key 自动脱敏显示。
- `test` 双协议探测：`/responses` 失败时自动回退探测 `/chat/completions`，并明确提示仅支持 Chat 的模型。
- `test --fix`：默认模型不可用时自动切换为最快可用 `/responses` 模型（不删除目录条目）。
- `sessions --search <keyword>`：跨 Profile 按主题、目录、ID、Provider 关键词过滤。
- `sessions organize [--apply]`：默认 dry-run 预览旧第三方会话归位与重复 ID 去重（保留更大/更新副本）。
- `sessions`、`stats`、`test`、`doctor` 统一补齐 `--json` 输出。

### Refactored / 重构
- 抽离公共零依赖 HTTP 客户端模块 `src/codex_switcher/http_client.py`，统一 `catalog` 与 `probe` 的请求与错误提取逻辑。

---

## v4.0.0 — 2026-12-23

### Changed / Breaking (Windows)
- **统一 Python 核心**：将原先重复的 Unix POSIX Shell（1755 行）与 Windows PowerShell（1962 行）业务实现合并为单一零外部依赖的 **Python 3.8+ 标准库核心**（`src/codex_switcher/`），净减约 4500 行代码。
- Windows 运行环境改为依赖 Python 3.8+（安装器会自动检测并提示 `winget install Python.Python.3.12`）。
- 现有 `~/.codex/*.config.toml`、`*-models.json`、`auth.json`、`profiles/` 与会话布局 **100% 兼容**。

### Added / 新增
- 跨平台单元测试（`tests/unit/`）与黑盒契约测试（`tests/contract/`）。
- GitHub Actions 三平台测试矩阵（`ubuntu-latest` / `macos-latest` / `windows-latest` × Python `3.10` / `3.12`）。
- **按 Profile 隔离会话**（来自 v3.5.0）：第三方 Profile 默认使用独立 `CODEX_HOME`（`~/.codex/profiles/<name>`），CLI 与 VS Code 会话互通、不同供应商彻底隔离，并自动软链共享 `skills` / `rules` / `AGENTS.md` / `plugins` / `auth.json`。
- `sessions --profile`、`sessions copy`、`sessions move`、`sync-models --all`、`delete --purge`、`test`。

---

## Highlights from v3.0.0 → v3.5.0

- `sessions`（列出 / `rename` / `remove` / `stats`）
- `model`、`doctor`、`list --json`
- 动态 Shell 补全（`bash` / `zsh` / `fish` / `PowerShell`）与可选 `menu-complete`
- 自动识别中转站未知模型并同步远端模型增删与内置元数据
- `official` 沿用当前配置模型，支持独立 HTTP 代理配置（`~/.config/codex-switcher/proxy` / `CODEX_SWITCHER_PROXY`）
- 修复 dash 下含短横线名称误判
