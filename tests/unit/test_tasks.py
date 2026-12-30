"""Offline workflow tests against real disposable Git working trees."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[2] / "src"
sys.path.insert(0, str(SRC))
from codex_switcher import agents, tasks, task_runner, task_workspace  # noqa: E402
from codex_switcher.errors import SwitcherError  # noqa: E402


def command(code, **kwargs):
    return dict(executor="command", argv=[sys.executable, "-c", code], **kwargs)


def check(code, **kwargs):
    return dict(executor="shell", argv=[sys.executable, "-c", code], **kwargs)


class TaskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "home"
        self.home.mkdir()
        env = patch.dict(os.environ, CODEX_SWITCHER_CODEX_HOME=str(self.home), PYTHONPATH=str(SRC))
        env.start()
        self.addCleanup(env.stop)
        self.root = self.home.parent / "project"
        self.root.mkdir()
        self.git("init", "-q")
        (self.root / "main.txt").write_text("original")
        (self.root / ".env").write_text("private")
        (self.root / "test.py").write_text("pass")
        self.git("add", ".")
        self.git("-c", "user.email=test@example.invalid", "-c", "user.name=Test",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")

    def git(self, *args):
        return task_workspace.git(self.root, *args)

    def make(self, roles, steps, **extra):
        config = dict(agents=roles, parallel=1)
        plan = agents.plan(config, dict(steps=steps, **extra))
        return tasks.create(self.root, plan, "test")

    def cli(self, *args, rc=0):
        proc = subprocess.run([sys.executable, "-m", "codex_switcher", *args],
                              cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, rc, proc.stderr + proc.stdout)
        return proc.stdout.strip()

    def wait(self, task_id, statuses):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            result = tasks.get(task_id)
            if result["status"] in statuses:
                return result
            time.sleep(.05)
        self.fail(str(result))

    def test_fix_retest_review_and_explicit_apply(self):
        roles = {
            "writer": command("open('main.txt','w').write('bug')", write=["main.txt"]),
            "tests": command("open('new_test.py','w').write('pass')", write=["new_test.py"], create_only=True),
            "check": check("assert open('main.txt').read() == 'fixed', 'expect fixed'"),
            "repair": command("import sys; assert 'expect fixed' in sys.stdin.read(); open('main.txt','w').write('fixed')",
                              write=["main.txt"]),
            "audit": command("""print('{"verdict":"pass","summary":"OK"}')""", read=["*"]),
        }
        job = self.make(roles, ["writer", "tests", "check", {"agent": "audit", "review": True}], repair="repair")
        result = tasks.run(job["id"])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["rounds"], 1)
        self.assertEqual([r["role"] for r in result["runs"]], ["writer", "tests", "check", "repair", "check", "audit"])
        self.assertEqual((self.root / "main.txt").read_text(), "original")
        self.assertIn("+fixed", self.cli("task", "diff", job["id"]))
        self.cli("task", "apply", job["id"])
        self.assertEqual((self.root / "main.txt").read_text(), "fixed")
        self.cli("task", "apply", job["id"], rc=1)
        self.cli("task", "clean", job["id"], "--yes")
        self.assertFalse(task_workspace.checkout(job).exists())

    def test_hidden_context_filtered_and_redacted(self):
        step = command("import os; assert sorted(os.listdir())==['main.txt','test.py']; print('sk-abcdefgh123456')", read=["*"])
        job = self.make({"r": step}, ["r"])
        result = tasks.run(job["id"])
        self.assertEqual(result["status"], "passed", result)
        self.assertNotIn("abcdefgh", self.cli("task", "logs", job["id"]))

    def test_forbidden_edits(self):
        for agent in [
            command("open('bad','w').write('x')", write=["main.txt"]),
            command("open('test.py','w').write('x')", write=["test.py"], create_only=True),
            command("import os; os.remove('test.py')", write=["test.py"]),
            check("open('test.py','w').write('oops')"),
        ]:
            job = self.make({"step": agent}, ["step"])
            self.assertEqual(tasks.run(job["id"])["status"], "blocked")
            self.assertFalse(self.git("status", "--porcelain"))

    def test_protect_new_tests_across_steps(self):
        roles = {"add": command("open('new.txt','w').write('ok')", write=["new.txt"], create_only=True),
                 "bad": command("open('new.txt','w').write('weakened')", write=["new.txt"])}
        job = self.make(roles, ["add", "bad"])
        self.assertEqual(tasks.run(job["id"])["status"], "blocked")

    def test_repeated_failure_stops_and_missing_dependencies_do_not_trigger_repairs(self):
        for message, expected, retries in [("bad", "failed", 1), ("MODULE_NOT_FOUND", "environment", 0)]:
            roles = {"test": check(f"print('{message}'); raise SystemExit(1)"),
                     "repair": command("pass", write=["main.txt"])}
            job = self.make(roles, ["test"], repair="repair")
            result = tasks.run(job["id"])
            self.assertEqual(result["status"], expected, result)
            self.assertEqual(result["rounds"], retries)

    def test_review_fail_closed(self):
        for message, expected in [('{"verdict":"block","summary":"P0"}', "block"), ("looks good", "invalid_response")]:
            job = self.make({"a": command(f"print({message!r})")}, [{"agent": "a", "review": True}])
            self.assertEqual(tasks.run(job["id"])["status"], expected)

    def test_project_precedence_and_cli(self):
        self.cli("agent", "add", "qa", "--argv", sys.executable, "-c", "raise SystemExit(7)")
        self.cli("agent", "add", "qa", "--project", "--argv", sys.executable, "-c", "print(42)")
        self.cli("workflow", "add", "verify", "--project", "--steps", "qa")
        self.cli("workflow", "test", "verify", "--project")
        result = json.loads(self.cli("task", "run", "--workflow", "verify"))
        self.assertEqual(result["last"], "42")
        self.assertEqual(json.loads(self.cli("task", "stats"))["qa"]["unknown_usage"], 0)
        self.cli("agent", "remove", "qa", "--project")
        self.assertIn("SystemExit", self.cli("agent", "list", "--project"))

    def test_background_slots_cancel_resume(self):
        self.cli("agent", "add", "slow", "--parallel", "1", "--argv", sys.executable, "-c",
                 "import time; time.sleep(10)")
        first = self.cli("task", "run", "--agent", "slow", "--background")
        self.wait(first, {"running"})
        second = self.cli("task", "run", "--agent", "slow", "--background")
        self.assertEqual(tasks.get(second)["status"], "queued")
        self.cli("task", "stop", second)
        self.wait(second, {"cancelled"})
        self.cli("task", "cancel", first)
        self.wait(first, {"cancelled"})
        self.cli("task", "resume", first, "--background")
        self.wait(first, {"running"})
        self.cli("task", "stop", first)
        self.wait(first, {"cancelled"})

    def test_timeout_and_resume_guards(self):
        job = self.make({"x": check("import time; time.sleep(10)", timeout=1)}, ["x"])
        self.assertEqual(tasks.run(job["id"])["status"], "timeout")
        (task_workspace.checkout(job) / "main.txt").write_text("edited")
        self.assertEqual(tasks.run(job["id"], True)["status"], "blocked")

    def test_fallback_only_on_service_errors(self):
        for reason, expected in [("503 unavailable", "passed"), ("bad prompt", "failed")]:
            roles = {"x": command(f"print('{reason}'); exit(1)", fallback="y"), "y": command("print('ok')")}
            job = self.make(roles, ["x"])
            self.assertEqual(tasks.run(job["id"])["status"], expected)

    def test_reject_cycles_and_wider_backup(self):
        for backup in [command("pass", fallback="x"), command("pass", write=["*"])]:
            with self.assertRaises(SwitcherError):
                self.make({"x": command("pass", fallback="y"), "y": backup}, ["x"])

    def test_codex_adapter_without_network(self):
        (self.home / "relay.config.toml").write_text('model="base"\n')
        fake = self.home / "fake.py"
        fake.write_text("""import json, os, sys
