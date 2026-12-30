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
        for nested in (
            ["sessions", "show"],
            ["sessions", "resume"],
            ["sessions", "tag"],
            ["sessions", "merge"],
            ["sessions", "organize"],
            ["sessions", "copy"],
            ["sessions", "move"],
            ["sessions", "rename"],
            ["sessions", "remove"],
            ["sessions", "rm"],
            ["import", "cc-switch"],
        ):
            self.assertIsNotNone(get_help_text(nested), f"missing help for {nested}")
        self.assertEqual(get_help_text(["rm"]), get_help_text(["delete"]))
        self.assertEqual(get_help_text(["default"]), get_help_text(["official"]))
        self.assertIsNone(get_help_text(["nonexistent-command"]))


class V43FeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cs-unit-v43-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_get_provider_headers_and_remove_top_level_keys(self):
        from codex_switcher.toml_edit import get_provider_headers, remove_top_level_keys

        p = self.tmp / "hdr.config.toml"
        p.write_text(
            'model_provider = "myrelay"\n'
            'model = "gpt-test"\n'
            "disable_response_storage = true\n"
            'network_access = "enabled"\n'
            "windows_wsl_setup_acknowledged = true\n\n"
            "[model_providers.myrelay]\n"
            'base_url = "https://example.com/v1"\n'
            'http_headers = { "X-Custom" = "abc-123", "x-opencode-session" = "ses-1" }\n',
            encoding="utf-8",
        )
        headers = get_provider_headers(p)
        self.assertEqual(headers, {"X-Custom": "abc-123", "x-opencode-session": "ses-1"})

        removed = remove_top_level_keys(
            p, ("disable_response_storage", "network_access", "windows_wsl_setup_acknowledged")
        )
        self.assertEqual(
            removed, ["disable_response_storage", "network_access", "windows_wsl_setup_acknowledged"]
        )
        text = p.read_text(encoding="utf-8")
        self.assertNotIn("disable_response_storage", text)
        self.assertNotIn("network_access", text)
        self.assertNotIn("windows_wsl_setup_acknowledged", text)
        self.assertIn('model = "gpt-test"', text)
        self.assertIn("http_headers", text)

    def test_sessions_store_mtime_cache_hit_and_invalidation(self):
        import os
        from unittest import mock
        from codex_switcher import sessions_store

        sdir = self.tmp / "sessions" / "2026" / "12" / "25"
        sdir.mkdir(parents=True)
        sid = "019fabc1-1111-2222-3333-444455556666"
        sf = sdir / f"rollout-2026-12-25-{sid}.jsonl"
        sf.write_text(
            json.dumps(
                {
                    "type": "session_meta",
                    "payload": {"session_id": sid, "model_provider": "openai", "timestamp": "2026-12-25T00:00:00Z"},
                }
            )
            + "\n"
            + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "initial topic"}})
            + "\n",
            encoding="utf-8",
        )
        # First scan writes cache
        rows1 = sessions_store.scan_sessions(self.tmp)
        self.assertEqual(rows1[0]["topic"], "initial topic")
        cache_file = self.tmp / "cache" / "codex-switcher-sessions.json"
        self.assertTrue(cache_file.is_file())

        # Second scan hits cache without calling _parse_session_file
        with mock.patch.object(sessions_store, "_parse_session_file", wraps=sessions_store._parse_session_file) as spy:
            rows2 = sessions_store.scan_sessions(self.tmp)
            self.assertEqual(spy.call_count, 0)
            self.assertEqual(rows2[0]["topic"], "initial topic")

        # Updating .name sidecar invalidates cache even when .jsonl is unchanged
        nf = sf.with_name(sf.name + ".name")
        nf.write_text("renamed topic\n", encoding="utf-8")
        st = nf.stat()
        os.utime(str(nf), ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
        rows3 = sessions_store.scan_sessions(self.tmp)
        self.assertEqual(rows3[0]["topic"], "renamed topic")

    def test_doctor_fix_and_legacy_vscode_hint(self):
        import io
        import os
        from contextlib import redirect_stdout
        from codex_switcher.doctor import run_doctor

        (self.tmp / "auth.json").write_text('{"auth_mode": "chatgpt"}\n', encoding="utf-8")
        (self.tmp / "codex-switcher-vscode").mkdir()
        p_file = self.tmp / "leg.config.toml"
        p_file.write_text(
            'model_provider = "OpenAI"\n'
            'model = "gpt-test"\n'
            'model_catalog_json = "leg-models.json"\n'
            "disable_response_storage = true\n\n"
            "[model_providers.OpenAI]\n"
            'base_url = "https://example.com/v1"\n'
            "requires_openai_auth = true\n"
            'experimental_bearer_token = "sk-0123456789abcdef"\n',
            encoding="utf-8",
        )
        (self.tmp / "leg-models.json").write_text(
            json.dumps({"models": [{"slug": "gpt-test"}]}), encoding="utf-8"
        )
        p_home = self.tmp / "profiles" / "leg"
        p_home.mkdir(parents=True)
        stale_link = p_home / "auth.json"
        if os.name != "nt":
            os.symlink(str(self.tmp / "auth.json"), str(stale_link))

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_doctor(only="leg", as_json=True, fix=True, codex_home=self.tmp)
        data = json.loads(buf.getvalue())
        self.assertIn(rc, (0, 1))  # 1 only if codex CLI isn't installed in test env
        self.assertTrue(any("codex-switcher-vscode" in h for h in data["global_hints"]))
        self.assertTrue((self.tmp / "codex-switcher-vscode").is_dir())
        self.assertTrue((self.tmp / "leg.config.toml.bak").is_file())
        fixed_text = p_file.read_text(encoding="utf-8")
        self.assertNotIn("disable_response_storage", fixed_text)
        self.assertIn("requires_openai_auth = false", fixed_text)
        if os.name != "nt":
            self.assertFalse(stale_link.exists())
            self.assertFalse(stale_link.is_symlink())

    def test_daemon_status_and_stop_cleans_dead_pid(self):
        import io
        from contextlib import redirect_stdout
        from codex_switcher.daemon import run_daemon_command

        create_profile("dprof", self.tmp)
        ddir = self.tmp / "profiles" / "dprof" / "app-server-daemon"
        ddir.mkdir(parents=True)
        pid_file = ddir / "daemon.pid"
        pid_file.write_text(json.dumps({"pid": 999999}), encoding="utf-8")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_daemon_command(["status", "dprof", "--json"], codex_home=self.tmp)
        self.assertEqual(rc, 0)
        st = json.loads(buf.getvalue())
        self.assertEqual(st["profiles"][0]["stale_pids"], [999999])

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_daemon_command(["stop", "dprof", "--json"], codex_home=self.tmp)
        self.assertEqual(rc2, 0)
        res = json.loads(buf2.getvalue())
        self.assertEqual(res["results"][0]["cleaned_pid_files"], 1)
        self.assertFalse(pid_file.exists())

    def test_cc_switch_import_read_only_and_sanitizes_names(self):
        import io
        import sqlite3
        from contextlib import redirect_stdout
        from codex_switcher.cc_switch_import import run_import_cc_switch, sanitize_profile_name

        self.assertEqual(sanitize_profile_name("乐歌 AI 网关", "https://llm.loctek.com/v1"), "ai")
        self.assertEqual(sanitize_profile_name("纯中文", "https://llm.loctek.com/v1"), "llm")

        db = self.tmp / "cc-switch.db"
        with sqlite3.connect(str(db)) as conn:
            conn.execute(
                "CREATE TABLE providers (id TEXT, app_type TEXT, name TEXT, category TEXT, settings_config TEXT, sort_index INT, created_at INT)"
            )
            entries = [
                ("default", "codex", "OpenAI Official", "official", json.dumps({}), 0, 1),
                (
                    "p1",
                    "codex",
                    "中文网关",
                    "custom",
                    json.dumps(
                        {
                            "auth": {"OPENAI_API_KEY": "sk-imported-secret-9999"},
                            "config": 'model = "gpt-test"\n[model_providers.gw]\nbase_url = "https://gw.example.com/v1"\n',
                        }
                    ),
                    1,
                    2,
                ),
                (
                    "p2",
                    "codex",
                    "MissingKey",
                    "custom",
                    json.dumps(
                        {
                            "auth": {"OPENAI_API_KEY": ""},
                            "config": 'model = "gpt-test"\n[model_providers.mk]\nbase_url = "https://mk.example.com/v1"\n',
                        }
                    ),
                    2,
                    3,
                ),
            ]
            conn.executemany("INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?, ?)", entries)
            conn.commit()

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_import_cc_switch(["--db", str(db), "--json"], codex_home=self.tmp)
        self.assertEqual(rc, 0)
        raw_out = buf.getvalue()
        self.assertNotIn("sk-imported-secret-9999", raw_out)
        data = json.loads(raw_out)
        self.assertFalse(data["applied"])
        self.assertEqual(len(data["candidates"]), 2)
        self.assertEqual(data["candidates"][0]["profile_name"], "gw")
        self.assertEqual(data["candidates"][1]["skip_reason"], "missing_base_url_or_key")
        self.assertFalse((self.tmp / "gw.config.toml").exists())

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_import_cc_switch(["--db", str(db), "--apply", "--json"], codex_home=self.tmp)
        self.assertEqual(rc2, 0)
        data2 = json.loads(buf2.getvalue())
        self.assertEqual(data2["imported"], ["gw"])
        self.assertTrue((self.tmp / "gw.config.toml").is_file())
        self.assertIn("requires_openai_auth = false", (self.tmp / "gw.config.toml").read_text(encoding="utf-8"))


class V44FeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cs-unit-v44-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_version_consistency_across_repo(self):
        import re
        import codex_switcher

        ver = codex_switcher.__version__
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        m_py = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproject)
        self.assertIsNotNone(m_py)
        self.assertEqual(m_py.group(1), ver)

        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        m_cl = re.search(r"(?m)^## v([0-9]+\.[0-9]+\.[0-9]+)", changelog)
        self.assertIsNotNone(m_cl)
        self.assertEqual(m_cl.group(1), ver)

        unix_test = (REPO_ROOT / "platforms" / "unix" / "tests" / "run-tests.sh").read_text(encoding="utf-8")
        self.assertIn(ver, unix_test)
        win_test = (REPO_ROOT / "platforms" / "windows" / "tests" / "run-tests.ps1").read_text(encoding="utf-8")
        self.assertIn(ver.replace(".", r"\."), win_test)

    def test_resolve_session_prefix_and_disambiguation(self):
        from codex_switcher.sessions_store import resolve_session

        def write_s(base, sid, prov, topic):
            d = base / "sessions" / "2026" / "12" / "25"
            d.mkdir(parents=True, exist_ok=True)
            f = d / f"rollout-2026-12-25-{sid}.jsonl"
            f.write_text(
                json.dumps(
                    {
                        "type": "session_meta",
                        "payload": {"session_id": sid, "model_provider": prov, "timestamp": "2026-12-25T01:00:00Z"},
                    }
                )
                + "\n"
                + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": topic}})
                + "\n",
                encoding="utf-8",
            )

        sid_a = "01a2a080-1111-2222-3333-444455556666"
        sid_b = "01a2a081-1111-2222-3333-444455556666"
        write_s(self.tmp, sid_a, "openai", "official copy")
        write_s(self.tmp / "profiles" / "alpha", sid_a, "alpha", "alpha copy")
        write_s(self.tmp / "profiles" / "beta", sid_b, "beta", "beta unique")

        # Unique short prefix resolves cleanly
        row_b = resolve_session(self.tmp, "01a2a081")
        self.assertEqual(row_b["sid"], sid_b)
        self.assertEqual(row_b["profile"], "beta")

        # Ambiguous prefix lists all candidates
        with self.assertRaises(SwitcherError) as cm_amb:
            resolve_session(self.tmp, "01a2a08")
        self.assertIn(sid_a, str(cm_amb.exception))
        self.assertIn(sid_b, str(cm_amb.exception))

        # Duplicate UUID across profiles errors without --profile and resolves with --profile
        with self.assertRaises(SwitcherError) as cm_dup:
            resolve_session(self.tmp, sid_a)
        self.assertIn("--profile", str(cm_dup.exception))
        self.assertIn("official", str(cm_dup.exception))
        self.assertIn("alpha", str(cm_dup.exception))

        row_alpha = resolve_session(self.tmp, "01a2a080", profile_filter="alpha")
        self.assertEqual(row_alpha["profile"], "alpha")
        self.assertEqual(row_alpha["sid"], sid_a)

    def test_cc_switch_import_preserves_http_headers(self):
        import io
        import sqlite3
        from contextlib import redirect_stdout
        from codex_switcher.cc_switch_import import run_import_cc_switch
        from codex_switcher.toml_edit import get_provider_headers

        db = self.tmp / "cc-switch.db"
        with sqlite3.connect(str(db)) as conn:
            conn.execute(
                "CREATE TABLE providers (id TEXT, app_type TEXT, name TEXT, category TEXT, settings_config TEXT, sort_index INT, created_at INT)"
            )
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "oc1",
                    "codex",
                    "OpenCode Go",
                    "custom",
                    json.dumps(
                        {
                            "auth": {"OPENAI_API_KEY": "sk-opencode-secret-9999"},
                            "config": (
                                'model_provider = "opencode"\n'
                                'model = "glm-5.3"\n'
                                "[model_providers.opencode]\n"
                                'base_url = "https://opencode.ai/v1"\n'
                                'http_headers = { "x-opencode-session" = "ses-xyz", "X-Org" = "demo" }\n'
                            ),
                        }
                    ),
                    0,
                    1,
                ),
            )
            conn.commit()

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_import_cc_switch(["--db", str(db), "--apply", "--json"], codex_home=self.tmp)
        self.assertEqual(rc, 0)
        cfg = self.tmp / "opencode-go.config.toml"
        self.assertTrue(cfg.is_file())
        self.assertEqual(get_provider_headers(cfg), {"x-opencode-session": "ses-xyz", "X-Org": "demo"})

    def test_last_target_persistence(self):
        from codex_switcher.launch import get_last_target, save_last_target

        self.assertEqual(get_last_target(self.tmp), "")
        save_last_target("official", self.tmp)
        self.assertEqual(get_last_target(self.tmp), "official")
        save_last_target("codex-5288", self.tmp)
        self.assertEqual(get_last_target(self.tmp), "codex-5288")

    def test_response_item_topic_and_message_preview(self):
        from codex_switcher.sessions_store import extract_session_messages, scan_sessions

        sid = "01a2b001-1111-2222-3333-444455556666"
        sdir = self.tmp / "sessions" / "2026" / "12" / "25"
        sdir.mkdir(parents=True)
        sf = sdir / f"rollout-2026-12-25-{sid}.jsonl"
        lines = [
            json.dumps({"type": "session_meta", "payload": {"id": sid, "model_provider": "openai", "timestamp": "2026-12-25T09:00:00Z"}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "<skills_instructions>sys"}]}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>\n  <cwd>/repo</cwd>\n</environment_context>"}]}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "帮我排查一下网关 502"}]}}),
            json.dumps({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "我先检查上游日志和健康状态。"}]}}),
        ]
        sf.write_text("\n".join(lines) + "\n", encoding="utf-8")

        rows = scan_sessions(self.tmp)
        self.assertEqual(rows[0]["topic"], "帮我排查一下网关 502")
        msgs = extract_session_messages(sf)
        self.assertEqual(
            msgs,
            [
                {"role": "user", "text": "帮我排查一下网关 502"},
                {"role": "assistant", "text": "我先检查上游日志和健康状态。"},
            ],
        )


