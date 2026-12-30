# Agent 与本地任务

在可信的、已有提交且干净的 Git 项目中运行。需要 Python 3.8+、Git 和相应执行程序。
各任务从当前 HEAD 创建独立的 detached worktree。任务内按工作流顺序执行，任务间允许并发。
前台执行返回 JSON，成功退出码为 0，失败时查看 status、error 和最后一步摘要。

## 纯本地测试

```sh
csw agent add check --project --argv npm run check
csw agent add unit --project --argv npm test
csw workflow add verify --project --steps check unit
csw task run --workflow verify --dry-run
csw task run --workflow verify --background
```

把 --argv 放在最后，随后每个参数都会原样传入进程。Git 不会复制 node_modules 等忽略文件。
可在工作流内安排可信的依赖准备命令。shell 步骤的 CSW_PROJECT_ROOT 指向源项目，
可从中复制已安装的本地依赖。禁止把模型输出作为命令运行。使用可信仓库和测试脚本，
测试进程拥有当前用户的系统权限。对于未经信任的代码，请在独立容器或虚拟机运行整个任务。

## 配置模型

```sh
csw list
csw agent setup developer
csw agent setup auditor
csw agent edit developer --prompt '按验收要求修改实现，保留现有接口'
csw agent edit auditor --prompt '核对改动、回归风险和验收要求'
csw agent test developer
csw agent list
```

setup 从本机读取 Profile 列表和可用的模型目录。模型可以留空沿用 Profile 默认。
agent test 和 workflow test 只检查配置、引用及可执行文件，均不向模型发请求。
多个角色可以共用同一个 Profile。要删除当前配置层的角色可执行 `csw agent remove NAME`。

为 developer 选择所需实现文件的 write 范围，read 加入只读参考。
auditor 仅配置 read，范围必须包含所有候选变更。写入范围也能读取。
需要新增测试时，另设角色并配置 `--create-only --write 'tests/*.test.js'`。
下面的流程引用前面的 unit 角色，在当前项目创建。

```sh
csw workflow add dev --project --config '{"steps":["developer","unit",{"agent":"auditor","review":true}],"repair":"developer","max_retries":3}'
csw workflow test dev --project
csw task run --workflow dev --dry-run
csw task run --workflow dev '任务目标及验收条件'
```

单次替换 Profile 可追加 `--bind developer=PROFILE`，可重复指定。此时沿用新 Profile 默认模型，
暂时禁用被替换角色的备用配置。单个角色也可用 `csw task run --agent NAME --model MODEL '说明'`。
临时只读任务使用 `csw task run --profile PROFILE --read 'src/*.py' '概括模块职责'`。
执行模型任务可能向选定的服务传送代码、指令、审核差异和脱敏后的失败摘要，并产生费用。
请在运行前检查 Profile 地址、文件范围和项目内容。

## 配置边界

- 全局和项目设置都保存在本机用户的 CODEX_SWITCHER_CODEX_HOME 下，默认 ~/.codex/csw-tasks。
  用 `csw agent path` 或 `csw agent path --project` 定位配置。项目按仓库绝对路径区分。
  仓库内的配置文件不会被自动执行。项目同名角色整体替换全局角色，命令行覆盖仅对当前任务有效。
- 配置是 JSON，也可用 `--config @file.json` 传入单个角色或工作流对象。edit 配合 --config 会整体替换。
  全局 parallel 默认 3，项目只可降低。可在 agent add 或 edit 时用 --parallel 设置。
- 不要把凭据写入提示词、argv 或任务配置。模型沿用已有认证。临时视图从明确选中的文本文件生成，
  排除常见凭据文件、链接、.git 和 node_modules。路径采用相对仓库根目录的 fnmatch 规则，星号可跨目录。
  单次输入上限 16 MiB，输出目录上限 32 MiB。现有常见测试路径禁止覆盖。
  create_only 角色仅可新增文件，新增后锁定该文件。任务禁用删除文件。