assert os.environ['CODEX_HOME'].endswith('relay')
assert sys.argv[1]=='exec' and '--json' in sys.argv and 'custom/model' in sys.argv
assert 'test' in sys.stdin.read()
print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text='done'))))
print(json.dumps(dict(type='turn.completed',usage=dict(input_tokens=100, output_tokens=20))))
""")
        original = task_runner.codex_command

        def stub(agent, env):
            args = original(agent, env)
            return [sys.executable, str(fake)] + args[1:]

        with patch.dict(os.environ, CODEX_SWITCHER_CODEX_BIN=sys.executable), patch.object(task_runner, "codex_command", stub):
            agent = dict(profile="relay", model="custom/model", input_rate=1, output_rate=2, budget=120)
            job = self.make({"x": agent}, ["x", "x"])
            result = tasks.run(job["id"])
            self.assertEqual(result["status"], "blocked", result)
            self.assertEqual(result["runs"][0]["summary"], "done")
            self.assertEqual(result["runs"][0]["cost"], .00014)
            self.assertIn("预算", result["error"])
            self.assertFalse((self.home / "config.toml").exists())

    def test_permission_and_review_coverage(self):
        writer = command("open('main.txt','w').write('new')", write=["main.txt"])
        roles = {"dev": writer, "review": command("exit(1)")}
        job = self.make(roles, ["dev", {"agent": "review", "review": True}])
        result = tasks.run(job["id"])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("read", result["error"])
        job = self.make({"x": command("open('test.py','w').write('skip')", write=["*"])}, ["x"])
        self.assertEqual(tasks.run(job["id"])["status"], "blocked")

    def test_override_and_profile_change_blocked(self):
        path = self.home / "sample.config.toml"
        path.write_text('model="a"')
        with patch.dict(os.environ, CODEX_SWITCHER_CODEX_BIN=sys.executable):
            self.cli("agent", "add", "role", "--profile", "official", "--model", "m")
            preview = json.loads(self.cli("task", "run", "--agent", "role", "--bind", "role=sample", "--dry-run"))
            self.assertEqual(preview["agents"]["role"]["profile"], "sample")
            self.assertNotIn("model", preview["agents"]["role"])
            self.assertEqual(json.loads(self.cli("agent", "list"))["role"]["model"], "m")
            job = tasks.create(self.root, preview, "hi")
            path.write_text('model="other"')
            result = tasks.run(job["id"])
            self.assertEqual(result["status"], "blocked")
            self.assertIn("Profile", result["error"])

    def test_review_changes_restarts_checks(self):
        roles = {
            "test": check("print('ok')"),
            "fix": command("open('main.txt','w').write('fixed')", write=["main.txt"]),
            "review": command("""import json,sys