class V50FeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cs-unit-v50-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sync_shared_config_preserves_user_sections_and_custom_notify(self):
        from codex_switcher.shared_config import set_shared_active_profile, sync_shared_config
        from codex_switcher.toml_edit import load_toml

        cfg = self.tmp / "config.toml"
        cfg.write_text(
            'model = "gpt-official"\n\n'
            "[tui]\n"
            "recap_2026_seen = true\n\n"
            "[model_providers.custom]\n"
            'base_url = "https://custom.local/v1"\n',
            encoding="utf-8",
        )
        # Legacy profile using model_provider = "OpenAI" + requires_openai_auth = true
        (self.tmp / "codex-5288.config.toml").write_text(
            'model_provider = "OpenAI"\n'
            'model = "gpt-6.2-sol"\n\n'
            "[model_providers.OpenAI]\n"
            'base_url = "https://api.5288.test/v1"\n'
            "requires_openai_auth = true\n"
            'experimental_bearer_token = "sk-5288-secret-123456"\n'
            'http_headers = { "X-Tag" = "v5" }\n',
            encoding="utf-8",
        )
        sync_shared_config(self.tmp)
        text = cfg.read_text(encoding="utf-8")
        self.assertIn("[tui]", text)
        self.assertIn("[model_providers.custom]", text)
        self.assertIn("[model_providers.codex-5288]", text)
        self.assertIn("requires_openai_auth = false", text)
        self.assertIn("__on-turn-complete", text)
        parsed = load_toml(cfg)
        self.assertEqual(parsed["model_providers"]["codex-5288"]["http_headers"], {"X-Tag": "v5"})

        # Switching VS Code active profile and restoring official preserves official model
        set_shared_active_profile(self.tmp, "codex-5288")
        self.assertEqual(load_toml(cfg)["model_provider"], "codex-5288")
        self.assertEqual(load_toml(cfg)["model"], "gpt-6.2-sol")

        set_shared_active_profile(self.tmp, "official")
        restored = load_toml(cfg)
        self.assertNotIn("model_provider", restored)
        self.assertEqual(restored["model"], "gpt-official")

        # User custom notify must NOT be overwritten
        cfg.write_text('notify = ["my-custom-notifier"]\n[tui]\nfoo = 1\n', encoding="utf-8")
        sync_shared_config(self.tmp)
        self.assertIn('notify = ["my-custom-notifier"]', cfg.read_text(encoding="utf-8"))
        self.assertNotIn("__on-turn-complete", cfg.read_text(encoding="utf-8"))

    def test_session_tagger_idempotent_tag_and_strip(self):
        import sqlite3
        from codex_switcher.session_tagger import handle_turn_complete, tag_sessions

        create_profile("opencode", self.tmp)
        db = self.tmp / "state_5.sqlite"
        with sqlite3.connect(str(db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT, title TEXT, name TEXT)")
            conn.executemany(
                "INSERT INTO threads VALUES (?, ?, ?, ?)",
                [
                    ("sid-1", "opencode", "raw prompt", "评估改动"),
                    ("sid-2", "openai", "官方提问", None),
                    ("sid-3", "opencode", "raw", "opencode - 已有前缀"),
                ],
            )
            conn.commit()
        (self.tmp / "session_index.jsonl").write_text(
            json.dumps({"id": "sid-1", "thread_name": "评估改动", "updated_at": "2026-12-28T00:00:00Z"}) + "\n",
            encoding="utf-8",
        )

        # notify callback tags single session sid-2
        self.assertEqual(handle_turn_complete([json.dumps({"thread-id": "sid-2"})], codex_home=self.tmp), 0)
        with sqlite3.connect(str(db)) as conn:
            self.assertEqual(conn.execute("SELECT name FROM threads WHERE id = 'sid-2'").fetchone()[0], "official - 官方提问")

        # Batch tag applies to sid-1, skips already-tagged sid-2 & sid-3 (idempotent)
        tag_sessions(codex_home=self.tmp, apply=True, quiet=True)
        with sqlite3.connect(str(db)) as conn:
            rows = dict(conn.execute("SELECT id, name FROM threads").fetchall())
        self.assertEqual(rows["sid-1"], "opencode - 评估改动")
        self.assertEqual(rows["sid-2"], "official - 官方提问")
        self.assertEqual(rows["sid-3"], "opencode - 已有前缀")
        idx_text = (self.tmp / "session_index.jsonl").read_text(encoding="utf-8")
        self.assertIn("opencode - 评估改动", idx_text)
        self.assertIn("official - 官方提问", idx_text)

        # Strip removes prefixes cleanly
        tag_sessions(codex_home=self.tmp, apply=True, strip=True, quiet=True)
        with sqlite3.connect(str(db)) as conn:
            rows2 = dict(conn.execute("SELECT id, name FROM threads").fetchall())
        self.assertEqual(rows2["sid-1"], "评估改动")
        self.assertEqual(rows2["sid-2"], "官方提问")
        self.assertEqual(rows2["sid-3"], "已有前缀")

    def test_merge_sessions_from_isolated_profiles(self):
        import sqlite3
        from codex_switcher.sessions import merge_sessions, plan_merge_sessions

        create_profile("opencode", self.tmp)
        sid_dup = "01a2d001-1111-2222-3333-444455556666"
        sid_new = "01a2d002-1111-2222-3333-444455556666"

        def write_s(base, sid, prov, msg):
            d = base / "sessions" / "2026" / "12" / "28"
            d.mkdir(parents=True, exist_ok=True)
            f = d / f"rollout-2026-12-28-{sid}.jsonl"
            f.write_text(
                json.dumps({"type": "session_meta", "payload": {"id": sid, "model_provider": prov, "timestamp": "2026-12-28T01:00:00Z"}})
                + "\n"
                + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": msg}})
                + "\n",
                encoding="utf-8",
            )
            return f

        # Primary has smaller copy of sid_dup; isolated opencode has fuller copy + unique sid_new
        primary_dup = write_s(self.tmp, sid_dup, "openai", "short")
        iso_dup = write_s(self.tmp / "profiles" / "opencode", sid_dup, "OpenAI", "much longer conversation " + "x" * 200)
        iso_new = write_s(self.tmp / "profiles" / "opencode", sid_new, "opencode", "isolated only")

        db = self.tmp / "state_5.sqlite"
        with sqlite3.connect(str(db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT, title TEXT, name TEXT)")
            conn.execute("INSERT INTO threads VALUES (?, ?, ?, ?)", (sid_dup, "openai", "short", "旧标题"))
            conn.commit()

        import io
        from contextlib import redirect_stdout

        plan = plan_merge_sessions(self.tmp)
        self.assertEqual(len(plan["merge"]), 2)
        with redirect_stdout(io.StringIO()):
            merge_sessions(apply=True, as_json=True, codex_home=self.tmp)
        self.assertFalse(iso_dup.exists())
        self.assertFalse(iso_new.exists())
        self.assertIn("much longer conversation", primary_dup.read_text(encoding="utf-8"))
        self.assertIn('"model_provider": "opencode"', primary_dup.read_text(encoding="utf-8"))
        merged_new = self.tmp / "sessions" / "2026" / "12" / "28" / iso_new.name
        self.assertTrue(merged_new.is_file())
        with sqlite3.connect(str(db)) as conn:
            row = conn.execute("SELECT model_provider, name FROM threads WHERE id = ?", (sid_dup,)).fetchone()
        self.assertEqual(row, ("opencode", "opencode - 旧标题"))

    def test_v501_audit_fixes_regression(self):
        import io
        import os
        import sqlite3
        from contextlib import redirect_stdout
        from codex_switcher.profiles import delete_profile, list_profiles_json
        from codex_switcher.sessions import merge_sessions
        from codex_switcher.sessions_store import resolve_session
        from codex_switcher.shared_config import set_shared_active_profile, sync_shared_config
        from codex_switcher.toml_edit import load_toml

        # 1) Same-profile shared vs isolated duplicate disambiguation via --shared / --isolated
        create_profile("opencode", self.tmp)
        sid_same = "01a2f001-1111-2222-3333-444455556666"
        for root_base, pad in ((self.tmp, "short"), (self.tmp / "profiles" / "opencode", "longer " + "x" * 100)):
            d = root_base / "sessions" / "2026" / "12" / "28"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"rollout-2026-12-28-{sid_same}.jsonl").write_text(
                json.dumps({"type": "session_meta", "payload": {"id": sid_same, "model_provider": "opencode", "timestamp": "2026-12-28T01:00:00Z"}})
                + "\n"
                + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": pad}})
                + "\n",
                encoding="utf-8",
            )
        with self.assertRaises(SwitcherError) as cm:
            resolve_session(self.tmp, "01a2f001", profile_filter="opencode")
        self.assertIn("--shared", str(cm.exception))
        self.assertIn("--isolated", str(cm.exception))
        r_sh = resolve_session(self.tmp, "01a2f001", profile_filter="opencode", storage_filter="shared")
        r_iso = resolve_session(self.tmp, "01a2f001", profile_filter="opencode", storage_filter="isolated")
        self.assertEqual(r_sh["storage_profile"], "official")
        self.assertEqual(r_iso["storage_profile"], "opencode")

        # 2) merge preserves newer isolated sqlite title AND writes session_index.jsonl for sessions not yet in main DB
        iso_db = self.tmp / "profiles" / "opencode" / "state_5.sqlite"
        with sqlite3.connect(str(iso_db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT, title TEXT, name TEXT)")
            conn.execute("INSERT INTO threads VALUES (?, ?, ?, ?)", (sid_same, "opencode", "raw", "隔离库最新标题"))
            conn.commit()
        main_db = self.tmp / "state_5.sqlite"
        with sqlite3.connect(str(main_db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT, title TEXT, name TEXT)")
            conn.execute("INSERT INTO threads VALUES (?, ?, ?, ?)", (sid_same, "openai", "short", "主库旧标题"))
            conn.commit()
        with redirect_stdout(io.StringIO()):
            merge_sessions(apply=True, as_json=True, codex_home=self.tmp)
        with sqlite3.connect(str(main_db)) as conn:
            self.assertEqual(
                conn.execute("SELECT model_provider, name FROM threads WHERE id = ?", (sid_same,)).fetchone(),
                ("opencode", "opencode - 隔离库最新标题"),
            )
        self.assertIn("opencode - 隔离库最新标题", (self.tmp / "session_index.jsonl").read_text(encoding="utf-8"))

        # 3) list_profiles_json counts shared sessions AND resolves env_key
        (self.tmp / "envp.config.toml").write_text(
            'model_provider = "envp"\nmodel = "gpt-test"\n\n'
            '[model_providers.envp]\nbase_url = "https://env.example/v1"\nenv_key = "CSW_AUDIT_ENV_KEY"\n',
            encoding="utf-8",
        )
        old_env = os.environ.get("CSW_AUDIT_ENV_KEY")
        os.environ["CSW_AUDIT_ENV_KEY"] = "sk-audit-env-secret-12345"
        try:
            items = {i["name"]: i for i in json.loads(list_profiles_json(self.tmp))}
            self.assertEqual(items["opencode"]["sessions"], 1)
            self.assertTrue(items["envp"]["key_ok"])
        finally:
            if old_env is None:
                os.environ.pop("CSW_AUDIT_ENV_KEY", None)
            else:
                os.environ["CSW_AUDIT_ENV_KEY"] = old_env

        # 4) set_shared_active_profile preserves user's review_model and delete_profile purges managed block
        cfg = self.tmp / "config.toml"
        cfg.write_text('model = "gpt-official"\nreview_model = "gpt-review-custom"\n', encoding="utf-8")
        sync_shared_config(self.tmp)
        set_shared_active_profile(self.tmp, "envp")
        self.assertIn("[model_providers.envp]", cfg.read_text(encoding="utf-8"))
        # Placeholder key in opencode must NOT be written into shared config.toml
        self.assertNotIn("<你的Key>", cfg.read_text(encoding="utf-8"))

        with redirect_stdout(io.StringIO()):
            delete_profile("envp", yes=True, codex_home=self.tmp)
        after_del = cfg.read_text(encoding="utf-8")
        self.assertNotIn("[model_providers.envp]", after_del)
        parsed_after = load_toml(cfg)
        self.assertNotIn("model_provider", parsed_after)
        self.assertEqual(parsed_after["model"], "gpt-official")
        self.assertEqual(parsed_after["review_model"], "gpt-review-custom")

    def test_v502_round2_audit_fixes(self):
        import io
        import sqlite3
        from contextlib import redirect_stdout
        from codex_switcher.cc_switch_import import run_import_cc_switch
        from codex_switcher.daemon import _windows_tasklist_has_pid
        from codex_switcher.sessions import remove_session, rename_session
        from codex_switcher.toml_edit import _parse_toml_fallback, quote_toml_string

        # 1) TOML escape roundtrip for trailing backslashes & newlines + fallback inline array parsing
        raw_val = 'C:\\Users\\demo\\\t"quoted"\nline2'
        quoted = quote_toml_string(raw_val)
        parsed = _parse_toml_fallback(
            f'win_path = {quoted}\nnotify = ["codex-switcher", "__on-turn-complete"]\n'
        )
        self.assertEqual(parsed["win_path"], raw_val)
        self.assertEqual(parsed["notify"], ["codex-switcher", "__on-turn-complete"])

        # 2) Windows tasklist CSV exact PID matching (must not substring-match 123 inside 1234)
        csv_out = '"codex.exe","1234","Console","1","12,345 K"\r\n'
        self.assertTrue(_windows_tasklist_has_pid(csv_out, 1234))
        self.assertFalse(_windows_tasklist_has_pid(csv_out, 123))
        self.assertFalse(_windows_tasklist_has_pid("INFO: No tasks are running.\r\n", 123))

        # 3) sessions rename updates state_5.sqlite + session_index.jsonl; rm cleans both
        create_profile("opencode", self.tmp)
        sid = "01a2aa01-1111-2222-3333-444455556666"
        sdir = self.tmp / "sessions" / "2026" / "12" / "28"
        sdir.mkdir(parents=True)
        sf = sdir / f"rollout-2026-12-28-{sid}.jsonl"
        sf.write_text(
            json.dumps({"type": "session_meta", "payload": {"id": sid, "model_provider": "opencode", "timestamp": "2026-12-28T01:00:00Z"}})
            + "\n"
            + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "初始问题"}})
            + "\n",
            encoding="utf-8",
        )
        db = self.tmp / "state_5.sqlite"
        with sqlite3.connect(str(db)) as conn:
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, model_provider TEXT, title TEXT, name TEXT)")
            conn.execute("INSERT INTO threads VALUES (?, ?, ?, ?)", (sid, "opencode", "初始问题", "opencode - 旧名称"))
            conn.commit()
        (self.tmp / "session_index.jsonl").write_text(
            json.dumps({"id": sid, "thread_name": "opencode - 旧名称", "updated_at": "2026-12-28T01:00:00Z"}) + "\n",
            encoding="utf-8",
        )

        with redirect_stdout(io.StringIO()):
            rename_session(sid[:8], "新侧边栏标题", codex_home=self.tmp)
        with sqlite3.connect(str(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT name FROM threads WHERE id = ?", (sid,)).fetchone()[0],
                "opencode - 新侧边栏标题",
            )
        self.assertIn("opencode - 新侧边栏标题", (self.tmp / "session_index.jsonl").read_text(encoding="utf-8"))

        # Clear custom rename restores initial topic with prefix
        with redirect_stdout(io.StringIO()):
            rename_session(sid[:8], "", codex_home=self.tmp)
        with sqlite3.connect(str(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT name FROM threads WHERE id = ?", (sid,)).fetchone()[0],
                "opencode - 初始问题",
            )

        # remove_session removes file, sqlite thread row, and session_index entry
        from unittest import mock

        with mock.patch("builtins.input", return_value="y"), redirect_stdout(io.StringIO()):
            remove_session(sid[:8], codex_home=self.tmp)
        self.assertFalse(sf.exists())
        with sqlite3.connect(str(db)) as conn:
            self.assertIsNone(conn.execute("SELECT name FROM threads WHERE id = ?", (sid,)).fetchone())
        self.assertNotIn(sid, (self.tmp / "session_index.jsonl").read_text(encoding="utf-8"))

        # 4) cc_switch_import disambiguates same-batch slug collisions without overwriting
        cc_db = self.tmp / "cc-dup.db"
        with sqlite3.connect(str(cc_db)) as conn:
            conn.execute(
                "CREATE TABLE providers (id TEXT, app_type TEXT, name TEXT, category TEXT, settings_config TEXT, sort_index INT, created_at INT)"
            )
            conn.executemany(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        "a1",
                        "codex",
                        "公司 AI 网关",
                        "custom",
                        json.dumps(
                            {
                                "auth": {"OPENAI_API_KEY": "sk-batch-key-1111111"},
                                "config": 'model = "m1"\n[model_providers.p1]\nbase_url = "https://one.example/v1"\n',
                            }
                        ),
                        0,
                        1,
                    ),
                    (
                        "a2",
                        "codex",
                        "备用 AI 网关",
                        "custom",
                        json.dumps(
                            {
                                "auth": {"OPENAI_API_KEY": "sk-batch-key-2222222"},
                                "config": 'model = "m2"\n[model_providers.p2]\nbase_url = "https://two.example/v1"\n',
                            }
                        ),
                        1,
                        2,
                    ),
                ],
            )
            conn.commit()
        buf = io.StringIO()
        with redirect_stdout(buf):
            run_import_cc_switch(["--db", str(cc_db), "--apply", "--json"], codex_home=self.tmp)
        imp = json.loads(buf.getvalue())
        self.assertEqual(imp["imported"], ["ai", "ai-2"])
        self.assertTrue((self.tmp / "ai.config.toml").is_file())
        self.assertTrue((self.tmp / "ai-2.config.toml").is_file())


if __name__ == "__main__":
    unittest.main()
