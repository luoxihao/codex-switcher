# 会话管理与隔离

> 本文说明按 Profile 隔离的会话机制，以及如何用 `codex-switcher sessions` 跨 Profile 查看、筛选、迁移、重命名与删除会话。返回 [README](../../README.md)。

## 共享会话模式与自动前缀标识（v5.0+ 默认）

从 **v5.0.0** 起，所有供应商默认共用 `~/.codex`：
- 不同供应商创建的会话在 Codex 侧边栏**互相可见**；
- `csw` 会自动把第三方供应商以独立 ID（profile 名称、`requires_openai_auth = false`）同步到 `~/.codex/config.toml` 托管块，CLI 启动使用单进程 `-c` 覆盖，多终端并行运行不同供应商互不干扰；
- 通过 Codex `notify` 回调 + CLI 退出兜底，每条会话名称都会自动打上 `<profile> - <原名称>` 前缀（如 `opencode - 评估改动`、`codex-5288 - 创建 PDF`、`official - 查找算法`）。

如需批量补齐或还原前缀：

```sh
csw sessions tag                 # 预览待打标的会话
csw sessions tag --apply         # 批量补齐 <profile> - 前缀
csw sessions tag --strip --apply # 一键剥离前缀还原
```

从 v4.x 隔离模式升级后，可以把旧 `~/.codex/profiles/*/sessions/` 历史会话一键安全合并回共享目录：

```sh
csw sessions merge               # 默认预览（dry-run），不修改文件
csw sessions merge --apply       # 合并回 ~/.codex/sessions/ 并去重、自动打标
```

如仍希望某个窗口使用独立目录隔离模式，可传 `--isolated` 或设置 `CODEX_SWITCHER_ISOLATED_HOME=1`：

```sh
csw my-api --isolated
```

## 列出、搜索与 JSON 输出

`codex-switcher sessions` 会自动扫描官方主目录与全部独立 Profile 目录下的会话：

```sh
codex-switcher sessions                  # 列出全部 profile 的会话
codex-switcher sessions --profile my-api # 只看 my-api 的会话
codex-switcher sessions --search 网关    # 按主题、目录、ID、Provider 或 Profile 过滤
codex-switcher sessions --json           # 输出机器可读 JSON
codex-switcher sessions -p official      # 只看官方会话
```

输出包含时间、所属 Profile、会话 ID、Provider、大小、所属目录和主题。

## 自动归位与去重（`organize`）

升级到隔离模式前留下的旧第三方会话（还在 `official` 目录下），以及跨目录重复的会话 ID，可以用 `sessions organize` 一键整理：

```sh
codex-switcher sessions organize         # 默认只预览（dry-run），不修改任何文件
codex-switcher sessions organize --apply # 确认无误后执行归位与去重
codex-switcher sessions organize --json  # 机器可读输出
```

去重时默认保留文件**更大**（大小相同则取**更新**）的那一份；归位时只迁移 `model_provider` 能唯一匹配到现有 Profile 的会话。

## 预览会话内容（`show`）与一键恢复（`resume`）

从 v4.4.0 起，`sessions` 自动兼容新版 Codex（`response_item`）与旧版格式，列表「主题」列会跳过 `<environment_context>` 等系统上下文并展示首条真实提问；想进一步查看前后聊了什么，用 `sessions show`：

```sh
csw sessions show 01a2a080                 # 预览元数据 + 前后对话内容（默认 6 条）
csw sessions show 01a2a156 -p opencode -n 10  # 多副本消歧并展示更多消息
```

`sessions show / resume / copy / move / rename / remove` 均支持 **UUID 短前缀**（例如前 8 位），不必每次复制完整 36 位 ID：

```sh
csw sessions resume 01a2a080                 # 自动定位所属 profile 并恢复
csw sessions resume --last                   # 自动恢复所有 profile 里最新一条会话
csw sessions resume 01a2a156 -p opencode     # 同 ID 多副本时用 --profile 显式消歧
```

当短前缀或同 UUID 在多个 profile 中命中多条记录时，会列出所有候选（Profile、大小、时间、主题）并中止，防止误操作。

## 跨 Profile 复制 / 移动会话

当某个供应商额度用完或想换模型接着聊某条会话时，可以用 `copy`（保留原会话）或 `move`（移动）把会话迁到另一个 Profile（支持 `official`）：

```sh
codex-switcher sessions copy 01a2a080 loctek_gate
codex-switcher sessions move 01a2a080 official
codex-switcher sessions move 01a2a156 loctek_gate --profile official
```

迁移时会自动复制自定义主题文件（`*.jsonl.name`）、更新 `session_meta.payload.model_provider` 与目标 `state_5.sqlite` 中的 `threads.model_provider`，随后直接恢复即可：

```sh
codex-switcher sessions resume 01a2a080
```

## 删除与重命名会话

```sh
codex-switcher sessions remove <会话ID>
codex-switcher sessions rm <会话ID>
codex-switcher sessions rename <会话ID> 新的主题
codex-switcher sessions rename <会话ID>          # 清除自定义名称
```

以上命令均支持跨官方与所有独立 Profile 目录自动定位会话。

## 会话统计

按 Profile 与 Provider 两个维度汇总全部会话的数量、体积与时间范围：

```sh
codex-switcher stats
```
