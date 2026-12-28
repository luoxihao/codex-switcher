"""User-owned agent registry. Never load executable settings from a checkout."""

import hashlib
import json
from pathlib import Path
import re
import shutil

from .errors import SwitcherError, write_text_atomic
from .paths import find_codex, get_codex_home
from .profiles import list_profiles

FIELDS = {
    "executor", "argv", "profile", "model", "reasoning_effort", "prompt",
    "read", "write", "create_only", "timeout", "max_retries", "fallback",
    "max_parallel", "budget", "input_rate", "output_rate",
}


def require(condition, message):
    if not condition:
        raise SwitcherError(message)


def name(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w][\w.-]{0,79}", value), "名称无效")
    return value


def state():
    return get_codex_home().resolve() / "csw-tasks"


def config_path(root=None):
    if root is None:
        return state() / "config.json"
    key = hashlib.sha256(str(root).encode()).hexdigest()
    return state() / "projects" / (key + ".json")


def load(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(data, dict), "预期 JSON 对象")
    return data


def save(path, data):
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def registry(root=None):
    result = {"agents": {}, "workflows": {}, "parallel": 3}
    for path in [config_path()] + ([config_path(root)] if root else []):
        if not path.exists():
            continue
        data = load(path)
        require(not data.keys() - result.keys(), "未知配置项")
        for section in ("agents", "workflows"):
            rows = data.get(section, {})
            require(isinstance(rows, dict), "配置必须是对象")
            result[section].update(rows)
        if "parallel" in data:
            check_int(data["parallel"], 1, 32, "parallel")
            result["parallel"] = min(result["parallel"], data["parallel"]) if root and path == config_path(root) else data["parallel"]
    return result


def check_int(value, low, high, label):
    require(type(value) is int and low <= value <= high, f"{label} 允许范围 {low}..{high}")


def validate(agent, probe=False):
    require(isinstance(agent, dict) and not agent.keys() - FIELDS, "Agent 配置包含未知字段")
    kind = agent.get("executor", "codex")
    require(kind in ("codex", "command", "shell"), "未知执行器")
    for key in ("model", "reasoning_effort", "prompt", "fallback", "profile"):
        if key in agent:
            require(isinstance(agent[key], str) and agent[key].strip(), f"{key} 不能为空")
    for key in ("read", "write", "argv"):
        items = agent.get(key, [])
        require(isinstance(items, list) and all(isinstance(x, str) and x and "\0" not in x for x in items),
                f"{key} 需要字符串数组")
        if key != "argv":
            for item in items:
                require(not Path(item).is_absolute() and ".." not in Path(item).parts and "\\" not in item,
                        "请使用项目内相对路径")
    if kind == "codex":
        profile = name(agent.get("profile"))
        require(profile == "official" or profile in list_profiles(), f"不存在 Profile {profile}")
        require("argv" not in agent, "Codex 执行器不接受自定义命令")
        if probe:
            find_codex()
    else:
        require(agent.get("argv"), "需要 argv 数组")
        require(not {"profile", "model", "reasoning_effort"} & agent.keys(), "本地命令不接受 Profile 参数")
        if probe:
            require(shutil.which(agent["argv"][0]), "找不到执行程序 " + agent["argv"][0])
    if kind == "shell":
        require(not agent.get("write") and "fallback" not in agent, "测试命令只做检查，不能授权写入或切换模型")
    for key, low, high in [("timeout", 1, 86400), ("max_retries", 0, 10), ("max_parallel", 1, 32),
                           ("budget", 1, 10**12)]:
        if key in agent:
            check_int(agent[key], low, high, key)
    for key in ("input_rate", "output_rate"):
        if key in agent:
            require(type(agent[key]) in (int, float) and 0 <= agent[key] < 1e12, "无效计价")
    require(type(agent.get("create_only", False)) is bool, "create_only 应为布尔值")
    if "fallback" in agent:
        name(agent["fallback"])


def plan(config, workflow, overrides=None):
    """Resolve and freeze only referenced roles, including explicitly authorized backups."""
    require(isinstance(workflow, dict) and not workflow.keys() - {"steps", "repair", "max_retries"},
            "工作流包含未知字段")
    steps = workflow.get("steps")
    require(isinstance(steps, list) and steps, "工作流需要 steps 数组")
    result = {"steps": [], "agents": {}, "parallel": config["parallel"],
              "max_retries": workflow.get("max_retries", 3)}
    check_int(result["max_retries"], 0, 10, "max_retries")
    overrides = overrides or {}

    def resolve(role, chain=()):
        name(role)
        require(role not in chain, "备用角色循环引用")
        require(role in config["agents"], f"未配置角色 {role}")
        if role in result["agents"]:
            return result["agents"][role]
        require(isinstance(config["agents"][role], dict), "角色配置必须是对象")
        agent = dict(config["agents"][role])
        if role in overrides:
            agent["profile"] = overrides[role]
            agent.pop("model", None)
            agent.pop("fallback", None)
        validate(agent, probe=True)
        agent.setdefault("executor", "codex")
        if agent["executor"] == "codex" and agent["profile"] != "official":
            from .paths import get_profile_config_path
            path = get_profile_config_path(get_codex_home(), agent["profile"])
            agent["profile_revision"] = hashlib.sha256(path.read_bytes()).hexdigest()
        result["agents"][role] = agent
        if "fallback" in agent:
            backup = resolve(agent["fallback"], chain + (role,))
            require(
                set(backup.get("read", [])) == set(agent.get("read", []))
                and set(backup.get("write", [])) == set(agent.get("write", []))
                and bool(backup.get("create_only", False)) == bool(agent.get("create_only", False)),
                "备用角色必须使用相同文件权限",
            )
            require(backup["executor"] != "shell", "测试命令不能用作备用模型")
        return agent

    checking = False
    for row in steps:
        step = {"agent": row} if isinstance(row, str) else row
        require(isinstance(step, dict) and not step.keys() - {"agent", "review"}
                and type(step.get("review", False)) is bool, "无效步骤")
        agent = resolve(step.get("agent"))
        if step.get("review"):
            require(not agent.get("write") and agent["executor"] != "shell", "审核角色必须只读")
        if "repair" in workflow:
            checking |= bool(step.get("review")) or agent["executor"] == "shell"
            require(not (checking and agent.get("write")), "修复循环中写入步骤必须在检查步骤之前")
        result["steps"].append(step)
    if "repair" in workflow:
        require(checking, "修复工作流至少需要一项测试或审核")
        repair = resolve(workflow["repair"])
        require(repair.get("write") and repair["executor"] != "shell", "修复角色需要指定写入范围")
        result["repair"] = workflow["repair"]
    require(not overrides.keys() - result["agents"].keys(), "覆盖了未使用的角色")
    return result
