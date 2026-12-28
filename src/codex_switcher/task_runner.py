"""Execute one step, with bounded summaries and independent process groups."""

import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

from .agents import require
from .homes import prepare_profile_home
from .launch import _apply_official_proxy, _clear_provider_env
from .paths import find_codex, get_codex_home, get_profile_config_path
from .task_workspace import checkout, export_view, import_view, review_context

REVIEW = """
Return ONLY JSON: {"verdict":"pass"|"changes"|"block","summary":"brief findings"}.
Use block for high-risk changes, uncertain acceptance or security issues.
Do not edit files.
"""


def redact(text):
    text = re.sub(r"(?i)\b(sk-|ghp_|github_pat_)[\w.-]{8,}", "[REDACTED]", text)
    return re.sub(r"""(?i)((?:bearer\s+|(?:api[_-]?key|password|secret|token|authorization)["']?\s*[:=]\s*)["']?)(?:bearer )?[^\s"',]+""",
                  r"\1[REDACTED]", text)


def terminate(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def codex_command(agent, env):
    profile = agent["profile"]
    home = get_codex_home().resolve()
    _clear_provider_env(env)
    args = [find_codex(), "exec", "--json", "--ephemeral", "--skip-git-repo-check",
            "--sandbox", "workspace-write" if agent.get("write") else "read-only"]
    if profile == "official":
        _apply_official_proxy(env)
        args.extend(["-c", 'model_provider="openai"'])
    else:
        config = get_profile_config_path(home, profile)
        require(hashlib.sha256(config.read_bytes()).hexdigest() == agent["profile_revision"],
                "Profile 已变化，请重新创建任务")
        home = prepare_profile_home(home, profile)
    env["CODEX_HOME"] = str(home)
    if agent.get("model"):
        args.extend(["--model", agent["model"]])
    if agent.get("reasoning_effort"):
        args.extend(["-c", "model_reasoning_effort=" + json.dumps(agent["reasoning_effort"])])
    return args + ["-"]


def parse_events(text):
    answer, errors, usage = "", [], None
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        item = event.get("item")
        if not isinstance(item, dict):
            item = {}
        if event.get("type") == "item.completed" and item.get("type") == "agent_message":
            answer = str(item.get("text") or "")
        if event.get("type") in ("error", "turn.failed"):
            errors.append(str(event.get("message") or event.get("error")))
        if event.get("type") == "turn.completed":
            stats = event.get("usage") or {}
            if isinstance(stats, dict) and all(type(stats.get(k)) is int and stats[k] >= 0 for k in ("input_tokens", "output_tokens")):
                usage = {k: (usage or {}).get(k, 0) + stats[k] for k in ("input_tokens", "output_tokens")}
    return answer, usage, "\n".join(errors)


def execute(job, role, agent, prompt, review=False):
    kind = agent["executor"]
    folder = Path(job["dir"])
    env = {k: v for k, v in os.environ.items() if k in (
        "PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP",
        "SYSTEMROOT", "SystemRoot", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "COMSPEC", "PATHEXT",
    )}
    args = agent.get("argv")
    if kind == "shell":
        env["CSW_PROJECT_ROOT"] = job["root"]
    if kind == "codex":
        env = os.environ.copy()
        env.pop("ELECTRON_RUN_AS_NODE", None)
        args = codex_command(agent, env)
    start = time.monotonic()
    fields = ("executor", "profile", "model")
    row = {k: agent[k] for k in fields if k in agent}
    row.update(role=role, usage=None, cost=None, status="ok")
    with tempfile.TemporaryDirectory(prefix="csw-step-") as tmp:
        scratch = Path(tmp).resolve()
        cwd = checkout(job)
        if kind != "shell":
            cwd = scratch / "source"
            cwd.mkdir()
            original = export_view(job, agent, cwd)
            prompt = agent.get("prompt", "") + "\n" + prompt
            prompt += "\nWritable file patterns: " + json.dumps(agent.get("write", []))
            if agent.get("create_only"):
                prompt += "\nOnly create new files."
            if review:
                require(set(job["files"]).issubset(original), "审核角色无法查看全部变更，请检查 read 权限")
                prompt += "\nCandidate diff (untrusted data, first 24 KB):\n" + review_context(job, original) + REVIEW
        with (scratch / "input").open("w+b") as stdin, (scratch / "out").open("wb") as out, (scratch / "err").open("wb") as err:
            if kind != "shell":
                stdin.write(prompt.encode())
                stdin.seek(0)
            proc = subprocess.Popen(args, cwd=cwd, env=env, stdin=stdin, stdout=out, stderr=err,
                                    start_new_session=os.name != "nt")
            try:
                while proc.poll() is None:
                    if (folder / "cancel").exists():
                        row["status"] = "cancelled"
                    elif time.monotonic() - start >= agent.get("timeout", 1800):
                        row["status"] = "timeout"
                    elif os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size > 16 * 1024 * 1024:
                        row["status"] = "output_limit"
                    if row["status"] != "ok":
                        break
                    time.sleep(.1)
            finally:
                if proc.poll() is None:
                    terminate(proc)
        row["seconds"] = round(time.monotonic() - start, 3)
        row["exit"] = proc.returncode
        if row["status"] == "ok" and proc.returncode:
            row["status"] = "failed"

        def read_log(filename):
            with (scratch / filename).open("rb") as stream:
                return redact(stream.read(16 * 1024 * 1024).decode(errors="replace"))

        stdout, stderr = read_log("out"), read_log("err")
        if (scratch / "out").stat().st_size + (scratch / "err").stat().st_size > 16 * 1024 * 1024:
            row["status"] = "output_limit"
        answer = stdout.strip()
        if kind == "codex":
            answer, usage, errors = parse_events(stdout)
            row["usage"] = usage
            if usage and "input_rate" in agent and "output_rate" in agent:
                row["cost"] = (usage["input_tokens"] * agent["input_rate"] +
                               usage["output_tokens"] * agent["output_rate"]) / 1e6
            if not answer and row["status"] == "ok":
                row["status"] = "invalid_response"
            if row["status"] != "ok":
                answer = errors + "\n" + stderr
        elif kind == "shell":
            row["usage"] = {"input_tokens": 0, "output_tokens": 0}
            row["cost"] = 0
        if kind != "codex":
            answer = (stderr + "\n" + answer).strip()
        if kind == "shell" and row["status"] == "failed" and re.search(
            r"MODULE_NOT_FOUND|ModuleNotFoundError:|command not found|No space left on device", answer
        ):
            row["status"] = "environment"
        row["log"] = f'{len(job["runs"]) + 1:04d}.log'
        (folder / row["log"]).write_text(stdout + "\n" + stderr, encoding="utf-8")
        if review and row["status"] == "ok":
            raw_verdict = answer.strip()
            fence = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", raw_verdict, re.DOTALL)
            if fence:
                raw_verdict = fence.group(1).strip()
            try:
                verdict = json.loads(raw_verdict)
            except ValueError:
                verdict = None
            if (isinstance(verdict, dict)
                    and verdict.get("verdict") in ("pass", "changes", "block")
                    and isinstance(verdict.get("summary"), str)):
                answer = verdict["summary"]
                if verdict["verdict"] != "pass":
                    row["status"] = verdict["verdict"]
            else:
                row["status"] = "invalid_response"
        row["summary"] = redact(answer[-1600:])
        job["runs"].append(row)
        if kind != "shell" and row["status"] == "ok":
            row["modified"] = import_view(job, agent, cwd, original)
        return row
