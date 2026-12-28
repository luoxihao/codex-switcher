# 路线图

> 维护者文档：记录平台状态、已交付里程碑与后续规划。返回 [README](../../README.md)。

## 平台状态

| 平台 | 运行要求 | CI 覆盖 | 发布产物 | 状态 |
| --- | --- | --- | --- | --- |
| Linux | Python 3.8+ | Ubuntu × Python 3.10 / 3.12 + 真实 Codex 冒烟 | `.tar.gz` / `.whl` / `SHA256SUMS.txt` | 稳定可用 |
| macOS | Python 3.8+ | macOS × Python 3.10 / 3.12 | `.tar.gz` / `.whl` / `SHA256SUMS.txt` | CI 持续验证 |
| Windows | Python 3.8+ | Windows × Python 3.10 / 3.12 | `.zip` / `.whl` / `SHA256SUMS.txt` | 稳定可用 |

## 已交付里程碑

- **v4.0.0**：Unix / Windows 核心统一重构为零依赖 Python 3.8+ 标准库（`src/codex_switcher/`），按 Profile 隔离 `CODEX_HOME`，补齐三平台单元与黑盒契约测试。
- **v4.1.0**：`show`（Key 脱敏）、双协议 `test --fix`、`sessions --search` / `organize [--apply]` 与统一 `--json` 输出。
- **v4.2.0 – v4.2.1**：中英文双语分组 `--help` 与子命令级帮助、自动 Release workflow；彻底修复 `OpenAI` 中转站官方认证劫持、`requires_openai_auth` 弹窗与 `state_5.sqlite` 迁移问题。
- **v4.3.0**：`doctor --fix` 与废弃键清理、`daemon <status|stop>`、`import cc-switch`（只读 SQLite）、`http_headers` 透传、会话 mtime 缓存、`pyproject.toml`、`ruff` lint 与真实 Codex CLI 冒烟 CI。
- **v4.4.0**：`sessions` 全套短前缀匹配 + `--profile` 消歧、`sessions show` 对话预览、`sessions resume <前缀|--last>`、交互菜单升级与 `last` / `-`、跨平台简写命令 `csw`、Release 版本校验与 `.whl` / `SHA256SUMS.txt` 打包。
- **v5.0.0**：默认切换为共享会话模式（`--isolated` 保留隔离）、共享 `config.toml` 托管同步、Codex `notify` + 退出兜底自动添加 `<profile> - <原名称>` 前缀、`sessions tag [--apply|--strip]` 与 `sessions merge [--apply]`。

## 后续候选方向

1. 跨机器配置备份与恢复：`export` / `import`（默认脱敏，显式 `--include-keys` 按 600 权限落盘）。
2. 只读版本更新检查：`codex-switcher update --check`。
3. 在 macOS（Intel / Apple Silicon）真机补充 VS Code 与补全使用反馈。
4. 完善 `pipx` / `uv tool` 安装方式文档与发布渠道。
