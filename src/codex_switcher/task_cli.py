"""Command-line surface for user-configured roles, workflows and task reports."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import shutil
import sys

from . import agents, tasks
from .agents import name, require
from .errors import SwitcherError
from .profiles import list_profile_models, list_profiles
from .task_workspace import apply, patch, project


def output(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def setup():
    profiles = ["official"] + list_profiles()
    for i, profile in enumerate(profiles, 1):
        print(i, profile)
    index = int(input("选择 Profile 编号 / Profile number: "))
    require(1 <= index <= len(profiles), "无效编号")
    profile = profiles[index - 1]
    if profile != "official":
        try:
            print(", ".join(list_profile_models(profile)))
        except SwitcherError:
            pass
    agent = {"profile": profile}
    model = input("模型名（留空沿用默认） / Model: ").strip()
    if model:
        agent["model"] = model
    for field in ("read", "write"):
        value = input(f"{field} 文件范围，逗号分隔（留空不授权） / Patterns: ")
        agent[field] = [p.strip() for p in value.split(",") if p.strip()]
    return agent


def parse_registry(command, args):
    section = command + "s"
    parser = argparse.ArgumentParser(prog=f"csw {command}")
    options = ["list", "add", "edit", "remove", "test", "path"]
    if command == "agent":
        options.append("setup")
    parser.add_argument("action", choices=options)
    parser.add_argument("name", nargs="?")
    parser.add_argument("--project", action="store_true", help="当前 Git 项目的用户级覆盖配置")
    parser.add_argument("--config", help="JSON object or @file")
    parser.add_argument("--profile")
    parser.add_argument("--model")
    parser.add_argument("--read", action="append")
    parser.add_argument("--write", action="append")
    parser.add_argument("--prompt")
    parser.add_argument("--timeout", type=int)
    parser.add_argument("--create-only", action="store_true", default=None)
    parser.add_argument("--parallel", type=int, help="并发上限")
    parser.add_argument("--steps", nargs="+")
    parser.add_argument("--repair")
    parser.add_argument("--max-retries", type=int)
    parser.add_argument("--argv", nargs=argparse.REMAINDER, help="本地测试程序和参数，放在最后")
    opts = parser.parse_args(args)
    root = project() if opts.project else None
    path = agents.config_path(root)
    if opts.action == "path":
        print(path)
        return 0
    config = agents.registry(root)
    if opts.action == "list":
        output(config[section])
        return 0
    role = name(opts.name or (input("角色名称 / Role: ").strip() if opts.action == "setup" else None))
    data = agents.load(path) if path.exists() else {}
    local = data.setdefault(section, {})
    exists = role in config[section]
    if opts.action == "test":
        require(exists, "未找到配置")
        workflow = {"steps": [role]} if command == "agent" else config[section][role]
        agents.plan(config, workflow)
        print("本地配置检查通过 / Local preflight passed (offline)")
        return 0
    if opts.action == "remove":
        require(role in local, "当前配置层没有该名称")
        del local[role]
    else:
        if opts.action == "edit":
            require(exists, "未找到配置")
        else:
            require(role not in local, "名称已存在，请使用 edit")
        if opts.action == "setup":
            value = setup()
        elif opts.config:
            value = agents.load(Path(opts.config[1:])) if opts.config.startswith("@") else json.loads(opts.config)
            require(isinstance(value, dict), "需要 JSON 对象")
        else:
            value = dict(config[section][role]) if opts.action == "edit" else {}
        for key in ("profile", "model", "read", "write", "timeout", "prompt", "create_only",
                    "steps", "repair", "max_retries", "argv"):
            if getattr(opts, key) is not None:
                value[key] = getattr(opts, key)
        if opts.argv is not None:
            value.setdefault("executor", "shell")
        if command == "agent":
            agents.validate(value)
        else:
            agents.plan(config, value)
        local[role] = value
        if opts.parallel is not None:
            agents.check_int(opts.parallel, 1, 32, "parallel")
            data["parallel"] = opts.parallel
    agents.save(path, data)
    print(path)
    return 0


def stats(opts):
    groups = defaultdict(list)
    for job in tasks.jobs():
        if opts.project and job["root"] != str(project()):
            continue
        for row in job["runs"]:
            key = {"day": job["created"][:10], "month": job["created"][:7], "project": job["root"],
                   "role": row["role"], "profile": row.get("profile", row["executor"]),
                   "model": row.get("model", "(default)")}[opts.group]
            groups[key].append(row)
    output({key: tasks.usage(rows) for key, rows in groups.items()})


def parse_task(args):
    parser = argparse.ArgumentParser(prog="csw task")
    subs = parser.add_subparsers(dest="action", required=True)
    run = subs.add_parser("run", help="在干净 Git 项目的独立工作区运行")
    run.add_argument("prompt", nargs="?", default="")
    target = run.add_mutually_exclusive_group(required=True)
    target.add_argument("--workflow")
    target.add_argument("--agent")
    target.add_argument("--profile", help="一次性只读角色")
    run.add_argument("--read", action="append")
    run.add_argument("--model")
    run.add_argument("--bind", action="append", default=[], metavar="ROLE=PROFILE")
    run.add_argument("--background", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    subs.add_parser("list")
    stat = subs.add_parser("stats")
    stat.add_argument("--group", choices=["profile", "model", "project", "day", "month", "role"], default="role")
    stat.add_argument("--project", action="store_true")
    for cmd in ("report", "status", "cancel", "stop", "logs", "resume", "retry", "diff", "apply", "clean"):
        sub = subs.add_parser(cmd)
        sub.add_argument("id")
        if cmd in ("resume", "retry"):
            sub.add_argument("--background", action="store_true")
        if cmd == "clean":
            sub.add_argument("--yes", action="store_true")
    opts = parser.parse_args(args)
    action = opts.action
    if action == "run":
        root = project()
        config = agents.registry(root)
        if opts.workflow:
            require(opts.workflow in config["workflows"], "工作流不存在")
            workflow = config["workflows"][opts.workflow]
        else:
            if opts.profile:
                config["agents"]["once"] = {"profile": opts.profile, "read": opts.read or []}
            workflow = {"steps": [opts.agent or "once"]}
        require(opts.profile or not opts.read, "--read 仅用于一次性 Profile")
        if opts.model:
            require(not opts.workflow, "--model 需要单个角色")
            role = opts.agent or "once"
            require(role in config["agents"], "角色不存在")
            config["agents"][role]["model"] = opts.model
        overrides = {}
        for item in opts.bind:
            require("=" in item, "--bind 格式应为 ROLE=PROFILE")
            role_key, profile_val = item.split("=", 1)
            require(role_key.strip() and profile_val.strip(), "--bind 格式应为 ROLE=PROFILE")
            overrides[role_key.strip()] = profile_val.strip()
        require(not (opts.model and overrides), "--bind 和 --model 不能同时指定")
        plan = agents.plan(config, workflow, overrides)
        if opts.dry_run:
            output(plan)
            return 0
        return tasks.start(tasks.create(root, plan, opts.prompt), opts.background)
    if action == "list":
        output([tasks.report(j) for j in tasks.jobs()])
        return 0
    if action == "stats":
        stats(opts)
        return 0
    job = tasks.get(opts.id)
    folder = Path(job["dir"])
    if action in ("report", "status"):
        output(tasks.report(job, action == "report"))
    elif action in ("cancel", "stop"):
        require(job["status"] in ("queued", "running", "waiting"), "任务未在运行")
        (folder / "cancel").touch()
    elif action == "logs":
        for path in sorted(folder.glob("*.log")):
            with path.open(encoding="utf-8", errors="replace") as stream:
                shutil.copyfileobj(stream, sys.stdout)
    elif action == "retry":
        require(str(project()) == job["root"], "请在原项目运行")
        return tasks.start(tasks.create(project(), job["plan"], job["prompt"]), opts.background)
    elif action == "resume":
        require(str(project()) == job["root"], "请在原项目运行")
        return tasks.start(job, opts.background, resume=True)
    elif action == "diff":
        require("tree" in job and job["status"] != "cleaned", "没有可用补丁")
        sys.stdout.buffer.write(patch(job))
    elif action == "apply":
        apply(job)
    elif action == "clean":
        require(opts.yes, "清除候选工作区需要 --yes，报告将保留")
        tasks.cleanup(job)
    return 0


def dispatch(command, args):
    try:
        if command == "task":
            return parse_task(args)
        return parse_registry(command, args)
    except (ValueError, OSError, EOFError, TypeError) as exc:
        raise SwitcherError(f"任务配置或输入无效 {exc}") from exc
