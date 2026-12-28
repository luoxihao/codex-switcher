"""Detached Git candidates and bounded source views for model workers."""

from fnmatch import fnmatchcase
import os
from pathlib import Path
import shutil
import subprocess

from .agents import require
from .errors import SwitcherError

PRIVATE = (".env*", "*.pem", "*.p12", "*.key", "*.pfx", "id_rsa*", "id_ed25519*",
           ".npmrc", ".netrc", ".git", ".codex", ".csw", ".aws", ".ssh", "node_modules",
           "*credentials*", "*secret*", "auth.json", "*.private.*", "*.config.toml")


def git(root, *args, index=None, binary=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, env=env)
    if proc.returncode:
        raise SwitcherError(proc.stderr.decode(errors="replace").strip() or "Git 检查失败")
    return proc.stdout if binary else proc.stdout.decode().strip()


def project():
    return Path(git(Path.cwd(), "rev-parse", "--show-toplevel")).resolve()


def checkout(job):
    return Path(job["dir"]) / "work"


def prepare(job):
    root = Path(job["root"])
    work = checkout(job)
    if not work.exists():
        require("tree" not in job, "原工作区已丢失")
        git(root, "worktree", "add", "--detach", str(work), job["base"])
    require(git(work, "rev-parse", "HEAD") == job["base"], "工作区版本已变化")
    tree = snapshot(job)
    require(tree == job.get("tree", git(work, "rev-parse", "HEAD^{tree}")), "工作区已变化，请检查后新建任务")
    job["tree"] = tree


def snapshot(job):
    # Never alter either the user's index or the worker's staging area.
    work = checkout(job)
    index = Path(job["dir"]) / "index"
    require(git(work, "rev-parse", "HEAD") == job["base"], "检测到未经授权的提交")
    git(work, "read-tree", job["base"], index=index)
    git(work, "add", "-A", "--", ".", index=index)
    return git(work, "write-tree", index=index)


def changed(job, before, after, added=False):
    args = ["diff", "--no-renames", "--name-only", "-z"]
    if added:
        args.append("--diff-filter=A")
    data = git(checkout(job), *args, before, after, "--", binary=True)
    return [os.fsdecode(x) for x in data.split(b"\0") if x]


def allowed(path, patterns):
    return (not any(fnmatchcase(part.lower(), mask) for part in Path(path).parts for mask in PRIVATE)
            and any(fnmatchcase(path, pattern) for pattern in patterns))


def regular(root, path):
    item = root / path
    return item.is_file() and not item.is_symlink() and item.resolve() == item.absolute()


def protected_test(path):
    parts = Path(path.lower()).parts
    return (bool({"test", "tests", "__tests__", "spec"} & set(parts[:-1]))
            or any(fnmatchcase(parts[-1], mask) for mask in ("test.*", "test_*", "*_test.*", "*.test.*", "*.spec.*")))


def check_changes(job, agent, tree):
    before = job["tree"]
    delta = changed(job, before, tree)
    if agent.get("create_only"):
        require(set(delta) == set(changed(job, before, tree, added=True)), "只允许新增文件")
    for path in delta:
        require(allowed(path, agent.get("write", [])) and regular(checkout(job), path)
                and path not in job.get("protected", []), f"越权修改或删除 {path}")
    if agent.get("create_only"):
        job.setdefault("protected", []).extend(delta)
    job["tree"] = tree
    job["files"] = changed(job, job["base"], tree)


def review_context(job, selected):
    files = [p for p in job["files"] if p in selected]
    if not files:
        return ""
    require(len(files) <= 200, "审核涉及文件过多，请拆分任务")
    raw = git(checkout(job), "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv",
              job["base"], job["tree"], "--", *files, binary=True)
    text = raw[:24000].decode(errors="replace")
    if len(raw) > 24000:
        text += "\n[...diff truncated at 24 KB...]"
    return text


def patch(job):
    return git(checkout(job), "diff", "--no-ext-diff", "--binary", job["base"], job["tree"], "--", binary=True)


def apply(job):
    require(job["status"] == "passed", "仅允许应用已通过的任务")
    root = project()
    require(str(root) == job["root"] and git(root, "rev-parse", "HEAD") == job["base"], "项目或版本不匹配")
    require(not git(root, "status", "--porcelain"), "主工作区存在未提交修改")
    require(job.get("files") and job["tree"] == snapshot(job), "没有变更或候选补丁已变化")
    data = patch(job)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for flags in (["--check"], []):
        proc = subprocess.run(["git", "-C", str(root), "apply", *flags, "-"], input=data, capture_output=True, env=env)
        detail = proc.stderr.decode(errors="replace").strip()
        require(proc.returncode == 0, f"应用失败: {detail}" if detail else "应用失败")


def export_view(job, agent, target):
    """Export only approved text files. Never copy .git, links, binaries or ignored credentials."""
    work = checkout(job)
    paths = git(work, "ls-tree", "-r", "--name-only", "-z", job["tree"], binary=True)
    selected = {}
    total = 0
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        path = os.fsdecode(raw)
        if not allowed(path, agent.get("read", []) + agent.get("write", [])):
            continue
        if not regular(work, path):
            continue
        src = work / path
        with src.open("rb") as stream:
            head = stream.read(8192)
        if b"\0" in head:
            continue
        size = src.stat().st_size
        require(total + size <= 16 * 1024 * 1024, "选择的上下文超过 16 MiB，请缩小范围")
        data = src.read_bytes()
        if b"\0" in data:
            continue
        total += size
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target / path)
        selected[path] = data
    return selected


def import_view(job, agent, target, original):
    work = checkout(job)
    updated = []
    total = 0
    for path in original:
        require(regular(target, path), f"禁止删除或替换为链接 {path}")
    for item in target.rglob("*"):
        require(not item.is_symlink(), "禁止符号链接")
        if item.is_dir():
            continue
        path = item.relative_to(target).as_posix()
        require(regular(target, path) and item.stat().st_size <= 16 * 1024 * 1024, "异常输出文件")
        total += item.stat().st_size
        require(total <= 32 * 1024 * 1024, "输出超过 32 MiB")
        if item.read_bytes() == original.get(path):
            continue
        dest = work / path
        require(not protected_test(path) or (agent.get("create_only") and path not in original),
                "测试文件仅允许由 create_only 角色新增")
        require(allowed(path, agent.get("write", [])) and path not in job.get("protected", []),
                f"越权写入 {path}")
        require(dest.resolve() == dest.absolute() and
                (not dest.exists() or (path in original and not agent.get("create_only"))), f"禁止覆盖 {path}")
        updated.append(path)
    for path in updated:
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target / path, work / path)
    return updated
