"""End-to-end smoke test against the real Codex CLI binary and a local mock relay."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _default_cli_command():
    env_cmd = os.environ.get("CODEX_SWITCHER_TEST_CMD")
    if env_cmd:
        return [env_cmd]
    if os.name == "nt":
        return [str(REPO_ROOT / "platforms" / "windows" / "bin" / "codex-switcher.cmd")]
    return [str(REPO_ROOT / "platforms" / "unix" / "bin" / "codex-switcher")]


def _find_codex_binary():
    env_bin = os.environ.get("CODEX_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    return shutil.which("codex")


class _MockResponsesHandler(BaseHTTPRequestHandler):
    recorded_requests = []

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        if length:
            self.rfile.read(length)
        self.__class__.recorded_requests.append(
            {
                "path": self.path,
                "auth": self.headers.get("Authorization", ""),
            }
        )
        if not self.path.endswith("/responses"):
            self.send_response(404)
            self.end_headers()
            return
        events = [
            (
                "response.created",
                {
                    "type": "response.created",
                    "response": {
                        "id": "resp_smoke_1",
                        "status": "in_progress",
                        "output": [],
                    },
                },
            ),
            (
                "response.output_item.added",
                {
                    "type": "response.output_item.added",
                    "output_index": 0,
                    "item": {
                        "id": "msg_smoke_1",
                        "type": "message",
                        "role": "assistant",
                        "status": "in_progress",
                        "content": [],
                    },
                },
            ),
            (
                "response.output_text.delta",
                {
                    "type": "response.output_text.delta",
                    "item_id": "msg_smoke_1",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": "OK",
                },
            ),
            (
                "response.output_item.done",
                {
                    "type": "response.output_item.done",
                    "output_index": 0,
                    "item": {
                        "id": "msg_smoke_1",
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": "OK", "annotations": []}],
                    },
                },
            ),
            (
                "response.completed",
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp_smoke_1",
                        "status": "completed",
                        "output": [
                            {
                                "id": "msg_smoke_1",
                                "type": "message",
                                "role": "assistant",
                                "status": "completed",
                                "content": [{"type": "output_text", "text": "OK", "annotations": []}],
                            }
                        ],
                        "usage": {"input_tokens": 5, "output_tokens": 1, "total_tokens": 6},
                    },
                },
            ),
        ]
        body = "".join(
            f"event: {ev}\ndata: {json.dumps(payload)}\n\n" for ev, payload in events
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class RealCodexSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.codex_bin = _find_codex_binary()
        if not cls.codex_bin:
            raise unittest.SkipTest("real codex binary not found in PATH or CODEX_BIN")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockResponsesHandler)
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "server"):
            cls.server.shutdown()
            cls.server.server_close()

    def setUp(self):
        _MockResponsesHandler.recorded_requests = []
        self.tmp = Path(tempfile.mkdtemp(prefix="cs-real-smoke-"))
        self.codex_home = self.tmp / "codex-home"
        self.fake_home = self.tmp / "home"
        self.codex_home.mkdir(parents=True)
        self.fake_home.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @unittest.skipUnless(os.environ.get("CSW_RUN_REAL_TASK_TEST") == "1", "opt-in real CLI task")
    def test_task_profile_offline_end_to_end(self):
        repo = self.tmp / "project"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "test"], cwd=repo, check=True)
        (self.codex_home / "sample.config.toml").write_text(
            'model_provider = "sample"\nmodel = "gpt-5.2"\n[model_providers.sample]\n'
            f'name = "sample"\nbase_url = "{self.base_url}"\nwire_api = "responses"\n'
            'experimental_bearer_token = "sk-local-example-123456"\n', encoding="utf-8")
        env = dict(os.environ, HOME=str(self.fake_home), USERPROFILE=str(self.fake_home),
                   CODEX_SWITCHER_CODEX_HOME=str(self.codex_home), CODEX_SWITCHER_CODEX_BIN=self.codex_bin,
                   NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        proc = subprocess.run(_default_cli_command() + ["task", "run", "--profile", "sample", "hi"],
                              env=env, cwd=repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["last"], "OK")
        self.assertTrue(any(req["auth"] == "Bearer sk-local-example-123456"
                            for req in _MockResponsesHandler.recorded_requests))
        self.assertFalse((self.codex_home / "config.toml").exists())

    def test_legacy_openai_profile_hits_local_mock_with_bearer_key(self):
        primary_auth = self.codex_home / "auth.json"
        primary_auth.write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")

        # Legacy config mirroring the real OpenAI auth-hijack bug
        p_file = self.codex_home / "relay5288.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\n'
            'model = "gpt-5.2"\n\n'
            "[model_providers.OpenAI]\n"
            'name = "OpenAI"\n'
            f'base_url = "{self.base_url}"\n'
            'wire_api = "responses"\n'
            "requires_openai_auth = true\n"
            'experimental_bearer_token = "sk-relay-secret-123456"\n',
            encoding="utf-8",
        )

        # Simulate stale official auth.json symlink from an older release
        p_home = self.codex_home / "profiles" / "relay5288"
        p_home.mkdir(parents=True)
        stale_link = p_home / "auth.json"
        if os.name != "nt":
            os.symlink(str(primary_auth), str(stale_link))

        env = os.environ.copy()
        for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
            env.pop(k, None)
        env.update(
            {
                "HOME": str(self.fake_home),
                "USERPROFILE": str(self.fake_home),
                "CODEX_SWITCHER_CODEX_HOME": str(self.codex_home),
                "CODEX_SWITCHER_CODEX_BIN": self.codex_bin,
                "NO_PROXY": "127.0.0.1,localhost",
                "no_proxy": "127.0.0.1,localhost",
            }
        )

        proc = subprocess.run(
            _default_cli_command() + ["relay5288", "--isolated", "exec", "--skip-git-repo-check", "hi"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertTrue(primary_auth.is_file())
        self.assertFalse(stale_link.exists())
        self.assertFalse(stale_link.is_symlink())
        self.assertTrue(
            any(
                req["path"].endswith("/responses") and req["auth"] == "Bearer sk-relay-secret-123456"
                for req in _MockResponsesHandler.recorded_requests
            ),
            f"unexpected requests: {_MockResponsesHandler.recorded_requests}",
        )

    def test_move_official_session_and_resume_hits_local_mock(self):
        import sqlite3

        primary_auth = self.codex_home / "auth.json"
        primary_auth.write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")

        p_file = self.codex_home / "relay5288.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\n'
            'model = "gpt-5.2"\n\n'
            "[model_providers.OpenAI]\n"
            'name = "OpenAI"\n'
            f'base_url = "{self.base_url}"\n'
            'wire_api = "responses"\n'
            "requires_openai_auth = true\n"
            'experimental_bearer_token = "sk-relay-secret-123456"\n',
            encoding="utf-8",
        )

        # Seed an official session plus a stale lowercase 'openai' row in target state_5.sqlite
        sid = "019fabc1-1234-7000-8000-abcdef123456"
        sdir = self.codex_home / "sessions" / "2026" / "12" / "25"
        sdir.mkdir(parents=True)
        src_session = sdir / f"rollout-2026-12-25T00-00-00-{sid}.jsonl"
        src_session.write_text(
            json.dumps(
                {
                    "timestamp": "2026-12-25T00:00:00.000Z",
                    "type": "session_meta",
                    "payload": {
                        "id": sid,
                        "session_id": sid,
                        "timestamp": "2026-12-25T00:00:00.000Z",
                        "cwd": str(self.tmp),
                        "originator": "codex_exec",
                        "cli_version": "0.180.0",
                        "source": "exec",
                        "model_provider": "openai",
                    },
                }
            )
            + "\n"
            + json.dumps(
                {
                    "timestamp": "2026-12-25T00:00:01.000Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "hello from official"},
                }
            )
            + "\n",
            encoding="utf-8",
        )

        p_home = self.codex_home / "profiles" / "relay5288"
        p_home.mkdir(parents=True)
        db = p_home / "state_5.sqlite"
        with sqlite3.connect(str(db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT)")
            conn.execute("INSERT INTO threads (id, model_provider) VALUES (?, ?)", (sid, "openai"))
            conn.commit()

        env = os.environ.copy()
        for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
            env.pop(k, None)
        env.update(
            {
                "HOME": str(self.fake_home),
                "USERPROFILE": str(self.fake_home),
                "CODEX_SWITCHER_CODEX_HOME": str(self.codex_home),
                "CODEX_SWITCHER_CODEX_BIN": self.codex_bin,
                "NO_PROXY": "127.0.0.1,localhost",
                "no_proxy": "127.0.0.1,localhost",
            }
        )

        # Move using short 8-char prefix
        mv = subprocess.run(
            _default_cli_command() + ["sessions", "move", sid[:8], "relay5288"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(mv.returncode, 0, f"stdout:\n{mv.stdout}\nstderr:\n{mv.stderr}")
        self.assertFalse(src_session.exists())
        with sqlite3.connect(str(db)) as conn:
            row = conn.execute("SELECT model_provider FROM threads WHERE id = ?", (sid,)).fetchone()
        self.assertEqual(row[0], "OpenAI")

        # Resume via real codex exec resume against local mock server (isolated profile home)
        res = subprocess.run(
            _default_cli_command() + ["relay5288", "--isolated", "exec", "resume", "--skip-git-repo-check", sid, "continue"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")
        self.assertTrue(
            any(
                req["path"].endswith("/responses") and req["auth"] == "Bearer sk-relay-secret-123456"
                for req in _MockResponsesHandler.recorded_requests
            ),
            f"unexpected requests: {_MockResponsesHandler.recorded_requests}",
        )

    def test_v50_default_shared_mode_coexists_with_official_auth_and_auto_tags(self):
        import sqlite3

        primary_auth = self.codex_home / "auth.json"
        primary_auth.write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")

        # Legacy profile using model_provider = "OpenAI" + requires_openai_auth = true + catalog JSON
        p_file = self.codex_home / "relay5288.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\n'
            'model = "gpt-5.2"\n'
            'model_catalog_json = "relay5288-models.json"\n\n'
            "[model_providers.OpenAI]\n"
            'name = "OpenAI"\n'
            f'base_url = "{self.base_url}"\n'
            'wire_api = "responses"\n'
            "requires_openai_auth = true\n"
            'experimental_bearer_token = "sk-relay-secret-123456"\n',
            encoding="utf-8",
        )
        # Include a real valid catalog file (from repo assets) and run from a different cwd to catch relative-path bugs
        sample_catalog = json.loads((REPO_ROOT / "assets" / "deepseek-models.json").read_text(encoding="utf-8"))
        sample_model = dict(sample_catalog["models"][0])
        sample_model["slug"] = "gpt-5.2"
        sample_model["display_name"] = "GPT 5.2"
        (self.codex_home / "relay5288-models.json").write_text(
            json.dumps({"models": [sample_model]}),
            encoding="utf-8",
        )

        cli_cmd = _default_cli_command()
        env = os.environ.copy()
        for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
            env.pop(k, None)
        env.update(
            {
                "HOME": str(self.fake_home),
                "USERPROFILE": str(self.fake_home),
                "CODEX_SWITCHER_CODEX_HOME": str(self.codex_home),
                "CODEX_SWITCHER_CODEX_BIN": self.codex_bin,
                "CODEX_SWITCHER_NOTIFY_BIN": cli_cmd[0],
                "NO_PROXY": "127.0.0.1,localhost",
                "no_proxy": "127.0.0.1,localhost",
            }
        )

        # Default v5.0 shared mode (NO --isolated), run from fake_home (cwd != CODEX_HOME)
        proc = subprocess.run(
            cli_cmd + ["relay5288", "exec", "--skip-git-repo-check", "hello shared v5"],
            env=env,
            cwd=str(self.fake_home),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertNotIn("is deprecated for model", proc.stderr)
        self.assertTrue(primary_auth.is_file())
        self.assertTrue(
            any(
                req["path"].endswith("/responses") and req["auth"] == "Bearer sk-relay-secret-123456"
                for req in _MockResponsesHandler.recorded_requests
            ),
            f"unexpected requests: {_MockResponsesHandler.recorded_requests}",
        )
        db = self.codex_home / "state_5.sqlite"
        self.assertTrue(db.is_file())
        with sqlite3.connect(str(db)) as conn:
            rows = conn.execute("SELECT id, model_provider, name FROM threads").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "relay5288")
        self.assertEqual(rows[0][2], "relay5288 - hello shared v5")
        idx = self.codex_home / "session_index.jsonl"
        self.assertTrue(idx.is_file())
        self.assertIn("relay5288 - hello shared v5", idx.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
