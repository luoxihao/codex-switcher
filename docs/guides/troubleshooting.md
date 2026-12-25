# 故障排查

> 本文按常见症状列出恢复命令。返回 [README](../../README.md)。

## 一键诊断与安全修复（`doctor`）

先跑诊断，确认是环境问题还是配置问题：

```sh
codex-switcher doctor             # 检查 Codex CLI 与全部 profile
codex-switcher doctor my-api      # 只检查指定 profile
codex-switcher doctor --fix       # 安全自动修复（修改前备份 .bak）
```

检查项：

- Codex CLI 是否可执行（找不到时提示设置 `CODEX_SWITCHER_CODEX_BIN`）。
- 每个 profile：`base_url`、`experimental_bearer_token`、模型目录（`model_catalog_json`）是否存在且可解析、是否包含新版 Codex 已忽略的废弃键（`disable_response_storage` / `network_access` / `windows_wsl_setup_acknowledged`）。
- `model_provider = "OpenAI"` 且 `requires_openai_auth = true` 认证冲突、独立目录遗留的官方 `auth.json` 软链、过期 `app-server` PID 文件以及旧版 `codex-switcher-vscode/` 目录（只提示、绝不自动删除）。

有问题的项会以 `[警告]` 列出，退出码为 `1`；全部正常退出码为 `0`，方便脚本判断。

## 切换/修复后仍走官方登录或报 401

常见原因：

1. **后台 `app-server` 守护进程缓存了旧认证状态**（即便新开终端也一样）：

   ```sh
   codex-switcher daemon status
   codex-switcher daemon stop my-api
   ```

2. **旧配置设置了 `model_provider = "OpenAI"` 且 `requires_openai_auth = true`** 或独立目录里遗留了指向主目录 `~/.codex/auth.json` 的软链：运行 `codex-switcher doctor --fix` 自动修正并备份 `.bak`。
3. **`state_5.sqlite` 里记录了小写 `openai`**：用 `codex-switcher sessions move` 迁移时会自动同步更新为目标 `model_provider`。

## 先回到官方

```sh
codex-switcher official
codex login status
codex doctor
codex-switcher --version
codex --version
```

## Key 尚未填写

```sh
codex-switcher edit my-api
```

确认 Profile TOML 的 `experimental_bearer_token` 已保存，不要打印真实 Key。

## DeepSeek 出错

先安全回到官方，再检查登录、版本与连通性：

```sh
codex-switcher official
codex login status
codex-switcher --version
codex --version
```

## sync-models 失败

```sh
codex-switcher sync-models my-api
```

常见原因：

- HTTP 404：中转站未实现 `GET /models`。
- HTTP 401/403：Key 无效或没有权限。
- 无法连接：检查网络、代理、DNS 和 `base_url`。
- 返回空列表：中转站没有发布任何模型。
- 自动生成条目：当前 Codex CLI 的内置目录、本机缓存和现有目录里都没有该模型的元数据。`sync-models` 会复制名称最接近的可见模型结构，使新 ID 自动出现在 `/model` 中；正式元数据到达后会在下次同步时替换。若调用时报推理档位、上下文窗口或工具不兼容，需要按模型的实际能力调整目录条目。

## /model 看不到模型

原因是模型没有登记到 Profile 的模型目录。参见 [模型目录与 /model 切换](./model-switching.md)。

## Windows 执行策略

使用 `-ExecutionPolicy Bypass` 运行安装和卸载脚本；正常使用已安装的 `codex-switcher.cmd` 不需要调整策略。
