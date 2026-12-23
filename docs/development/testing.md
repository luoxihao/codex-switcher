# 测试

> 维护者文档：列出单元、契约与安装验证命令。返回 [README](../../README.md)。

## 单元测试与契约测试（全平台）

```sh
python3 -m unittest discover -s tests/unit -v
python3 -m unittest discover -s tests/contract -v
```

- `tests/unit/`：覆盖 TOML 解析与保留注释改写、模型目录合并、配置同步保留 `[projects.*]`/`[tui.*]`、名称与 Key 校验、会话主题解析。
- `tests/contract/`：使用临时 `CODEX_HOME`、fake `codex` 与本地 mock HTTP 服务，端到端验证所有命令、参数透传、代理隔离、会话迁移与补全协议，不读写用户真实数据。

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

`.github/workflows/test.yml` 在 `ubuntu-latest` / `macos-latest` / `windows-latest` × Python `3.10` / `3.12` 矩阵上自动执行以上测试。

## 全量检查

```sh
git diff --check
```
