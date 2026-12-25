# 测试

> 维护者文档：列出单元、契约与安装验证命令。返回 [README](../../README.md)。

## 单元测试与契约测试（全平台）

```sh
python3 -m unittest discover -s tests/unit -v
python3 -m unittest discover -s tests/contract -v
python3 -m unittest discover -s tests/integration -v
```

- `tests/unit/`：覆盖 TOML 解析与保留注释改写、自定义 `http_headers` 提取、废弃键清理、模型目录合并、配置同步保留 `[projects.*]`/`[tui.*]`、`sessions_store` mtime 缓存命中与失效、`doctor --fix`、`daemon` 清理过期 PID、`cc_switch_import` 只读导入。
- `tests/contract/`：使用临时 `CODEX_HOME`、fake `codex` 与本地 mock HTTP 服务，端到端验证所有命令、请求头透传、参数透传、代理隔离、会话迁移、双语帮助与补全协议，不读写用户真实数据。
- `tests/integration/`：使用真实 `codex` 二进制（找不到时自动跳过）对接本地 mock `/v1/responses` SSE 服务，回归验证旧 `OpenAI` + `requires_openai_auth=true` 配置与遗留 `auth.json` 软链场景下请求确实携带 `Bearer` Key 打到本地端点。

## Unix 安装/卸载集成测试

```sh
sh -n install.sh uninstall.sh platforms/unix/install.sh platforms/unix/uninstall.sh platforms/unix/bin/codex-switcher platforms/unix/tests/run-tests.sh
sh platforms/unix/tests/run-tests.sh
```

`run-tests.sh` 会在临时目录执行安装、运行全部单元与契约测试、验证 bash 补全，再执行卸载并确认用户 Profile 未被删除。

## Windows 安装/卸载集成测试

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\platforms\windows\tests\run-tests.ps1
```

## CI

`.github/workflows/test.yml` 自动执行：

- `lint`：`ruff check src tests`
- `unit-and-contract`：`ubuntu-latest` / `macos-latest` / `windows-latest` × Python `3.10` / `3.12`
- `real-codex-smoke`：在 Ubuntu 上安装 `@openai/codex` 运行真实 Codex 二进制冒烟测试

## 全量检查

```sh
git diff --check
```
