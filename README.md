# codex-switcher

在官方 OpenAI Codex 与 OpenAI 兼容中转站（第三方 Provider）之间安全切换的轻量命令行工具。

## 简介

- [Agent 与本地任务](docs/agent-workflows.md) 支持自由绑定 Profile、后台测试、修复与审核、独立 Git 工作区和用量报告。

- **共享会话可见 + 自动前缀标识（v5.0+ 默认）**：所有供应商默认共用 `~/.codex`，在 Codex 侧边栏互相可见全部会话，并通过 Codex `notify` 回调 + 退出兜底自动将每个会话命名为 `<profile> - <原名称>`（如 `opencode - ...`、`codex-5288 - ...`、`official - ...`）；如需按目录隔离可随时传 `--isolated` 或设置 `CODEX_SWITCHER_ISOLATED_HOME=1`。
- 按中转站当前 `/models` 列表增删 Profile 模型目录，未知模型自动生成兼容条目，`/model` 可直接切换仍受支持的模型；支持 `sync-models --all` 一键同步全部配置。
- 提供 `create` / `edit` / `delete [--purge]` / `list [--json]` / `show [--json]`、模型同步与切换（`model`）、双协议连通性探测与自动修复（`test [--all-models] [--fix] [--json]`）、环境诊断与安全修复（`doctor [--fix] [--json]`）、后台守护进程管理（`daemon <status|stop>`）、CC Switch 只读导入（`import cc-switch`）、跨 Profile 会话管理（`sessions [--profile] [--search] [--json]` / `organize [--apply]` / `copy` / `move` / `remove` / `rename` / `stats [--json]`）、中英双语帮助、shell 补全、VS Code 集成和强制返回官方。
- API Key 持久保存在本机 Profile TOML，不依赖临时环境变量。

## 支持平台

| 平台 | 运行要求 | 安装入口 | 状态 |
| --- | --- | --- | --- |
| Linux | Python 3.8+ | `sh install.sh` | 可用 |
| macOS | Python 3.8+ | `sh install.sh` | POSIX 实现可用 |
| Windows | Python 3.8+ | `powershell -ExecutionPolicy Bypass -File .\install.ps1` | 可用 |

> 从 **4.0.0** 起，核心逻辑统一重构为零外部依赖的 Python 3.8+ 标准库实现（`src/codex_switcher/`），Linux / macOS / Windows 共用同一份代码，各平台只保留薄启动壳；原有 Profile、模型目录与会话布局完全兼容。

## 安装

Linux / macOS：

```sh
sh install.sh
```

Windows：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Windows 已安装 Codex CLI 时，可跳过 Codex 安装器：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -SkipCodex
```

卸载命令：

```sh
sh uninstall.sh
```

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
```

## 快速开始

> 安装完成后自动提供简写命令 **`csw`**（等价于 `codex-switcher`，且同步支持 bash / zsh / fish / PowerShell Tab 补全）。

```sh
csw list
csw show my-api               # 查看 profile 详情（API Key 自动脱敏）
csw test                      # 双协议探测 /responses 与 /chat/completions
csw test my-api --fix         # 默认模型不可用时自动切换到最快可用 /responses 模型
csw test my-api --all-models  # 并发测试该中转站所有模型
csw sessions                  # 列出所有 profile 的会话（含首条对话主题）
csw sessions show 01a2a080    # 预览会话元数据与前后几轮对话内容
csw sessions resume 01a2a080  # 按 UUID 短前缀自动切 profile 恢复会话
csw sessions resume --last    # 自动恢复跨 profile 最近一条会话
csw sessions tag [--apply]    # 预览/批量为会话名称加上 <profile> - 前缀（--strip 可还原）
csw sessions merge [--apply]  # 预览/将旧隔离目录会话安全合并回共享主目录并去重
csw sessions --search 网关    # 按主题 / 目录 / ID / Provider 关键词搜索
csw sessions --profile my-api # 只看指定 profile 的会话
csw sessions organize         # 预览旧第三方会话归位与重复清理（加 --apply 执行）
csw sessions copy <ID前缀> my-api
csw sessions rm <ID前缀>
csw sessions rename <ID前缀> 新主题
csw last                      # 直接重连上次使用的 profile 或 official（别名：-）
codex-switcher stats [--json]
codex-switcher doctor [--fix] [--json]
codex-switcher daemon status             # 查看各独立目录后台 app-server 守护进程
codex-switcher daemon stop my-api        # 停止后台 app-server 并清理过期 PID
codex-switcher import cc-switch          # 预览从 ~/.cc-switch/cc-switch.db 只读导入
codex-switcher completion bash
codex-switcher create my-api
codex-switcher edit my-api
codex-switcher sync-models --all
codex-switcher model my-api gpt-6.1-sol
csw my-api                    # 默认共享会话空间启动（加 --isolated 可切回目录隔离）
codex-switcher official
```

`official` 会清理第三方 Provider 环境，并沿用 Codex 当前的模型配置（例如 `~/.codex/config.toml` 中的 `model`）；不会固定指定旧模型。

如果官方 Codex 的账号读取因网络超时，可在 macOS/Linux 的 `~/.config/codex-switcher/proxy` 写入一行 HTTP 代理地址（例如 `http://127.0.0.1:7897`）。`official` 启动的 Codex 会使用该代理；已有的代理环境变量优先。也可临时设置 `CODEX_SWITCHER_PROXY` 覆盖文件配置。这个设置只影响 `official` 及其别名启动的进程。

## 文档

平台入门：

- [Linux 指南](docs/getting-started/linux.md)
- [macOS 指南](docs/getting-started/macos.md)
- [Windows 指南](docs/getting-started/windows.md)

用户指南：

- [Profile 管理](docs/guides/profiles.md)
- [模型目录与 /model 切换](docs/guides/model-switching.md)
- [会话管理](docs/guides/sessions.md)
- [补全](docs/guides/completion.md)
- [VS Code 与会话](docs/guides/vscode.md)
- [故障排查](docs/guides/troubleshooting.md)

## 参与贡献

- [提交规范](docs/CONTRIBUTING.md)

维护文档：

- [架构](docs/development/architecture.md)
- [测试](docs/development/testing.md)
- [路线图](docs/development/roadmap.md)

## 安全与数据

- API Key 写入 `~/.codex/<名称>.config.toml`（Windows 为 `%USERPROFILE%\.codex`），权限按平台收紧为 600。
- 不要提交或打印 Profile、`auth.json` 或真实 Key。
- 安装和卸载不会覆盖或删除 Profile、`auth.json`、`config.toml`、`deepseek-models.json` 等用户数据。
- `codex-switcher official` 只清理当前进程的第三方 Provider 环境并返回官方 Codex。

## 开发

根目录的安装脚本是兼容入口；核心实现位于 `src/codex_switcher/`，平台薄启动壳与安装器位于 `platforms/unix/` 与 `platforms/windows/`，公共数据位于 `assets/`。测试命令见 [docs/development/testing.md](docs/development/testing.md)。
