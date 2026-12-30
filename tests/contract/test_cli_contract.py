"""Implementation-agnostic contract tests for codex-switcher CLI.

Runs the configured executable (default: platforms/unix/bin/codex-switcher on
POSIX, platforms/windows/bin/codex-switcher.cmd on Windows) against a temporary
CODEX_HOME, fake codex binary, and local mock HTTP server.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]


def default_cli_command():
    env_cmd = os.environ.get("CODEX_SWITCHER_TEST_CMD")
    if env_cmd:
        return [env_cmd]
    if os.name == "nt":
        return [str(REPO_ROOT / "platforms" / "windows" / "bin" / "codex-switcher.cmd")]
    return [str(REPO_ROOT / "platforms" / "unix" / "bin" / "codex-switcher")]


class MockRelayHandler(BaseHTTPRequestHandler):
    models_payload = {
        "data": [
            {"id": "gpt-test"},
            {"id": "gpt-bundled"},
            {"id": "unknown-model"},
            {"id": "codex-auto-review"},
        ]
    }
    fail_model = "bad-model"
    chat_only_model = "chat-only-model"
    last_headers = {}

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):  # noqa: N802
        self.__class__.last_headers = {k.lower(): v for k, v in self.headers.items()}
        if self.path.endswith("/models"):
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer sk-"):
                self._send_json(401, {"error": {"message": "unauthorized"}})
                return
            self._send_json(200, self.models_payload)
            return
        self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self):  # noqa: N802
        self.__class__.last_headers = {k.lower(): v for k, v in self.headers.items()}
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}
        if self.path.endswith("/responses"):
            if body.get("model") in (self.fail_model, self.chat_only_model):
                code = 500 if body.get("model") == self.chat_only_model else 403
                self._send_json(code, {"error": {"code": "key_model_access_denied", "message": "denied"}})
                return
            self._send_json(200, {"id": "resp_test", "output_text": "OK"})
            return
        if self.path.endswith("/chat/completions"):
            if body.get("model") == self.chat_only_model:
                self._send_json(200, {"id": "chat_test", "choices": [{"message": {"content": "OK"}}]})
                return
            self._send_json(403, {"error": {"code": "denied", "message": "denied"}})
            return
        self._send_json(404, {"error": {"message": "not found"}})

    def _send_json(self, code, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class CliContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockRelayHandler)
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="codex-switcher-contract-"))
        self.codex_home = self.tmp / "codex-home"
        self.fake_home = self.tmp / "home"
        self.xdg_config = self.tmp / "xdg-config"
        self.codex_home.mkdir(parents=True)
        self.fake_home.mkdir(parents=True)
        self.xdg_config.mkdir(parents=True)
        self.fake_codex = self._make_fake_codex()
        self.log_file = self.tmp / "codex-invoked.json"
        self.cli = default_cli_command()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_fake_codex(self):
        script_body = (
            "import json, os, sys\n"
            "args = sys.argv[1:]\n"
            "if args[:3] == ['debug', 'models', '--bundled']:\n"
            "    print(json.dumps({'models': [\n"
            "        {'slug': 'gpt-bundled', 'display_name': 'GPT Bundled', 'description': 'test', 'base_instructions': 'test', 'visibility': 'list', 'priority': 2},\n"
            "        {'slug': 'codex-auto-review', 'display_name': 'Codex Auto Review', 'description': 'internal', 'visibility': 'hide', 'priority': 43},\n"
            "    ]}))\n"
            "    raise SystemExit(0)\n"
            "log_path = os.environ.get('FAKE_CODEX_LOG')\n"
            "if log_path:\n"
            "    with open(log_path, 'w', encoding='utf-8') as f:\n"
            "        json.dump({\n"
            "            'codex_home': os.environ.get('CODEX_HOME', ''),\n"
            "            'http_proxy': os.environ.get('HTTP_PROXY', ''),\n"
            "            'https_proxy': os.environ.get('HTTPS_PROXY', ''),\n"
            "            'openai_api_key': os.environ.get('OPENAI_API_KEY', ''),\n"
            "            'args': args,\n"
            "        }, f)\n"
        )
        if os.name == "nt":
            py_file = self.tmp / "fake_codex.py"
            py_file.write_text(script_body, encoding="utf-8")
            cmd_file = self.tmp / "fake-codex.cmd"
            cmd_file.write_text(f'@echo off\r\n"{sys.executable}" "{py_file}" %*\r\n', encoding="utf-8")
            return cmd_file
        bin_file = self.tmp / "fake-codex"
        bin_file.write_text(f"#!{sys.executable}\n{script_body}", encoding="utf-8")
        bin_file.chmod(bin_file.stat().st_mode | stat.S_IXUSR)
        return bin_file

    def run_cli(self, *args, env_extra=None, input_text=None):
        env = os.environ.copy()
        for k in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "http_proxy",
            "https_proxy",
            "ALL_PROXY",
            "all_proxy",
            "CODEX_SWITCHER_PROXY",
            "CODEX_SWITCHER_SHARED_HOME",
            "CODEX_SWITCHER_NO_AUTO_SYNC",
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_BASE_URL",
            "ANTHROPIC_AUTH_TOKEN",
        ):
            env.pop(k, None)
        env.update(
            {
                "HOME": str(self.fake_home),
                "USERPROFILE": str(self.fake_home),
                "XDG_CONFIG_HOME": str(self.xdg_config),
                "CODEX_SWITCHER_CODEX_HOME": str(self.codex_home),
                "CODEX_SWITCHER_CODEX_BIN": str(self.fake_codex),
                "FAKE_CODEX_LOG": str(self.log_file),
            }
        )
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            self.cli + list(args),
            env=env,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )

    def write_profile(self, name, model="gpt-test", key="sk-0123456789abcdef", base_url=None, provider=None):
        url = base_url if base_url is not None else self.base_url
        prov = provider or name
        p = self.codex_home / f"{name}.config.toml"
        p.write_text(
            f'model_provider = "{prov}"\n'
            f'model = "{model}"\n'
            f'model_catalog_json = "{name}-models.json"\n\n'
            f"[model_providers.{prov}]\n"
            f'name = "{prov}"\n'
            f'base_url = "{url}"\n'
            f'wire_api = "responses"\n'
            f"requires_openai_auth = true\n"
            f'experimental_bearer_token = "{key}"\n',
            encoding="utf-8",
        )
        return p

    def write_session(self, root_dir, sid, provider="custom", topic="测试会话主题", ts="2026-08-24T02:00:00.000Z"):
        d = root_dir / "sessions" / "2026" / "08" / "24"
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"rollout-2026-08-24T02-00-00-{sid}.jsonl"
        lines = [
            json.dumps(
                {
                    "timestamp": ts,
                    "type": "session_meta",
                    "payload": {
                        "session_id": sid,
                        "id": sid,
                        "cwd": "/tmp",
                        "model_provider": provider,
                        "timestamp": ts,
                    },
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "timestamp": ts,
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": topic},
                },
                ensure_ascii=False,
            ),
        ]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_help_and_version(self):
        r = self.run_cli("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("codex-switcher", r.stdout)
        v = self.run_cli("--version")
        self.assertEqual(v.returncode, 0, v.stderr)
        self.assertIn("codex-switcher", v.stdout)

    def test_create_list_model_delete_purge(self):
        r = self.run_cli("create", "my-relay")
        self.assertEqual(r.returncode, 0, r.stderr)
        toml_path = self.codex_home / "my-relay.config.toml"
        self.assertTrue(toml_path.is_file())
        text = toml_path.read_text(encoding="utf-8")
        self.assertIn('model_provider = "my-relay"', text)
        self.assertIn("[model_providers.my-relay]", text)

        # list & list --json must never expose bearer token
        r_list = self.run_cli("list")
        self.assertEqual(r_list.returncode, 0, r_list.stderr)
        self.assertIn("my-relay", r_list.stdout)

        r_json = self.run_cli("list", "--json")
        self.assertEqual(r_json.returncode, 0, r_json.stderr)
        items = json.loads(r_json.stdout)
        self.assertTrue(any(i["name"] == "my-relay" for i in items))
        for item in items:
            self.assertNotIn("experimental_bearer_token", item)
            self.assertIn("key_ok", item)
            self.assertIn("home", item)
            self.assertIn("sessions", item)

        # model direct & interactive switching
        (self.codex_home / "my-relay-models.json").write_text(
            json.dumps({"models": [{"slug": "gpt-5.5"}, {"slug": "gpt-6.1-sol"}]}),
            encoding="utf-8",
        )
        r_m = self.run_cli("model", "my-relay", "gpt-6.1-sol")
        self.assertEqual(r_m.returncode, 0, r_m.stderr)
        self.assertIn('model = "gpt-6.1-sol"', toml_path.read_text(encoding="utf-8"))

        r_mi = self.run_cli("model", "my-relay", input_text="1\n")
        self.assertEqual(r_mi.returncode, 0, r_mi.stderr)
        self.assertIn('model = "gpt-5.5"', toml_path.read_text(encoding="utf-8"))

        # delete --yes --purge removes config, catalog, and isolated home
        (self.codex_home / "profiles" / "my-relay").mkdir(parents=True)
        r_del = self.run_cli("delete", "my-relay", "--yes", "--purge")
        self.assertEqual(r_del.returncode, 0, r_del.stderr)
        self.assertFalse(toml_path.exists())
        self.assertFalse((self.codex_home / "my-relay-models.json").exists())
        self.assertFalse((self.codex_home / "profiles" / "my-relay").exists())

    def test_sync_models_and_refresh_generated_metadata(self):
        self.write_profile("demo")
        (self.codex_home / "models_cache.json").write_text(
            json.dumps({"models": [{"slug": "gpt-test", "display_name": "GPT Test", "priority": 1}]}),
            encoding="utf-8",
        )
        (self.codex_home / "demo-models.json").write_text(
            json.dumps({"models": [{"slug": "removed-model", "display_name": "Removed"}]}),
            encoding="utf-8",
        )
        r = self.run_cli("sync-models", "demo")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("新增 3 个模型", r.stdout)
        self.assertIn("自动生成 1 个模型条目：unknown-model", r.stdout)
        self.assertIn("删除 1 个远端已下架模型：removed-model", r.stdout)
        self.assertIn("忽略 1 个非用户可选模型：codex-auto-review", r.stdout)

        cat = json.loads((self.codex_home / "demo-models.json").read_text(encoding="utf-8"))
        slugs = [m["slug"] for m in cat["models"]]
        self.assertEqual(set(slugs), {"gpt-test", "gpt-bundled", "unknown-model"})
        self.assertIn("removed-model", (self.codex_home / "demo-models.json.bak").read_text(encoding="utf-8"))

        # Refresh when official metadata appears in cache
        (self.codex_home / "models_cache.json").write_text(
            json.dumps(
                {
                    "models": [
                        {"slug": "gpt-test", "display_name": "GPT Test", "description": "test", "priority": 1},
                        {
                            "slug": "unknown-model",
                            "display_name": "Unknown Official",
                            "description": "official metadata",
                            "priority": 6,
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        r2 = self.run_cli("sync-models", "demo")
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertIn("更新 1 个自动生成条目：unknown-model", r2.stdout)
        cat_text = (self.codex_home / "demo-models.json").read_text(encoding="utf-8")
        self.assertIn("official metadata", cat_text)
        self.assertNotIn("Auto-discovered provider model; metadata template:", cat_text)

    def test_sync_models_all_and_doctor_and_probe(self):
        self.write_profile("good", model="gpt-test")
        self.write_profile("bad", model="bad-model")
        r_all = self.run_cli("sync-models", "--all")
        self.assertEqual(r_all.returncode, 0, r_all.stderr + r_all.stdout)
        self.assertIn("批量同步完成：成功 2 个，失败 0 个。", r_all.stdout)

        r_doc = self.run_cli("doctor", "good")
        self.assertEqual(r_doc.returncode, 0, r_doc.stderr + r_doc.stdout)
        self.assertIn("全部检查通过", r_doc.stdout)

        r_test_ok = self.run_cli("test", "good")
        self.assertEqual(r_test_ok.returncode, 0, r_test_ok.stderr + r_test_ok.stdout)
        self.assertIn("POST /responses 默认模型 gpt-test", r_test_ok.stdout)

        r_test_bad = self.run_cli("test", "bad")
        self.assertNotEqual(r_test_bad.returncode, 0)
        self.assertIn("[FAIL]", r_test_bad.stdout)

        # Incomplete profile should fail doctor
        (self.codex_home / "broken.config.toml").write_text('model = "gpt-5.5"\n', encoding="utf-8")
        r_doc_bad = self.run_cli("doctor", "broken")
        self.assertNotEqual(r_doc_bad.returncode, 0)

    def test_isolated_home_and_shared_mode_and_official_proxy(self):
        self.write_profile("demo")
        (self.codex_home / "demo-models.json").write_text(
            json.dumps({"models": [{"slug": "gpt-test"}]}),
            encoding="utf-8",
        )
        (self.codex_home / "skills" / "sample").mkdir(parents=True)
        (self.codex_home / "AGENTS.md").write_text("# rules\n", encoding="utf-8")

        # v5.0+: default mode is SHARED primary CODEX_HOME with per-process `-c` overrides
        r_sh = self.run_cli("demo", "--version", env_extra={"OPENAI_API_KEY": "should-be-cleared"})
        self.assertEqual(r_sh.returncode, 0, r_sh.stderr + r_sh.stdout)
        info_sh = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(info_sh["codex_home"]).resolve(), self.codex_home.resolve())
        self.assertEqual(info_sh["openai_api_key"], "")
        self.assertIn('model_provider="demo"', info_sh["args"])
        self.assertIn("--model", info_sh["args"])
        self.assertIn("gpt-test", info_sh["args"])
        expected_cat = str((self.codex_home / "demo-models.json").resolve())
        self.assertTrue(
            any("model_catalog_json=" in a and expected_cat.replace("\\", "\\\\") in a for a in info_sh["args"]),
            info_sh["args"],
        )
        self.assertIn("--version", info_sh["args"])
        shared_cfg = (self.codex_home / "config.toml").read_text(encoding="utf-8")
        self.assertIn("[model_providers.demo]", shared_cfg)
        self.assertIn("requires_openai_auth = false", shared_cfg)
        self.assertIn("__on-turn-complete", shared_cfg)

        # --isolated mode uses isolated profile CODEX_HOME and removes stale auth.json symlink
        r = self.run_cli("demo", "--isolated", "--version", env_extra={"OPENAI_API_KEY": "should-be-cleared"})
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        info = json.loads(self.log_file.read_text(encoding="utf-8"))
        expected_home = self.codex_home / "profiles" / "demo"
        self.assertEqual(Path(info["codex_home"]).resolve(), expected_home.resolve())
        self.assertEqual(info["args"], ["--version"])
        self.assertEqual(info["openai_api_key"], "")
        self.assertTrue((expected_home / "skills").exists())
        self.assertTrue((expected_home / "AGENTS.md").exists())
        self.assertTrue((expected_home / "demo-models.json").exists())
        # Third-party profile with its own API key must NOT link official auth.json
        (self.codex_home / "auth.json").write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")
        stale_auth = expected_home / "auth.json"
        if os.name != "nt" and not stale_auth.exists():
            os.symlink(str(self.codex_home / "auth.json"), str(stale_auth))
        self.run_cli("demo", "--isolated", "--version")
        self.assertFalse(stale_auth.exists())
        self.assertTrue((self.codex_home / "auth.json").is_file())

        # Preserve [projects.*] added to isolated config.toml
        cfg_file = expected_home / "config.toml"
        with cfg_file.open("a", encoding="utf-8") as f:
            f.write('\n[projects."/tmp/kept"]\ntrust_level = "trusted"\n')
        r2 = self.run_cli("demo", "--isolated", "--version")
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertIn('[projects."/tmp/kept"]', cfg_file.read_text(encoding="utf-8"))

        # --shared flag remains accepted as explicit shared mode
        r_sh2 = self.run_cli("demo", "--shared", "--version")
        self.assertEqual(r_sh2.returncode, 0, r_sh2.stderr + r_sh2.stdout)
        info_sh2 = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(info_sh2["codex_home"]).resolve(), self.codex_home.resolve())
        self.assertIn('model_provider="demo"', info_sh2["args"])

        # official proxy config applies ONLY to official, existing env takes precedence
        proxy_dir = self.xdg_config / "codex-switcher"
        proxy_dir.mkdir(parents=True)
        (proxy_dir / "proxy").write_text("http://127.0.0.1:7897\n", encoding="utf-8")

        r_off = self.run_cli("official", "resume", "sess-1")
        self.assertEqual(r_off.returncode, 0, r_off.stderr + r_off.stdout)
        info_off = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(info_off["http_proxy"], "http://127.0.0.1:7897")
        self.assertEqual(info_off["https_proxy"], "http://127.0.0.1:7897")
        self.assertIn("resume", info_off["args"])
        self.assertIn("sess-1", info_off["args"])

        r_off_env = self.run_cli("official", env_extra={"HTTPS_PROXY": "http://existing:8080"})
        self.assertEqual(r_off_env.returncode, 0, r_off_env.stderr + r_off_env.stdout)
        info_env = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(info_env["http_proxy"], "")
        self.assertEqual(info_env["https_proxy"], "http://existing:8080")

        r_non_off = self.run_cli("demo", "--version")
        self.assertEqual(r_non_off.returncode, 0, r_non_off.stderr + r_non_off.stdout)
        info_non_off = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(info_non_off["http_proxy"], "")
        self.assertEqual(info_non_off["https_proxy"], "")

    def test_sessions_rename_copy_move_remove_stats(self):
        self.write_profile("alpha")
        self.write_profile("beta")
        sid = "019fabc1-2222-3333-4444-555566667777"
        src = self.write_session(self.codex_home, sid, provider="openai", topic="原始主题")

        r_ls = self.run_cli("sessions", "--profile", "official")
        self.assertEqual(r_ls.returncode, 0, r_ls.stderr + r_ls.stdout)
        self.assertIn(sid, r_ls.stdout)
        self.assertIn("原始主题", r_ls.stdout)

        r_rn = self.run_cli("sessions", "rename", sid, "自定义主题")
        self.assertEqual(r_rn.returncode, 0, r_rn.stderr + r_rn.stdout)
        self.assertEqual((src.with_name(src.name + ".name")).read_text(encoding="utf-8").strip(), "自定义主题")

        r_cp = self.run_cli("sessions", "copy", sid, "alpha")
        self.assertEqual(r_cp.returncode, 0, r_cp.stderr + r_cp.stdout)
        alpha_file = self.codex_home / "profiles" / "alpha" / "sessions" / "2026" / "08" / "24" / src.name
        self.assertTrue(alpha_file.is_file())
        self.assertTrue(alpha_file.with_name(alpha_file.name + ".name").is_file())
        self.assertIn('"model_provider": "alpha"', alpha_file.read_text(encoding="utf-8"))
        self.assertTrue(src.is_file())

        r_st = self.run_cli("stats")
        self.assertEqual(r_st.returncode, 0, r_st.stderr + r_st.stdout)
        self.assertIn("按 Profile：", r_st.stdout)
        self.assertIn("按 Provider：", r_st.stdout)

        # Duplicate UUID exists in official & alpha -> move without --profile must ask for disambiguation
        r_mv_amb = self.run_cli("sessions", "move", sid[:8], "beta")
        self.assertNotEqual(r_mv_amb.returncode, 0)
        self.assertIn("--profile", r_mv_amb.stderr)

        r_mv = self.run_cli("sessions", "move", sid[:8], "beta", "--profile", "official")
        self.assertEqual(r_mv.returncode, 0, r_mv.stderr + r_mv.stdout)
        self.assertFalse(src.exists())
        beta_file = self.codex_home / "profiles" / "beta" / "sessions" / "2026" / "08" / "24" / src.name
        self.assertTrue(beta_file.is_file())

        # Remove from alpha using short prefix + --profile
        r_rm_cancel = self.run_cli("sessions", "rm", sid[:8], "--profile", "alpha", input_text="n\n")
        self.assertEqual(r_rm_cancel.returncode, 0, r_rm_cancel.stderr + r_rm_cancel.stdout)
        self.assertIn("已取消", r_rm_cancel.stdout)

        r_rm = self.run_cli("sessions", "rm", sid[:8], "--profile", "alpha", input_text="y\n")
        self.assertEqual(r_rm.returncode, 0, r_rm.stderr + r_rm.stdout)
        self.assertIn("已删除会话", r_rm.stdout)

        # Clear rename on remaining unique copy using short prefix
        r_clr = self.run_cli("sessions", "rename", sid[:8])
        self.assertEqual(r_clr.returncode, 0, r_clr.stderr + r_clr.stdout)
        self.assertIn("已清除", r_clr.stdout)

    def test_completions(self):
        self.write_profile("demo")
        (self.codex_home / "demo-models.json").write_text(
            json.dumps({"models": [{"slug": "gpt-5.5"}, {"slug": "gpt-6.1-sol"}]}),
            encoding="utf-8",
        )
        sid = "019fabc1-2222-3333-4444-555566667777"
        self.write_session(self.codex_home, sid, topic="补全测试主题")

        cases = [
            ((), "sessions"),
            ((), "test"),
            (("sync-models", "--a"), "--all"),
            (("test", "--a"), "--all-models"),
            (("model", "demo", "gpt"), "gpt-6.1-sol"),
            (("sessions", "rm", "019"), sid),
            (("sessions", "copy", sid, "d"), "demo"),
            (("delete", "demo", "--p"), "--purge"),
            (("completion", "bash"), "bash"),
        ]
        for args, expected in cases:
            r = self.run_cli("__complete", *args)
            self.assertEqual(r.returncode, 0, f"__complete {args}: {r.stderr}")
            self.assertIn(expected, r.stdout, f"__complete {args} missing {expected!r}: {r.stdout!r}")

        for sh_name, marker in (
            ("bash", "_codex_switcher_complete"),
            ("zsh", "compdef"),
            ("fish", "complete -c codex-switcher"),
        ):
            r = self.run_cli("completion", sh_name)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(marker, r.stdout)

    def test_show_dual_probe_fix_and_json_outputs(self):
        self.write_profile("relay", model="chat-only-model", key="sk-secretkey123456")
        (self.codex_home / "relay-models.json").write_text(
            json.dumps({"models": [{"slug": "chat-only-model"}, {"slug": "gpt-test"}]}),
            encoding="utf-8",
        )

        # show masks API key
        r_show = self.run_cli("show", "relay")
        self.assertEqual(r_show.returncode, 0, r_show.stderr + r_show.stdout)
        self.assertIn("sk-sec***3456", r_show.stdout)
        self.assertNotIn("sk-secretkey123456", r_show.stdout)

        r_show_j = self.run_cli("show", "relay", "--json")
        self.assertEqual(r_show_j.returncode, 0, r_show_j.stderr)
        show_data = json.loads(r_show_j.stdout)
        self.assertEqual(show_data["model"], "chat-only-model")
        self.assertEqual(show_data["key_masked"], "sk-sec***3456")

        # doctor --json
        r_doc_j = self.run_cli("doctor", "relay", "--json")
        self.assertEqual(r_doc_j.returncode, 0, r_doc_j.stderr)
        self.assertTrue(json.loads(r_doc_j.stdout)["ok"])

        # test detects chat-only model without --fix
        r_t = self.run_cli("test", "relay")
        self.assertNotEqual(r_t.returncode, 0)
        self.assertIn("仅支持 /chat/completions", r_t.stdout)

        # test --fix --json switches default model to working /responses model
        r_fix = self.run_cli("test", "relay", "--fix", "--json")
        self.assertEqual(r_fix.returncode, 0, r_fix.stderr + r_fix.stdout)
        fix_data = json.loads(r_fix.stdout)
        self.assertTrue(fix_data["ok"])
        self.assertEqual(fix_data["profiles"][0]["fixed_to"], "gpt-test")
        self.assertIn('model = "gpt-test"', (self.codex_home / "relay.config.toml").read_text(encoding="utf-8"))
        # Catalog entry must NOT be deleted
        cat = json.loads((self.codex_home / "relay-models.json").read_text(encoding="utf-8"))
        self.assertEqual({m["slug"] for m in cat["models"]}, {"chat-only-model", "gpt-test"})

    def test_sessions_search_organize_and_json(self):
        self.write_profile("opencode")
        sid_dup = "019fabc1-aaaa-bbbb-cccc-000000000001"
        sid_move = "019fabc1-aaaa-bbbb-cccc-000000000002"
        src_dup = self.write_session(self.codex_home, sid_dup, provider="opencode", topic="重复短会话")
        self.write_session(
            self.codex_home / "profiles" / "opencode",
            sid_dup,
            provider="opencode",
            topic="重复长会话" + "X" * 200,
        )
        src_move = self.write_session(self.codex_home, sid_move, provider="opencode", topic="网关排查")

        # --search & --json
        r_s = self.run_cli("sessions", "--search", "网关", "--json")
        self.assertEqual(r_s.returncode, 0, r_s.stderr)
        found = json.loads(r_s.stdout)
        self.assertEqual([x["session_id"] for x in found], [sid_move])

        # stats --json
        r_st = self.run_cli("stats", "--json")
        self.assertEqual(r_st.returncode, 0, r_st.stderr)
        self.assertEqual(json.loads(r_st.stdout)["total_sessions"], 3)

        # organize dry-run does NOT modify disk
        r_dry = self.run_cli("sessions", "organize", "--json")
        self.assertEqual(r_dry.returncode, 0, r_dry.stderr)
        dry = json.loads(r_dry.stdout)
        self.assertFalse(dry["applied"])
        self.assertEqual(len(dry["dedup"]), 1)
        self.assertEqual(len(dry["move"]), 1)
        self.assertTrue(src_dup.exists())
        self.assertTrue(src_move.exists())

        # organize --apply --json executes cleanly and outputs pure JSON
        r_app = self.run_cli("sessions", "organize", "--apply", "--json")
        self.assertEqual(r_app.returncode, 0, r_app.stderr + r_app.stdout)
        applied = json.loads(r_app.stdout)
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["removed_duplicates"], 1)
        self.assertEqual(applied["moved_sessions"], 1)
        self.assertFalse(src_dup.exists())
        self.assertFalse(src_move.exists())
        self.assertEqual(len(json.loads(self.run_cli("sessions", "--profile", "opencode", "--json").stdout)), 2)

        # completion check for new commands/flags
        for args, expected in [
            ((), "show"),
            (("sessions", "o"), "organize"),
            (("sessions", "organize", "--a"), "--apply"),
            (("test", "--f"), "--fix"),
            (("doctor", "--j"), "--json"),
        ]:
            rc = self.run_cli("__complete", *args)
            self.assertEqual(rc.returncode, 0)
            self.assertIn(expected, rc.stdout)

    def test_bilingual_subcommand_help_and_profile_passthrough(self):
        # Main help is bilingual and grouped
        r_main = self.run_cli("--help")
        self.assertEqual(r_main.returncode, 0, r_main.stderr)
        self.assertIn("Launch", r_main.stdout)
        self.assertIn("Profile 管理", r_main.stdout)
        self.assertIn("Session Management", r_main.stdout)

        # Subcommand --help / -h and `help <cmd>` all work cleanly
        for args, needle in [
            (("test", "--help"), "--fix"),
            (("sessions", "--help"), "organize"),
            (("sessions", "organize", "--help"), "--apply"),
            (("show", "-h"), "masked"),
            (("help", "sync-models"), "--all"),
            (("help", "sessions", "copy"), "model_provider"),
            (("help", "rm"), "--purge"),
            (("official", "--help"), "Proxy"),
        ]:
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, f"{args}: {r.stderr}")
            self.assertIn("用法 / Usage", r.stdout, f"{args} missing bilingual header")
            self.assertIn(needle, r.stdout, f"{args} missing {needle!r}")

        # Unknown help topic returns non-zero with bilingual message
        r_unk = self.run_cli("help", "no-such-cmd")
        self.assertNotEqual(r_unk.returncode, 0)
        self.assertIn("Unknown help topic", r_unk.stderr)

        # help completion
        r_hc = self.run_cli("__complete", "help", "s")
        self.assertEqual(r_hc.returncode, 0)
        self.assertIn("sessions", r_hc.stdout)
        self.assertIn("show", r_hc.stdout)

        # <profile> --help must STILL pass through straight to Codex CLI
        self.write_profile("demo")
        (self.codex_home / "demo-models.json").write_text(
            json.dumps({"models": [{"slug": "gpt-test"}]}),
            encoding="utf-8",
        )
        r_pt = self.run_cli("demo", "--help")
        self.assertEqual(r_pt.returncode, 0, r_pt.stderr)
        info = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertIn("--help", info["args"])

    def test_openai_provider_conflict_doctor_hint_and_move_isolation(self):
        import sqlite3

        # Simulate legacy profile matching user's codex-5288 config
        p_file = self.codex_home / "legacy5288.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\n'
            'model = "gpt-test"\n'
            'model_catalog_json = "legacy5288-models.json"\n\n'
            "[model_providers.OpenAI]\n"
            'name = "OpenAI"\n'
            f'base_url = "{self.base_url}"\n'
            'wire_api = "responses"\n'
            "requires_openai_auth = true\n"
            'experimental_bearer_token = "sk-0123456789abcdef"\n',
            encoding="utf-8",
        )
        (self.codex_home / "legacy5288-models.json").write_text(
            json.dumps({"models": [{"slug": "gpt-test"}]}),
            encoding="utf-8",
        )
        (self.codex_home / "auth.json").write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")

        # doctor warns about OpenAI + requires_openai_auth=true
        r_doc = self.run_cli("doctor", "legacy5288", "--json")
        self.assertEqual(r_doc.returncode, 0, r_doc.stderr)
        hints = json.loads(r_doc.stdout)["profiles"][0]["hints"]
        self.assertTrue(any("requires_openai_auth" in h for h in hints), hints)

        # Pre-seed target state_5.sqlite with lowercase 'openai'
        sid = "019fabc1-9999-8888-7777-666655554444"
        src = self.write_session(self.codex_home, sid, provider="openai", topic="官方搬迁测试")
        p_home = self.codex_home / "profiles" / "legacy5288"
        p_home.mkdir(parents=True)
        db = p_home / "state_5.sqlite"
        with sqlite3.connect(str(db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT)")
            conn.execute("INSERT INTO threads (id, model_provider) VALUES (?, ?)", (sid, "openai"))
            conn.commit()

        r_mv = self.run_cli("sessions", "move", sid, "legacy5288")
        self.assertEqual(r_mv.returncode, 0, r_mv.stderr + r_mv.stdout)
        self.assertFalse(src.exists())
        self.assertFalse((p_home / "auth.json").exists())
        synced_cfg = (p_home / "config.toml").read_text(encoding="utf-8")
        self.assertIn("requires_openai_auth = false", synced_cfg)
        moved = p_home / "sessions" / "2026" / "08" / "24" / src.name
        self.assertIn('"model_provider": "OpenAI"', moved.read_text(encoding="utf-8"))
        with sqlite3.connect(str(db)) as conn:
            row = conn.execute("SELECT model_provider FROM threads WHERE id = ?", (sid,)).fetchone()
        self.assertEqual(row[0], "OpenAI")

    def test_v43_headers_doctor_fix_daemon_and_import(self):
        import sqlite3

        # 1) Custom http_headers pass-through for sync-models and test
        hdr_profile = self.codex_home / "hdr.config.toml"
        hdr_profile.write_text(
            'model_provider = "hdr"\n'
            'model = "gpt-test"\n'
            'model_catalog_json = "hdr-models.json"\n\n'
            "[model_providers.hdr]\n"
            'name = "hdr"\n'
            f'base_url = "{self.base_url}"\n'
            'wire_api = "responses"\n'
            "requires_openai_auth = false\n"
            'experimental_bearer_token = "sk-0123456789abcdef"\n'
            'http_headers = { "X-Relay-Token" = "tok-sync-test" }\n',
            encoding="utf-8",
        )
        r_sync = self.run_cli("sync-models", "hdr")
        self.assertEqual(r_sync.returncode, 0, r_sync.stderr + r_sync.stdout)
        self.assertEqual(MockRelayHandler.last_headers.get("x-relay-token"), "tok-sync-test")

        MockRelayHandler.last_headers = {}
        r_probe = self.run_cli("test", "hdr")
        self.assertEqual(r_probe.returncode, 0, r_probe.stderr + r_probe.stdout)
        self.assertEqual(MockRelayHandler.last_headers.get("x-relay-token"), "tok-sync-test")

        # 2) doctor --fix removes deprecated keys with .bak
        dep_profile = self.codex_home / "dep.config.toml"
        dep_profile.write_text(
            'model_provider = "dep"\n'
            'model = "gpt-test"\n'
            'model_catalog_json = "dep-models.json"\n'
            "disable_response_storage = true\n"
            'network_access = "enabled"\n\n'
            "[model_providers.dep]\n"
            f'base_url = "{self.base_url}"\n'
            "requires_openai_auth = false\n"
            'experimental_bearer_token = "sk-0123456789abcdef"\n',
            encoding="utf-8",
        )
        (self.codex_home / "dep-models.json").write_text(
            json.dumps({"models": [{"slug": "gpt-test"}]}), encoding="utf-8"
        )
        r_dfix = self.run_cli("doctor", "dep", "--fix", "--json")
        self.assertEqual(r_dfix.returncode, 0, r_dfix.stderr + r_dfix.stdout)
        self.assertTrue(json.loads(r_dfix.stdout)["profiles"][0]["fixed"])
        self.assertTrue((self.codex_home / "dep.config.toml.bak").is_file())
        self.assertNotIn("disable_response_storage", dep_profile.read_text(encoding="utf-8"))

        # 3) daemon status / stop on stale PID
        ddir = self.codex_home / "profiles" / "dep" / "app-server-daemon"
        ddir.mkdir(parents=True)
        pid_file = ddir / "daemon.pid"
        pid_file.write_text(json.dumps({"pid": 999999}), encoding="utf-8")
        r_ds = self.run_cli("daemon", "status", "dep", "--json")
        self.assertEqual(r_ds.returncode, 0, r_ds.stderr)
        self.assertEqual(json.loads(r_ds.stdout)["profiles"][0]["stale_pids"], [999999])
        r_dst = self.run_cli("daemon", "stop", "dep", "--json")
        self.assertEqual(r_dst.returncode, 0, r_dst.stderr)
        self.assertFalse(pid_file.exists())

        # 4) import cc-switch dry-run & --apply
        cc_db = self.tmp / "cc-switch.db"
        with sqlite3.connect(str(cc_db)) as conn:
            conn.execute(
                "CREATE TABLE providers (id TEXT, app_type TEXT, name TEXT, category TEXT, settings_config TEXT, sort_index INT, created_at INT)"
            )
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "c1",
                    "codex",
                    "NewRelay",
                    "custom",
                    json.dumps(
                        {
                            "auth": {"OPENAI_API_KEY": "sk-cc-super-secret-0001"},
                            "config": f'model = "gpt-test"\n[model_providers.newrelay]\nbase_url = "{self.base_url}"\n',
                        }
                    ),
                    0,
                    1,
                ),
            )
            conn.commit()
        r_imp_dry = self.run_cli("import", "cc-switch", "--db", str(cc_db), "--json")
        self.assertEqual(r_imp_dry.returncode, 0, r_imp_dry.stderr + r_imp_dry.stdout)
        self.assertNotIn("sk-cc-super-secret-0001", r_imp_dry.stdout)
        self.assertFalse((self.codex_home / "newrelay.config.toml").exists())

        r_imp_app = self.run_cli("import", "cc-switch", "--db", str(cc_db), "--apply", "--json")
        self.assertEqual(r_imp_app.returncode, 0, r_imp_app.stderr + r_imp_app.stdout)
        self.assertEqual(json.loads(r_imp_app.stdout)["imported"], ["newrelay"])
        self.assertTrue((self.codex_home / "newrelay.config.toml").is_file())

        # 5) bilingual help & completions for v4.3 commands
        for args, needle in [
            (("daemon", "--help"), "status"),
            (("import", "--help"), "cc-switch"),
            (("import", "cc-switch", "--help"), "--apply"),
            (("doctor", "--help"), "--fix"),
        ]:
            rh = self.run_cli(*args)
            self.assertEqual(rh.returncode, 0, f"{args}: {rh.stderr}")
            self.assertIn("用法 / Usage", rh.stdout)
            self.assertIn(needle, rh.stdout)

        for cargs, expected in [
            ((), "daemon"),
            ((), "import"),
            (("doctor", "--f"), "--fix"),
            (("daemon", "s"), "status"),
            (("import", "c"), "cc-switch"),
        ]:
            rc = self.run_cli("__complete", *cargs)
            self.assertEqual(rc.returncode, 0)
            self.assertIn(expected, rc.stdout)

    def test_v44_sessions_resume_last_and_interactive_picker(self):
        self.write_profile("alpha")
        self.write_profile("beta")
        for p in ("alpha", "beta"):
            (self.codex_home / f"{p}-models.json").write_text(
                json.dumps({"models": [{"slug": "gpt-test"}]}), encoding="utf-8"
            )

        sid_old = "01a2a001-1111-2222-3333-444455556666"
        sid_new = "01a2a002-1111-2222-3333-444455556666"
        f_old = self.write_session(
            self.codex_home, sid_old, provider="openai", topic="官方旧会话", ts="2026-12-24T01:00:00.000Z"
        )
        f_new = self.write_session(
            self.codex_home / "profiles" / "alpha",
            sid_new,
            provider="alpha",
            topic="alpha新会话",
            ts="2026-12-25T08:00:00.000Z",
        )
        st_old = f_old.stat()
        os.utime(str(f_new), ns=(st_old.st_atime_ns, st_old.st_mtime_ns + 5_000_000_000))

        # 1) sessions resume by short prefix auto-selects alpha and passes extra args
        r_res = self.run_cli("sessions", "resume", "01a2a002", "--all")
        self.assertEqual(r_res.returncode, 0, r_res.stderr + r_res.stdout)
        info = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(info["codex_home"]).resolve(), (self.codex_home / "profiles" / "alpha").resolve())
        self.assertEqual(info["args"], ["resume", sid_new, "--all"])

        # 2) Duplicate UUID across profiles errors cleanly and --profile disambiguates
        self.write_session(
            self.codex_home / "profiles" / "beta",
            sid_old,
            provider="beta",
            topic="beta副本",
            ts="2026-12-24T02:00:00.000Z",
        )
        r_dup = self.run_cli("sessions", "resume", "01a2a001")
        self.assertNotEqual(r_dup.returncode, 0)
        self.assertIn("--profile", r_dup.stderr)

        r_dis = self.run_cli("sessions", "resume", "01a2a001", "--profile", "official")
        self.assertEqual(r_dis.returncode, 0, r_dis.stderr + r_dis.stdout)
        info_off = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(info_off["codex_home"]).resolve(), self.codex_home.resolve())
        self.assertIn("resume", info_off["args"])
        self.assertIn(sid_old, info_off["args"])

        # 3) sessions resume --last picks newest session across all profiles (alpha)
        r_rl = self.run_cli("sessions", "resume", "--last")
        self.assertEqual(r_rl.returncode, 0, r_rl.stderr + r_rl.stdout)
        info_rl = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(info_rl["codex_home"]).resolve(), (self.codex_home / "profiles" / "alpha").resolve())
        self.assertEqual(info_rl["args"], ["resume", sid_new])

        # 4) `last` and `-` relaunch last used target (alpha) in default shared mode and pass through Codex args
        r_last = self.run_cli("last", "--version")
        self.assertEqual(r_last.returncode, 0, r_last.stderr + r_last.stdout)
        info_last = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(info_last["codex_home"]).resolve(), self.codex_home.resolve())
        self.assertIn('model_provider="alpha"', info_last["args"])
        self.assertIn("--version", info_last["args"])

        r_dash = self.run_cli("-", "exec", "hi")
        self.assertEqual(r_dash.returncode, 0, r_dash.stderr + r_dash.stdout)
        info_dash = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertIn("exec", info_dash["args"])
        self.assertIn("hi", info_dash["args"])

        # 5) No-args interactive picker shows official + profiles, Enter launches last (alpha), 'q' cancels
        r_pick_q = self.run_cli(input_text="q\n")
        self.assertEqual(r_pick_q.returncode, 0, r_pick_q.stderr + r_pick_q.stdout)
        self.assertIn("official", r_pick_q.stdout)
        self.assertIn("* (上次)", r_pick_q.stdout)
        self.assertIn("已取消", r_pick_q.stdout)

        r_pick_enter = self.run_cli(input_text="\n")
        self.assertEqual(r_pick_enter.returncode, 0, r_pick_enter.stderr + r_pick_enter.stdout)
        info_pe = json.loads(self.log_file.read_text(encoding="utf-8"))
        self.assertEqual(Path(info_pe["codex_home"]).resolve(), self.codex_home.resolve())
        self.assertIn('model_provider="alpha"', info_pe["args"])

        # 6) sessions show previews response_item conversations (skipping <environment_context>) & honors --limit / --json
        sid_ri = "01a2c999-1111-2222-3333-444455556666"
        ri_dir = self.codex_home / "profiles" / "alpha" / "sessions" / "2026" / "12" / "25"
        ri_dir.mkdir(parents=True, exist_ok=True)
        ri_path = ri_dir / f"rollout-2026-12-25-{sid_ri}.jsonl"
        ri_lines = [
            json.dumps({"type": "session_meta", "payload": {"id": sid_ri, "cwd": "/repo/app", "model_provider": "alpha", "timestamp": "2026-12-25T10:00:00Z"}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context><cwd>/repo/app</cwd></environment_context>"}]}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "第一轮真实提问"}]}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "第一轮助手回复"}]}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "第二轮追问"}]}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "最终结论回复"}]}}),
        ]
        ri_path.write_text("\n".join(ri_lines) + "\n", encoding="utf-8")

        r_ls_ri = self.run_cli("sessions", "--profile", "alpha")
        self.assertEqual(r_ls_ri.returncode, 0, r_ls_ri.stderr)
        self.assertIn("第一轮真实提问", r_ls_ri.stdout)
        self.assertNotIn("<environment_context>", r_ls_ri.stdout)

        r_show = self.run_cli("sessions", "show", "01a2c999", "--limit", "2")
        self.assertEqual(r_show.returncode, 0, r_show.stderr + r_show.stdout)
        self.assertIn("第一轮真实提问", r_show.stdout)
        self.assertIn("最终结论回复", r_show.stdout)
        self.assertIn("中间省略 2 条消息", r_show.stdout)

        r_show_j = self.run_cli("sessions", "show", "01a2c999", "--json")
        self.assertEqual(r_show_j.returncode, 0, r_show_j.stderr)
        show_payload = json.loads(r_show_j.stdout)
        self.assertEqual(show_payload["total_messages"], 4)
        self.assertEqual(show_payload["topic"], "第一轮真实提问")

        # 7) Help & completions for v4.4 commands
        for hargs, needle in [
            (("last", "--help"), "codex-switcher -"),
            (("sessions", "resume", "--help"), "--last"),
            (("sessions", "show", "--help"), "--limit"),
        ]:
            rh = self.run_cli(*hargs)
            self.assertEqual(rh.returncode, 0, f"{hargs}: {rh.stderr}")
            self.assertIn("用法 / Usage", rh.stdout)
            self.assertIn(needle, rh.stdout)

        for cargs, expected in [
            ((), "last"),
            (("sessions", "s"), "show"),
            (("sessions", "r"), "resume"),
            (("sessions", "resume", "--l"), "--last"),
        ]:
            rc = self.run_cli("__complete", *cargs)
            self.assertEqual(rc.returncode, 0)
            self.assertIn(expected, rc.stdout)

    def test_v50_sessions_tag_merge_and_notify_callback(self):
        import sqlite3

        self.write_profile("opencode")
        sid_iso = "01a2e001-1111-2222-3333-444455556666"
        sid_off = "01a2e002-1111-2222-3333-444455556666"
        iso_file = self.write_session(self.codex_home / "profiles" / "opencode", sid_iso, provider="opencode", topic="隔离会话")
        self.write_session(self.codex_home, sid_off, provider="openai", topic="官方会话")

        db = self.codex_home / "state_5.sqlite"
        with sqlite3.connect(str(db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT, title TEXT, name TEXT)")
            conn.executemany(
                "INSERT INTO threads VALUES (?, ?, ?, ?)",
                [
                    (sid_iso, "opencode", "隔离会话", "隔离测试名称"),
                    (sid_off, "openai", "官方会话", "官方测试名称"),
                ],
            )
            conn.commit()

        # 1) sessions merge dry-run does not touch disk
        r_mdry = self.run_cli("sessions", "merge", "--json")
        self.assertEqual(r_mdry.returncode, 0, r_mdry.stderr)
        self.assertFalse(json.loads(r_mdry.stdout)["applied"])
        self.assertTrue(iso_file.exists())

        # 2) sessions merge --apply moves isolated session into primary and tags names
        r_mapp = self.run_cli("sessions", "merge", "--apply", "--json")
        self.assertEqual(r_mapp.returncode, 0, r_mapp.stderr + r_mapp.stdout)
        self.assertEqual(json.loads(r_mapp.stdout)["merged_sessions"], 1)
        self.assertFalse(iso_file.exists())
        merged_file = self.codex_home / "sessions" / "2026" / "08" / "24" / iso_file.name
        self.assertTrue(merged_file.is_file())

        with sqlite3.connect(str(db)) as conn:
            names = dict(conn.execute("SELECT id, name FROM threads").fetchall())
        self.assertEqual(names[sid_iso], "opencode - 隔离测试名称")
        self.assertEqual(names[sid_off], "official - 官方测试名称")

        # 3) sessions tag --strip --apply strips prefixes, then __on-turn-complete re-tags single session
        r_strip = self.run_cli("sessions", "tag", "--strip", "--apply", "--json")
        self.assertEqual(r_strip.returncode, 0, r_strip.stderr)
        self.assertEqual(json.loads(r_strip.stdout)["count"], 2)

        r_cb = self.run_cli("__on-turn-complete", json.dumps({"type": "agent-turn-complete", "thread-id": sid_iso}))
        self.assertEqual(r_cb.returncode, 0, r_cb.stderr)
        with sqlite3.connect(str(db)) as conn:
            names2 = dict(conn.execute("SELECT id, name FROM threads").fetchall())
        self.assertEqual(names2[sid_iso], "opencode - 隔离测试名称")
        self.assertEqual(names2[sid_off], "官方测试名称")

        # 4) Bilingual help & completions for tag & merge
        for hargs, needle in [
            (("sessions", "tag", "--help"), "--strip"),
            (("sessions", "merge", "--help"), "--apply"),
        ]:
            rh = self.run_cli(*hargs)
            self.assertEqual(rh.returncode, 0, f"{hargs}: {rh.stderr}")
            self.assertIn("用法 / Usage", rh.stdout)
            self.assertIn(needle, rh.stdout)

        for cargs, expected in [
            (("sessions", "t"), "tag"),
            (("sessions", "m"), "merge"),
            (("sessions", "tag", "--s"), "--strip"),
        ]:
            rc = self.run_cli("__complete", *cargs)
            self.assertEqual(rc.returncode, 0)
            self.assertIn(expected, rc.stdout)

        # 5) Unknown flag rejected on sessions move & custom model_catalog_json honored by sync-models
        r_bad_flag = self.run_cli("sessions", "move", sid_off[:8], "opencode", "--bogus-flag")
        self.assertNotEqual(r_bad_flag.returncode, 0)
        self.assertIn("不支持参数", r_bad_flag.stderr)

        (self.codex_home / "customcat.config.toml").write_text(
            'model_provider = "customcat"\n'
            'model = "gpt-test"\n'
            'model_catalog_json = "my-custom-catalog.json"\n\n'
            "[model_providers.customcat]\n"
            f'base_url = "{self.base_url}"\n'
            "requires_openai_auth = false\n"
            'experimental_bearer_token = "sk-0123456789abcdef"\n',
            encoding="utf-8",
        )
        r_cc = self.run_cli("sync-models", "customcat")
        self.assertEqual(r_cc.returncode, 0, r_cc.stderr + r_cc.stdout)
        self.assertTrue((self.codex_home / "my-custom-catalog.json").is_file())
        self.assertFalse((self.codex_home / "customcat-models.json").exists())

        # 6) launch_official clears third-party top-level model_provider/catalog left by vscode switch
        cfg = self.codex_home / "config.toml"
        cfg.write_text(
            'model_provider = "opencode"\n'
            'model = "gpt-test"\n'
            'model_catalog_json = "opencode-models.json"\n',
            encoding="utf-8",
        )
        (self.codex_home / "cache").mkdir(parents=True, exist_ok=True)
        (self.codex_home / "cache" / "codex-switcher-official-model").write_text("gpt-official-saved\n", encoding="utf-8")
        r_off_fix = self.run_cli("official", "--version")
        self.assertEqual(r_off_fix.returncode, 0, r_off_fix.stderr + r_off_fix.stdout)
        cfg_after = cfg.read_text(encoding="utf-8")
        self.assertNotIn('model_provider = "opencode"', cfg_after)
        self.assertNotIn('model_catalog_json = "opencode-models.json"', cfg_after)
        self.assertIn('model = "gpt-official-saved"', cfg_after)

        # 7) Completion for `<profile> --isolated` & `sessions show --shared`
        for cargs, expected in [
            (("opencode", "--i"), "--isolated"),
            (("sessions", "show", "--s"), "--shared"),
        ]:
            rc = self.run_cli("__complete", *cargs)
            self.assertEqual(rc.returncode, 0)
            self.assertIn(expected, rc.stdout)


if __name__ == "__main__":
    unittest.main()
