# 故障排查

> 本文按常见症状列出恢复命令。返回 [README](../../README.md)。

## 一键诊断（`doctor`）

先跑诊断，确认是环境问题还是配置问题：

```sh
codex-switcher doctor             # 检查 Codex CLI 与全部 profile
codex-switcher doctor my-api      # 只检查指定 profile
```

检查项：

- Codex CLI 是否可执行（找不到时提示设置 `CODEX_SWITCHER_CODEX_BIN`）。
- 每个 profile：`base_url` 是否已配置、`experimental_bearer_token` 是否为空/占位符、模型目录（`model_catalog_json`）是否存在且可解析。

有问题的项会以 `[警告]` 列出，退出码为 `1`；全部正常退出码为 `0`，方便脚本判断。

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