data=sys.stdin.read()
verdict='pass' if '+fixed' in data else 'changes'
print(json.dumps(dict(verdict=verdict,summary='fix')))""", read=["main.txt"]),
        }
        job = self.make(roles, ["test", {"agent": "review", "review": True}], repair="fix")
        result = tasks.run(job["id"])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r["role"] for r in result["runs"]], ["test", "review", "fix", "test", "review"])

    def test_dirty_source_and_path_traversal(self):
        (self.root / "main.txt").write_text("unsaved")
        with self.assertRaises(SwitcherError):
            self.make({"c": check("pass")}, ["c"])
        with self.assertRaises(SwitcherError):
            agents.validate(command("pass", write=["../bad"]))
        with self.assertRaises(SwitcherError):
            tasks.get("../outside")

    def test_budget_does_not_block_quota_fallback(self):
        roles = {
            "primary": command("print('quota exceeded'); exit(1)", budget=1000, fallback="backup"),
            "backup": command("print('ok')"),
        }
        job = self.make(roles, ["primary"])
        result = tasks.run(job["id"])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r["role"] for r in result["runs"]], ["primary", "backup"])

    def test_fallback_permission_normalization(self):
        roles = {
            "a": command("print('503 unavailable'); exit(1)", read=["main.txt", "test.py"], write=[], fallback="b"),
            "b": command("print('ok')", read=["test.py", "main.txt"], create_only=False),
        }
        job = self.make(roles, ["a"])
        result = tasks.run(job["id"])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r["role"] for r in result["runs"]], ["a", "b"])

    def test_export_view_skips_binary_and_symlink_and_blocks_overwrite(self):
        (self.root / "logo.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
        if os.name != "nt":
            (self.root / "link.txt").symlink_to("main.txt")
        self.git("add", ".")
        self.git("-c", "user.email=test@example.invalid", "-c", "user.name=Test",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "add binary")
        reader = command("import os; files=os.listdir(); assert 'main.txt' in files and 'logo.bin' not in files and 'link.txt' not in files", read=["*"])
        job = self.make({"r": reader}, ["r"])
        self.assertEqual(tasks.run(job["id"])["status"], "passed")
        # Attempting to overwrite skipped binary file must still be blocked
        overwriter = command("open('logo.bin','w').write('hack')", read=["*"], write=["*"])
        job2 = self.make({"w": overwriter}, ["w"])
        self.assertEqual(tasks.run(job2["id"])["status"], "blocked")

    def test_review_fenced_json_and_invalid_verdict_recorded(self):
        fenced = command('print("```json\\n{\\"verdict\\":\\"pass\\",\\"summary\\":\\"clean\\"}\\n```")')
        job = self.make({"a": fenced}, [{"agent": "a", "review": True}])
        result = tasks.run(job["id"])
        self.assertEqual(result["status"], "passed", result)
        bad_verdict = command('print(\'{"verdict":"approve","summary":"wrong"}\')')
        job2 = self.make({"a": bad_verdict}, [{"agent": "a", "review": True}])
        result2 = tasks.run(job2["id"])
        self.assertEqual(result2["status"], "invalid_response", result2)
        self.assertEqual(len(result2["runs"]), 1)

    def test_skill_cli_install_path_show_uninstall(self):
        shown = self.cli("skill", "show")
        self.assertIn("name: codex-switcher", shown)
        self.cli("skill", "install")
        installed = self.home / "skills" / "codex-switcher" / "SKILL.md"
        installed_script = self.home / "skills" / "codex-switcher" / "scripts" / "csw_call.py"
        self.assertTrue(installed.is_file())
        self.assertTrue(installed_script.is_file())
        self.assertIn("installed", self.cli("skill", "path"))
        custom = self.home / "custom-skills"
        self.cli("skill", "install", "--dir", str(custom))
        self.assertTrue((custom / "codex-switcher" / "SKILL.md").is_file())
        self.assertTrue((custom / "codex-switcher" / "scripts" / "csw_call.py").is_file())
        self.cli("skill", "uninstall")
        self.assertFalse(installed.exists())
        self.assertFalse(installed_script.exists())
        self.cli("task", "run", "--agent", "x", "--bind", "badformat", rc=1)
