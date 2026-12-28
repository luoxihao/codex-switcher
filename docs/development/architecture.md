# 架构

> 维护者文档：记录目录边界、Python 核心与平台薄启动壳设计。返回 [README](../../README.md)。

## 目录边界

```text
.
├── README.md
├── install.sh / uninstall.sh         # Linux/macOS 兼容转发入口
├── install.ps1 / uninstall.ps1       # Windows 兼容转发入口
├── assets/
│   └── deepseek-models.json          # 跨平台共享模型元数据来源
├── src/codex_switcher/               # 单一 Python 3.8+ 标准库核心
│   ├── __main__.py                   # python -m codex_switcher 入口
│   ├── cli.py                        # 手写命令分发（原样透传 Codex 参数）
│   ├── errors.py                     # SwitcherError 与原子写入
│   ├── http_client.py                # 零依赖公共 HTTP 请求与错误提取
│   ├── paths.py                      # 路径、Codex/VS Code 发现与跨平台链接
│   ├── toml_edit.py                  # TOML 解析（3.11+ tomllib / 低版本内置解析）与保留注释改写
│   ├── profiles.py                   # create / edit / delete / list / show / model
│   ├── doctor.py                     # doctor 诊断与 --fix 安全自动修复
│   ├── daemon.py                     # 跨平台 app-server 守护进程 status / stop
│   ├── cc_switch_import.py           # CC Switch SQLite 只读导入（dry-run 默认）
│   ├── homes.py                      # 独立 CODEX_HOME 初始化（--isolated 模式）与 [projects.*]/[tui.*] 保留
│   ├── shared_config.py              # 共享 config.toml 托管块同步、-c 覆盖与 VS Code 激活切换
│   ├── session_tagger.py             # <profile> - <原名称> 自动打标、notify 回调与 --strip 还原
│   ├── catalog.py                    # /models 同步与模型目录合并
│   ├── sessions_store.py             # 会话根目录发现、mtime 元数据缓存与过滤
│   ├── sessions.py                   # 跨 Profile 会话预览、恢复、合并、归位去重、迁移、重命名与统计
│   ├── probe.py                      # test 双协议探测与 --fix 自动修复默认模型
│   ├── launch.py                     # 启动 Codex（Unix exec 替换进程）与 VS Code
│   ├── help_text.py                  # 分组中英文双语帮助文案
│   └── completion.py                 # 动态补全候选与补全脚本输出
├── pyproject.toml                    # PEP 621 标准包元数据与 ruff lint 配置
├── platforms/
│   ├── unix/                         # 薄 POSIX sh 启动壳、安装/卸载脚本与补全
│   └── windows/                      # 薄 cmd 启动壳、安装/卸载脚本与 PowerShell 补全
└── tests/
    ├── unit/                         # 纯函数级单元测试
    ├── contract/                     # 与实现无关的跨平台黑盒契约测试
    └── integration/                  # 真实 Codex CLI + 本地 mock 服务冒烟测试
```

## 设计原则

- **单一核心、零外部依赖**：所有业务逻辑只维护 `src/codex_switcher/` 一份，仅依赖 Python 3.8+ 标准库。
- **薄启动壳**：`platforms/unix/bin/codex-switcher` 与 `platforms/windows/bin/codex-switcher.cmd` 只负责定位 Python 核心并转发参数。
- **进程与权限语义**：Unix 使用 `os.execvpe` 替换当前进程以保留 TTY / Ctrl-C / 退出码；敏感文件使用临时文件 + `os.replace` 原子写入并收紧权限为 `600`。
- **数据边界**：安装与卸载只操作启动器、核心模块目录、PATH / 补全配置与共享来源文件；用户 Profile TOML、`auth.json`、`config.toml`、`profiles/` 与会话均保留。
