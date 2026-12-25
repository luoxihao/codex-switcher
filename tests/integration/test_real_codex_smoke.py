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
            _default_cli_command() + ["relay5288", "exec", "--skip-git-repo-check", "hi"],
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


if __name__ == "__main__":
    unittest.main()
