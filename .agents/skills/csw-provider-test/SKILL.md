---
name: csw-provider-test
description: >-
  Use this skill when an agent needs to inspect, probe, or invoke providers configured
  in codex-switcher (csw) to run connectivity checks, custom prompt tests, protocol
  compatibility checks (/responses vs /chat/completions), model comparisons, or
  end-to-end Codex CLI tests without exposing API keys.
---

# codex-switcher Provider Testing (`csw-provider-test`)

使用 `codex-switcher`（简写 `csw`）中已配置的供应商进行只读探测、自定义 prompt 实测与端到端测试。**全程禁止读取、打印或回显任何明文 API Key。**

## 环境入口

优先使用已安装的 `csw`；如果 `csw` 不在 `PATH` 或无法定位核心库，在仓库根目录改用：

```sh
PYTHONPATH=src python3 -m codex_switcher <args...>
```

下文命令统一用 `csw` 表示，必要时按上述方式替换。

## 工作流

### 1. 发现可用 Provider（只读、脱敏）

先确认本机有哪些可用 profile、模型目录与 Key 状态（`list --json` 与 `show --json` 均自动脱敏）：

```sh
csw list --json
csw show <profile> --json
csw doctor <profile> --json
```

若 `key_ok` 为 `false` 或缺少 `base_url`，停止对该 profile 发请求并直接报告原因。

### 2. 快速双协议连通性探测（`csw test`）

用于检查 `/models`、`/responses` 与 `/chat/completions` 回退状态及延迟（固定 prompt `"Reply OK only."`）：

```sh
# 探测全部或单个 profile（推荐加 --json 便于解析）
csw test --json
csw test <profile> --json

# 并发探测该 profile 模型目录内的全部模型
csw test <profile> --all-models --json
```

- 仅在用户**明确允许修改默认模型**时才使用 `--fix`（会将不可用的默认模型切换为最快可用 `/responses` 模型）。
- 若响应结果表示 `responses_ok: false` 且 `chat_ok: true`，明确标注：**仅支持 `/chat/completions`，Codex 直连 `/responses` 无法使用**。

### 3. 发送自定义 Prompt 实测 / 多供应商对比

需要向某个或全部 provider 发送自定义测试 prompt、验证输出质量、推理能力或流式/非流式兼容性时，使用配套零依赖脚本 [csw_call.py](./scripts/csw_call.py)：

```sh
# 列出可用 profile（JSON）
python3 .agents/skills/csw-provider-test/scripts/csw_call.py --list --json

# 调用单个 profile（默认 auto：先试 /responses，失败回退 /chat/completions）
python3 .agents/skills/csw-provider-test/scripts/csw_call.py <profile> \
  --prompt "请只回复 JSON：{\"status\":\"ok\"}" \
  --max-tokens 128 \
  --json

# 指定模型、系统提示词、协议与超时
python3 .agents/skills/csw-provider-test/scripts/csw_call.py <profile> \
  --model <model-name> \
  --system "你是严格的测试助手。" \
  --prompt-file /path/to/prompt.txt \
  --api responses \
  --timeout 45 \
  --json

# 从 stdin 读取 prompt 并对比全部已配置 profile
echo "用一句话解释幂等性" | python3 .agents/skills/csw-provider-test/scripts/csw_call.py --all --stdin --json
```

脚本复用 `codex_switcher` 的配置解析与 HTTP 客户端（支持 `experimental_bearer_token`、`env_key`、`http_headers` 与流式 SSE 回退），且会对错误体中的 Key 做脱敏替换。

### 4. 端到端 Codex CLI Agent 测试（可选，默认强制 `--isolated`）

当测试目标不是单次 API 响应，而是验证某 provider 在真实 Codex CLI 中的工具调用、文件读写或指令遵循能力时，通过 `csw` 透传原生 Codex 非交互命令。

**默认必须隔离会话，严禁污染用户的共享 `~/.codex` 会话历史与侧边栏**：`--isolated` 必须紧跟在 `<profile>` 之后（或显式设置 `CODEX_SWITCHER_ISOLATED_HOME=1`）：

```sh
csw <profile> --isolated exec "只读取 README.md 并总结前三条要点，不要修改文件。"
```

仅当用户**明确要求写入共享会话列表**时，才可省略 `--isolated` 或传 `--shared`。

> 注：前面的 `csw test` 与 `csw_call.py` 只直接发起 HTTP 请求，完全不会创建或修改任何 Codex 会话。

## 验证与汇报

- **会话隔离检查**：如使用了 `csw <profile> exec`，确认命令紧跟 `--isolated`（或已设置 `CODEX_SWITCHER_ISOLATED_HOME=1`），未污染共享会话。
- **安全检查**：确认命令与输出中未包含任何真实 API Key 或 `Authorization` 头。
- **结果校验**：检查退出码（`0` 表示全部请求成功）与 JSON 中每个条目的 `ok`、`status`、`api_used`、`fallback_from` 字段。
- **汇报格式**：用简洁表格汇总以下字段，并对异常或协议回退给出原因：
  - `profile`
  - `model`
  - `api_used`（若发生回退，注明 `responses -> chat/completions`）
  - `status`
  - `latency_ms`
  - 输出摘要或脱敏后的错误信息
