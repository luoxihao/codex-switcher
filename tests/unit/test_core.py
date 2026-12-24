"""Unit tests for codex_switcher core modules."""

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from codex_switcher.catalog import merge_model_catalog  # noqa: E402
from codex_switcher.help_text import HELP_TOPICS, MAIN_HELP, get_help_text  # noqa: E402
from codex_switcher.homes import sync_profile_config  # noqa: E402
from codex_switcher.http_client import short_error_message  # noqa: E402
from codex_switcher.profiles import create_profile, is_placeholder_key, mask_secret, validate_name  # noqa: E402
from codex_switcher.errors import SwitcherError  # noqa: E402
from codex_switcher.sessions import (  # noqa: E402
    filter_sessions,
    format_topic,
    plan_organize_sessions,
    read_topic,
)
from codex_switcher.toml_edit import (  # noqa: E402
    _parse_toml_fallback,
    get_toml_string,
    parse_toml,
    set_top_level_string,
)


class TomlEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cs-unit-toml-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_fallback_and_comments(self):
        raw = (
            '# top comment\n'
            'model = "gpt-6.1-sol" # inline comment\n'
            "model_provider = 'my.relay'\n"
            "\n"
            '[model_providers."my.relay"]\n'
            'base_url = "https://example.com/v1#keep"\n'
            'experimental_bearer_token = "sk-1234567890"\n'
        )
        parsed = _parse_toml_fallback(raw)
        self.assertEqual(parsed["model"], "gpt-6.1-sol")
        self.assertEqual(parsed["model_provider"], "my.relay")
        self.assertEqual(parsed["model_providers"]["my.relay"]["base_url"], "https://example.com/v1#keep")

        # Full parser produces identical values
        full = parse_toml(raw)
        self.assertEqual(full["model"], "gpt-6.1-sol")
        self.assertEqual(full["model_providers"]["my.relay"]["base_url"], "https://example.com/v1#keep")

    def test_set_top_level_preserves_comments_and_sections(self):
        p = self.tmp / "demo.config.toml"
        p.write_text(
            "# keep me\n"
            'model = "old-model"\n'
            'model_provider = "demo"\n\n'
            "[model_providers.demo]\n"
            'model = "nested-must-not-change"\n'
            'base_url = "https://example.com/v1"\n',
            encoding="utf-8",
        )
        set_top_level_string(p, "model", "new-model")
        text = p.read_text(encoding="utf-8")
        self.assertIn("# keep me", text)
        self.assertIn('model = "new-model"', text)
        self.assertIn('model = "nested-must-not-change"', text)
        self.assertEqual(get_toml_string(p, "model"), "new-model")

    def test_set_top_level_inserts_before_first_section(self):
        p = self.tmp / "demo.config.toml"
        p.write_text("[model_providers.demo]\nbase_url = \"https://example.com/v1\"\n", encoding="utf-8")
        set_top_level_string(p, "model_catalog_json", "demo-models.json")
        lines = p.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], 'model_catalog_json = "demo-models.json"')


class CoreLogicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cs-unit-core-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_validate_name_and_placeholder_keys(self):
        validate_name("loctek-llm")
        validate_name("my.relay_1")
        with self.assertRaises(SwitcherError):
            validate_name("bad/name")
        with self.assertRaises(SwitcherError):
            validate_name("")
        self.assertTrue(is_placeholder_key(""))
        self.assertTrue(is_placeholder_key("<你的Key>"))
        self.assertTrue(is_placeholder_key("short"))
        self.assertFalse(is_placeholder_key("sk-0123456789abcdef"))

    def test_create_profile_quotes_dotted_provider_table(self):
        p = create_profile("a.b", self.tmp)
        text = p.read_text(encoding="utf-8")
        self.assertIn('model_provider = "a.b"', text)
        self.assertIn('[model_providers."a.b"]', text)
        self.assertIn("requires_openai_auth = false", text)

    @unittest.skipIf(__import__("os").name == "nt", "POSIX symlink test")
    def test_prepare_profile_home_skips_and_removes_official_auth_symlink(self):
        import os
        from codex_switcher.homes import prepare_profile_home

        # Primary official ChatGPT auth.json
        primary_auth = self.tmp / "auth.json"
        primary_auth.write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")
        p_file = self.tmp / "relay.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\nmodel = "gpt-test"\n\n'
            '[model_providers.OpenAI]\nbase_url = "https://example.com/v1"\n'
            'requires_openai_auth = true\nexperimental_bearer_token = "sk-0123456789abcdef"\n',
            encoding="utf-8",
        )
        # Simulate stale symlink from older codex-switcher version
        p_home = self.tmp / "profiles" / "relay"
        p_home.mkdir(parents=True)
        stale_link = p_home / "auth.json"
        os.symlink(str(primary_auth), str(stale_link))

        prepare_profile_home(self.tmp, "relay")
        self.assertFalse(stale_link.exists())
        self.assertFalse(stale_link.is_symlink())
        self.assertTrue(primary_auth.is_file())
        synced_cfg = (p_home / "config.toml").read_text(encoding="utf-8")
        self.assertIn("requires_openai_auth = false", synced_cfg)
        self.assertNotIn("requires_openai_auth = true", synced_cfg)

    def test_sync_profile_config_preserves_projects_and_tui(self):
        src = self.tmp / "src.toml"
        dst = self.tmp / "dst.toml"
        base = self.tmp / "base.toml"
        src.write_text('model = "m1"\n\n[model_providers.demo]\nbase_url = "https://x/v1"\n', encoding="utf-8")
        dst.write_text('[projects."/repo"]\ntrust_level = "trusted"\n', encoding="utf-8")
        base.write_text('[tui]\nrecap_2026_seen = true\n\n[projects."/repo"]\ntrust_level = "other"\n', encoding="utf-8")
        sync_profile_config(src, dst, base)
        out = dst.read_text(encoding="utf-8")
        self.assertIn('model = "m1"', out)
        self.assertIn('trust_level = "trusted"', out)
        self.assertNotIn('trust_level = "other"', out)
        self.assertIn("recap_2026_seen = true", out)

    def test_merge_model_catalog_adds_generates_refreshes_removes(self):
        cat = self.tmp / "demo-models.json"
        cat.write_text(
            json.dumps(
                {
                    "models": [
                        {"slug": "old-removed", "display_name": "Old"},
                        {
                            "slug": "mystery-x",
                            "display_name": "Mystery-X",
                            "description": "Auto-discovered provider model; metadata template: gpt-test",
                            "priority": 0,
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        sources = [
            [
                {"slug": "gpt-test", "display_name": "GPT Test", "description": "official", "priority": 5},
                {"slug": "codex-auto-review", "visibility": "hide", "priority": 99},
                {"slug": "mystery-x", "display_name": "Mystery Official", "description": "now official", "priority": 4},
            ]
        ]
        models, report = merge_model_catalog(
            ["gpt-test", "mystery-x", "brand-new-api", "codex-auto-review"],
            cat,
            sources,
        )
        slugs = [m["slug"] for m in models]
        self.assertEqual(slugs, ["gpt-test", "mystery-x", "brand-new-api"])
        self.assertEqual(report["removed"], ["old-removed"])
        self.assertEqual(report["ignored"], ["codex-auto-review"])
        self.assertEqual(report["refreshed"], ["mystery-x"])
        self.assertEqual(report["generated"], ["brand-new-api"])

    def test_read_and_format_topic(self):
        s = self.tmp / "s.jsonl"
        s.write_text(
            json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "hello\nworld"}}) + "\n",
            encoding="utf-8",
        )
        self.assertEqual(format_topic(read_topic(s)), "hello world")
        s.with_name("s.jsonl.name").write_text("custom title\n", encoding="utf-8")
        self.assertEqual(format_topic(read_topic(s)), "custom title")

    def test_mask_secret_and_short_error_message(self):
        self.assertEqual(mask_secret(""), "（未设置）")
        self.assertIn("占位符", mask_secret("<你的Key>"))
        self.assertEqual(mask_secret("sk-0123456789abcdef"), "sk-012***cdef")
        err_json = json.dumps({"error": {"code": "denied", "message": "no access"}})
        self.assertEqual(short_error_message(err_json), "denied: no access")

    def test_filter_and_plan_organize_sessions(self):
        # Create a profile whose model_provider matches legacy sessions in official
        create_profile("opencode", self.tmp)
        sid_dup = "019fabc1-0000-0000-0000-000000000001"
        sid_move = "019fabc1-0000-0000-0000-000000000002"
        sid_official = "019fabc1-0000-0000-0000-000000000003"

        def write_s(base, sid, prov, topic, extra_pad=""):
            d = base / "sessions" / "2026" / "12" / "24"
            d.mkdir(parents=True, exist_ok=True)
            f = d / f"rollout-2026-12-24-{sid}.jsonl"
            f.write_text(
                json.dumps({"type": "session_meta", "payload": {"session_id": sid, "model_provider": prov, "timestamp": "2026-12-24T01:00:00Z"}})
                + "\n"
                + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": topic + extra_pad}})
                + "\n",
                encoding="utf-8",
            )
            return f

        write_s(self.tmp, sid_dup, "opencode", "dup small")
        write_s(self.tmp / "profiles" / "opencode", sid_dup, "opencode", "dup large", extra_pad="x" * 200)
        write_s(self.tmp, sid_move, "opencode", "needs move")
        write_s(self.tmp, sid_official, "openai", "stay official")

        plan = plan_organize_sessions(self.tmp)
        self.assertEqual(len(plan["dedup"]), 1)
        self.assertEqual(plan["dedup"][0]["remove_profile"], "official")
        self.assertEqual(plan["dedup"][0]["keep_profile"], "opencode")
        self.assertEqual([m["sid"] for m in plan["move"]], [sid_move])

        rows = [
            {"topic": "网关调试", "sid": "1", "cwd": "/repo", "provider": "loctek", "profile": "loctek"},
            {"topic": "hello", "sid": "2", "cwd": "/other", "provider": "openai", "profile": "official"},
        ]
        self.assertEqual([r["sid"] for r in filter_sessions(rows, "网关")], ["1"])
        self.assertEqual([r["sid"] for r in filter_sessions(rows, "OFFICIAL")], ["2"])

    def test_transfer_session_updates_existing_state_db_provider(self):
        import sqlite3
        from codex_switcher.sessions import transfer_session

        create_profile("relay", self.tmp)
        sid = "019fabc1-0000-0000-0000-000000000099"
        sdir = self.tmp / "sessions" / "2026" / "12" / "24"
        sdir.mkdir(parents=True)
        (sdir / f"rollout-2026-12-24-{sid}.jsonl").write_text(
            json.dumps({"type": "session_meta", "payload": {"session_id": sid, "model_provider": "openai", "timestamp": "2026-12-24T01:00:00Z"}})
            + "\n",
            encoding="utf-8",
        )
        p_home = self.tmp / "profiles" / "relay"
        p_home.mkdir(parents=True)
        db = p_home / "state_5.sqlite"
        with sqlite3.connect(str(db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT)")
            conn.execute("INSERT INTO threads (id, model_provider) VALUES (?, ?)", (sid, "openai"))
            conn.commit()

        transfer_session("copy", sid, "relay", self.tmp, quiet=True)
        with sqlite3.connect(str(db)) as conn:
            row = conn.execute("SELECT model_provider FROM threads WHERE id = ?", (sid,)).fetchone()
        self.assertEqual(row[0], "relay")

    def test_sync_profile_config_rewrites_req_auth_with_inline_comment_and_env_key(self):
        import os
        from codex_switcher.homes import find_running_daemon_pids, prepare_profile_home

        p_file = self.tmp / "envrelay.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\nmodel = "gpt-test"\n\n'
            '[model_providers.OpenAI]\nbase_url = "https://example.com/v1"\n'
            "  requires_openai_auth = true # legacy comment\n"
            'env_key = "CS_UNIT_TEST_RELAY_KEY"\n',
            encoding="utf-8",
        )
        old_val = os.environ.get("CS_UNIT_TEST_RELAY_KEY")
        os.environ["CS_UNIT_TEST_RELAY_KEY"] = "sk-env-secret-123456"
        try:
            primary_auth = self.tmp / "auth.json"
            primary_auth.write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")
            p_home = prepare_profile_home(self.tmp, "envrelay")
            synced = (p_home / "config.toml").read_text(encoding="utf-8")
            self.assertIn("requires_openai_auth = false # legacy comment", synced)
            self.assertFalse((p_home / "auth.json").exists())
        finally:
            if old_val is None:
                os.environ.pop("CS_UNIT_TEST_RELAY_KEY", None)
            else:
                os.environ["CS_UNIT_TEST_RELAY_KEY"] = old_val

        # Daemon PID detection ignores dead PIDs and finds live current PID
        daemon_dir = p_home / "app-server-daemon"
        daemon_dir.mkdir(parents=True)
        (daemon_dir / "daemon.pid").write_text(json.dumps({"pid": 999999}), encoding="utf-8")
        (daemon_dir / "daemon-updater.pid").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
        live = find_running_daemon_pids(p_home)
        if os.name != "nt":
            self.assertEqual(live, [os.getpid()])
        else:
            self.assertIn(os.getpid(), live)

    def test_prepare_profile_home_warns_on_live_daemon_when_auth_changes(self):
        import io
        import os
        from contextlib import redirect_stderr
        from codex_switcher.homes import prepare_profile_home

        p_file = self.tmp / "warnd.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\nmodel = "gpt-test"\n\n'
            '[model_providers.OpenAI]\nbase_url = "https://example.com/v1"\n'
            'requires_openai_auth = true\nexperimental_bearer_token = "sk-0123456789abcdef"\n',
            encoding="utf-8",
        )
        daemon_dir = self.tmp / "profiles" / "warnd" / "app-server-daemon"
        daemon_dir.mkdir(parents=True)
        (daemon_dir / "daemon.pid").write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")

        buf = io.StringIO()
        with redirect_stderr(buf):
            prepare_profile_home(self.tmp, "warnd")
        self.assertIn("app-server", buf.getvalue())
        self.assertIn(str(os.getpid()), buf.getvalue())

    def test_bilingual_help_covers_all_commands_and_aliases(self):
        self.assertIn("用法 / Usage", MAIN_HELP)
        for topic in HELP_TOPICS:
            text = get_help_text([topic])
            self.assertIsNotNone(text, f"missing help for {topic}")
            self.assertIn("用法 / Usage", text)
            self.assertIn("说明 / Description", text)
        for nested in (["sessions", "organize"], ["sessions", "copy"], ["sessions", "move"], ["sessions", "rename"], ["sessions", "remove"], ["sessions", "rm"]):
            self.assertIsNotNone(get_help_text(nested), f"missing help for {nested}")
        self.assertEqual(get_help_text(["rm"]), get_help_text(["delete"]))
        self.assertEqual(get_help_text(["default"]), get_help_text(["official"]))
        self.assertIsNone(get_help_text(["nonexistent-command"]))


if __name__ == "__main__":
    unittest.main()
