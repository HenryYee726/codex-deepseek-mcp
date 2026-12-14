"""Test a temporary Codex home. No live providers, account or API keys required."""

import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SRC = Path(__file__).resolve().parents[1] / "src"


def load(script):
    spec = importlib.util.spec_from_file_location("offline_" + script.stem, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="mcp-test-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "deepseek-mcp"
        self.config = self.home / "config.toml"
        # Keep credentials, overrides, unrelated MCP servers and history out of the fixture.
        env = {
            k: os.environ[k]
            for k in ("PATH", "PATHEXT", "SystemRoot", "WINDIR", "COMSPEC", "LANG", "LC_ALL")
            if k in os.environ
        }
        env.update(
            {
                k: str(self.home)
                for k in (
                    "CODEX_HOME",
                    "HOME",
                    "USERPROFILE",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "XDG_CONFIG_HOME",
                    "TEMP",
                    "TMP",
                    "TMPDIR",
                )
            }
        )
        for guard in (
            patch.dict(os.environ, env, clear=True),
            patch("socket.create_connection", side_effect=AssertionError("offline test")),
            patch("socket.getaddrinfo", side_effect=AssertionError("offline test")),
        ):
            guard.start()
            self.addCleanup(guard.stop)
        installer = load(SRC / "install.py")
        self.install = installer.install
        self.conflicts = (RuntimeError, FileExistsError, installer.m.ds.Problem)

    def stage(self, original=b'model = "old"\r\n'):
        self.config.write_bytes(original)
        self.install(self.home)
        manager = load(self.root / "manager.py")
        self.assertEqual(manager.CONFIG.resolve(), self.config)
        self.assertEqual(manager.ds.SECRET.parent.resolve(), self.root)
        self.assertTrue(self.config.read_bytes().startswith(original))
        self.assertEqual(manager.backup_path(manager.metadata()).read_bytes(), original)
        return manager

    def test_round_trip(self):
        for original in (
            b'model = "old"\r\n',
            b'[mcp_servers.other]\ncommand="xyz"',
            b'notify = []\n\n[mcp_servers.other]\ncommand="xyz"\n[mcp_servers.other.env]\nABC="a"\n',
        ):
            with self.subTest(original=original):
                manager = self.stage(original)
                raw = self.config.read_bytes()
                entry = manager.entry(raw)
                self.assertTrue(entry["enabled"])
                self.assertEqual(Path(entry["args"][-1]), self.root / "server.py")
                self.assertTrue(manager.ds.active())
                self.assertFalse(manager.ds.SECRET.exists())
                for action, enabled in (
                    ("pause", False),
                    ("pause", False),
                    ("enable", True),
                    ("enable", True),
                ):
                    manager.change(action)
                    self.assertIs(manager.ds.active(), enabled)
                    self.assertIs(manager.entry(self.config.read_bytes())["enabled"], enabled)
                self.assertEqual(self.config.read_bytes(), raw)
                # Each new installation gets a fresh directory even when bytecode is enabled.
                manager.change("uninstall")
                self.assertEqual(self.config.read_bytes(), original)
                self.assertFalse(manager.ds.active())
                self.assertFalse((self.root / "server.py").exists())
                self.assertFalse((self.root / "manager.py").exists())
                if self.root.exists():
                    self.root.rename(self.home / ("old-" + secrets.token_hex(4)))

    def test_refuse_duplicate_registration(self):
        for conflict in (
            b'[mcp_servers.deepseek]\ncommand = "other-service"\n',
            b'[mcp_servers."deepseek"]\ncommand = "other-service"\n',
            b"# >>> DeepSeek MCP | local tools v1 >>>\n",
        ):
            with self.subTest(conflict=conflict):
                self.config.write_bytes(conflict)
                with self.assertRaises(self.conflicts):
                    self.install(self.home)
                self.assertEqual(self.config.read_bytes(), conflict)
                self.assertFalse(self.root.exists())

    def test_refuse_existing_directory(self):
        self.config.write_bytes(b"")
        self.root.mkdir()
        marker = self.root / "existing.txt"
        marker.write_bytes(b"unchanged")
        with self.assertRaises(self.conflicts):
            self.install(self.home)
        self.assertEqual(marker.read_bytes(), b"unchanged")
        self.assertEqual(self.config.read_bytes(), b"")

    def test_refuse_replaced_registration(self):
        manager = self.stage()
        foreign = b'[mcp_servers.deepseek]\ncommand="external"\nargs=["elsewhere.py"]\n'
        self.config.write_bytes(foreign)
        for action in ("enable", "pause", "uninstall"):
            with self.subTest(action=action):
                with self.assertRaises(manager.ds.Problem):
                    manager.change(action)
                self.assertEqual(self.config.read_bytes(), foreign)
                self.assertTrue((self.root / "manager.py").is_file())

    def test_preserve_later_edits_and_documents(self):
        original = b'model = "original"\n'
        manager = self.stage(original)
        backup = manager.backup_path(manager.metadata())
        addition = b'\n# keep this comment\n[projects.demo]\ntrust_level = "trusted"\n'
        updated = b'model = "modified"\n'
        self.config.write_bytes(self.config.read_bytes().replace(original, updated) + addition)
        inbox_file = manager.ds.INBOX / "课件.txt"
        inbox_file.write_bytes(b"lesson")
        other = self.root / "notes.txt"
        other.write_bytes(b"notes")
        manager.change("pause")
        manager.change("enable")
        manager.change("uninstall")
        self.assertEqual(self.config.read_bytes(), updated + addition)
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(inbox_file.read_bytes(), b"lesson")
        self.assertEqual(other.read_bytes(), b"notes")
        self.assertFalse((self.root / "manager.py").exists())

    def test_reinstall_preserves_inbox(self):
        manager = self.stage()
        note = manager.ds.INBOX / "keep.txt"
        note.write_bytes(b"retain me")
        manager.change("uninstall")
        self.install(self.home)
        self.assertEqual(note.read_bytes(), b"retain me")
        self.assertTrue(manager.ds.active())

    def test_failed_write_rolls_back_own_files_only(self):
        original = b'model = "keep"\n'
        self.config.write_bytes(original)
        ds = self.install.__globals__["m"].ds
        atomic = ds.atomic

        def collide(path, data, expected=None):
            if path == self.config:
                path.write_bytes(original + b"# parallel edit\n")
            return atomic(path, data, expected=expected)

        with patch.object(ds, "atomic", side_effect=collide):
            with self.assertRaises(ds.Problem):
                self.install(self.home)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.config.read_bytes(), original + b"# parallel edit\n")
        backups = list((self.home / "backups" / "deepseek-mcp").glob("*.toml"))
        self.assertEqual([p.read_bytes() for p in backups], [original])

    def test_codex_config_parser(self):
        codex = shutil.which("codex")
        if not codex:
            self.skipTest("Codex CLI not installed")
        self.stage(b"")
        # Inspect a local registration only. Never use login, exec or an MCP tool here.
        result = subprocess.run(
            [codex, "mcp", "get", "deepseek", "--json"],
            cwd=self.home,
            env=os.environ.copy(),
            capture_output=True,
            timeout=25,
            check=True,
        )
        self.assertTrue(json.loads(result.stdout)["enabled"])

    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows-only")
    def test_dpapi_and_tools_offline(self):
        manager = self.stage()
        server = manager.ds
        value = secrets.token_urlsafe(32)

        def reply(key, payload=None):
            self.assertEqual(key, value)
            if payload is None:
                return {"data": [{"id": server.MODEL}]}
            self.assertEqual(payload["model"], server.MODEL)
            self.assertNotIn(value, json.dumps(payload))
            return {
                "choices": [{"finish_reason": "stop", "message": {"content": "模拟通过"}}],
                "usage": {"total_tokens": 5},
            }

        server.api = Mock(side_effect=reply)
        with self.assertRaises(server.Problem):
            server.call("deepseek_ask", {"task": "没有密钥"})
        server.api.assert_not_called()
        server.save_key(value)
        self.assertEqual(server.get_key(), value)
        self.assertTrue(server.SECRET.is_file())
        status = server.call("deepseek_status", {})
        self.assertNotIn(value, json.dumps(status))
        server.api.assert_not_called()
        server.verify_account()
        server.api.assert_called_once_with(value)
        server.api.reset_mock()
        for name, params in (
            ("deepseek_ask", {"task": "测试"}),
            ("deepseek_review", {"task": "检查", "text": "例题"}),
        ):
            result = server.dispatch("tools/call", {"name": name, "arguments": params})
            self.assertFalse(result["isError"])
        batch = server.call("deepseek_batch", {"task": "测试", "items": list("甲乙丙丁")})
        self.assertEqual(len(batch["results_in_input_order"]), 4)
        (server.INBOX / "公开课件.txt").write_text("仅限测试", encoding="utf-8")
        result = server.call("deepseek_read", {"files": ["公开课件.txt"], "task": "提取关键词"})
        self.assertTrue(result["text_only"])
        for name, params in (
            ("deepseek_read", {"files": ["../config.toml"], "task": "错误"}),
            ("deepseek_batch", {"items": ["ok", "密钥sk-" + value], "task": "不发送"}),
            ("deepseek_ask", {"task": json.dumps({"api_key": value})}),
            ("deepseek_ask", {"task": value}),
        ):
            with self.assertRaises(server.Problem):
                server.call(name, params)
        self.assertEqual(server.allowance(), 7)
        with self.assertRaises(server.Problem):
            server.allowance(server.DAY_LIMIT - 6)
        self.assertEqual(server.allowance(), 7)
        for path in self.home.rglob("*"):
            if path.is_file():
                self.assertNotIn(value.encode(), path.read_bytes(), path.name)
        manager.change("pause")
        with self.assertRaises(server.Problem):
            server.call("deepseek_ask", {"task": "拒绝"})
        self.assertEqual(server.api.call_count, 7)
        manager.change("uninstall")
        self.assertFalse(server.SECRET.exists())
        self.assertFalse(server.LEDGER.exists())
        self.assertFalse(server.active())


if __name__ == "__main__":
    unittest.main()
