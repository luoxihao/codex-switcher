# Changelog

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