- 文件筛选和 Git 工作区用于控制候选修改范围，不能代替操作系统沙箱。Codex CLI 使用
  read-only 或 workspace-write 与 --ephemeral。用户配置的外部工具、网络、插件和本地进程仍可能访问额外资源。
  日志仅做常见凭据脱敏，不能保证识别全部隐私信息。确认安全后再分享。

## 角色字段

| 字段 | 行为 |
| --- | --- |
| executor | codex 默认调用 Codex CLI。command 在筛选后的副本中运行可信命令，通过 stdin 接收任务。shell 在完整候选工作区运行测试，以退出码判断成败 |
| profile、model、reasoning_effort | 仅 codex 使用，profile 必填 |
| argv | command 和 shell 的程序与参数数组，不经过 shell 拼接 |
| prompt、read、write、create_only | 角色说明、可读范围、可写范围和仅新增开关。模型默认没有项目文件 |
| timeout、max_parallel | 单次执行秒数和角色并发上限，默认 1800 秒和 3 |
| max_retries、fallback | 模型服务异常重试和备用角色名。默认 0 次且不切换。仅明确指定后，在限流、服务不可用等情况使用文件权限一致的备用角色 |
| budget | 单任务该角色的 Token 阈值。在每次调用前后检查，无法中途截断供应商计费。超限或返回用量未知时停止 |
| input_rate、output_rate | 每百万输入、输出 Token 的计价，单位由用户统一。费用为估算，未配置或未返回用量时单独统计未知次数 |

## 修复与验收

带 repair 的工作流中，写入步骤排在检查之前。测试失败或审核要求修改时，修复角色接收错误摘要，
随后重新执行第一项检查及其后的步骤。默认最多三轮，相同失败连续出现提前停止。
缺依赖、超时、越权修改和审核阻断均停止。审核角色需只读并输出 JSON，例如
`{"verdict":"pass","summary":"核对通过"}`。可用 verdict 为 pass、changes、block，无法解析时停止。
自定义命令的审核结果写到标准输出，标准错误应留空。

| 命令 | 用途 |
| --- | --- |
| csw task list | 查询任务 ID 和状态 |
| csw task status ID | 摘要和当前角色 |
| csw task logs ID | 查看已结束步骤的本地日志 |
| csw task report ID | 每次执行的结果、耗时、费用和候选文件 |
| csw task stats --group role | 支持 role、profile、model、project、day、month。时间按任务创建时 UTC 计算，可加 --project |
| csw task cancel ID | 停止任务，stop 为别名 |
| csw task resume ID | 使用原计划恢复未完成步骤，校验 HEAD 和候选状态。中断的步骤可能再次执行 |
| csw task retry ID | 按原计划从当前干净 HEAD 新建任务 |
| csw task diff ID | 查看候选补丁 |
| csw task apply ID | 手动应用已通过的补丁，要求原项目干净且仍在原 HEAD，不提交或推送 |
| csw task clean ID --yes | 移除候选工作区，丢弃未应用的候选内容，保留记录和日志 |

后台任务由本机独立进程运行，不会自动唤醒聊天。重启后请先核对状态及残留进程再恢复。

## 配套 Agent Skill 与安装

`codex-switcher` 内置一份面向编码 Agent 的配套 Skill（`codex-switcher/SKILL.md` 及 `scripts/csw_call.py` 自定义 prompt 探测脚本，统一覆盖工作流编排与 `csw test` / HTTP 双协议实测）：

- 使用 `sh install.sh`、`install.ps1` 或 `.deb`（`sh scripts/build-deb.sh` 构建）安装时，会自动将 Skill 安装到 `~/.codex/skills/codex-switcher/SKILL.md`（设置 `CODEX_SWITCHER_NO_SKILL=1` 可跳过）。
- 使用 `pip install` 安装 wheel，或希望同步安装到 Claude Code / 通用 Agents 目录时，可随时执行：
  ```sh
  csw skill install                 # 安装到 ~/.codex/skills/codex-switcher
  csw skill install --target all    # 同时安装到 ~/.codex、~/.claude、~/.agents 的 skills 目录
  csw skill path                    # 查看内置与目标路径状态
  csw skill uninstall               # 卸载 Skill
  ```
