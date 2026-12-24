"""Offline tests with synthetic data. No user files or provider access."""

import concurrent.futures
import datetime
import importlib.util
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SRC = Path(__file__).resolve().parents[1] / "src"


class SharingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=SRC.parent)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        spec = importlib.util.spec_from_file_location("isolated", SRC / "server.py")
        self.ds = ds = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ds)
        ds.ROOT = self.root / "config" / "deepseek-mcp"
        ds.INBOX = ds.ROOT / "inbox"
        ds.INBOX.mkdir(parents=True)
        ds.ACTIVE = ds.ROOT / "enabled.flag"
        ds.ACTIVE.write_bytes(b"1")
        ds.SHARING = ds.ROOT / "standing.flag"
        ds.SECRET = ds.ROOT / "test.dpapi"
        ds.LEDGER = ds.ROOT / "usage.sqlite3"
        ds.get_key = Mock(return_value="example-for-unit-test")
        ds.api = Mock(
            return_value={
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {"total_tokens": 5},
            }
        )
        self.args = dict(task="提取公式", authorization="standing")
        self.file = self.root / "力学.txt"
        self.file.write_text("F = ma", encoding="utf8")

    def test_consent_and_revoke(self):
        ds = self.ds
        self.assertFalse(ds.call("deepseek_status", {})["standing_enabled"])
        for name, extra in [
            ("ask", {}),
            ("batch", {"items": ["a"]}),
            ("review", {"text": "b"}),
            ("read", {"files": [str(self.file)]}),
        ]:
            with self.assertRaises(ds.Problem):
                ds.call("deepseek_" + name, {**self.args, **extra})
        ds.SHARING.write_bytes(b"1")
        self.assertTrue(ds.call("deepseek_status", {})["standing_enabled"])
        ds.call("deepseek_ask", self.args)
        ds.SHARING.unlink()
        with self.assertRaises(ds.Problem):
            ds.call("deepseek_ask", self.args)
        self.assertEqual(ds.api.call_count, 1)
        self.assertEqual(ds.attempt_count(), 1)

    @unittest.skipUnless(os.name == "nt", "Windows local drive")
    def test_dynamic_file(self):
        ds = self.ds
        ds.SHARING.write_bytes(b"1")
        args = {**self.args, "files": [str(self.file)]}
        with self.assertRaises(ds.Problem):
            ds.call("deepseek_read", dict(args, authorization="once"))
        ds.call("deepseek_read", args)
        msg = ds.api.call_args.args[1]["messages"][-1]["content"]
        self.assertIn("F = ma", msg)
        self.assertNotIn(str(self.file), msg)
        self.assertNotIn(self.file.name, msg)
        bad = self.root / "other.txt"
        bad.write_text("学号：12345", encoding="utf8")
        for p in [
            str(bad),
            str(self.root / ".." / "notes.txt"),
            str(self.file) + ":x",
            r"\\server\private\a.txt",
            str(ds.INBOX / "private.txt"),
            "a.txt",
        ]:
            with self.assertRaises(ds.Problem):
                ds.call("deepseek_read", dict(args, files=[str(self.file), p]))
        self.assertEqual(ds.api.call_count, 1)
        self.assertEqual(ds.attempt_count(), 1)

    def test_no_external_data(self):
        ds = self.ds
        ds.SHARING.write_bytes(b"1")
        for value in (
            "密码:helloworld",
            "client_secret=abcdef",
            "someone@example.org",
            "未公开研究数据",
            "姓名：示例",
        ):
            with self.assertRaises(ds.Problem):
                ds.call("deepseek_batch", dict(self.args, items=["ok", value]))
        self.assertFalse(ds.api.called)
        self.assertEqual(ds.history(), [])

    def test_partial_results_and_missing_usage(self):
        ds = self.ds

        def api(key, req):
            text = req["messages"][1]["content"]
            if "bad" in text:
                raise ds.Problem("test")
            return {"choices": [{"message": {"content": "answer"}}]}

        ds.api.side_effect = api
        ds.call("deepseek_batch", dict(task="test", items=["ok", "bad"]))
        row = ds.history()[0]
        self.assertEqual(
            (row["success_pct"], row["succeeded"], row["failed"], row["unknown"]), (50, 1, 1, 0)
        )
        self.assertIsNone(row["total_tokens"])
        with self.assertRaises(ds.Problem):
            ds.call("deepseek_ask", {"task": "bad"})
        self.assertEqual(ds.history()[0]["failed"], 2)

    def test_concurrent_batches_past_old_daily_limit(self):
        ds = self.ds

        def send(_):
            return ds.call("deepseek_batch", dict(task="test", items=["a", "b", "c", "d"]))

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            list(pool.map(send, range(16)))
        row = ds.history()[0]
        self.assertEqual(
            (row["attempts"], row["succeeded"], row["unknown"], row["total_tokens"]),
            (64, 64, 0, 320),
        )
        self.assertEqual(ds.api.call_count, 64)

    def test_continuing_at_legacy_limit_and_after_pause(self):
        ds = self.ds
        ds.attempt_count(60)
        ds.SHARING.write_bytes(b"1")
        ds.call("deepseek_ask", self.args)
        status = ds.call("deepseek_status", {})
        self.assertEqual(status["attempts_today"], 61)
        self.assertIsNone(status["daily_limit"])
        self.assertEqual(status["history"][0]["unknown"], 60)
        ds.ACTIVE.unlink()
        with self.assertRaises(ds.Problem):
            ds.call("deepseek_ask", self.args)
        self.assertEqual(ds.attempt_count(), 61)
        self.assertEqual(ds.api.call_count, 1)

    def test_legacy_and_failed_save(self):
        ds = self.ds
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        ds.attempt_count(2, yesterday)
        with patch.object(ds, "record_results", side_effect=sqlite3.OperationalError()):
            reply = ds.call("deepseek_ask", {"task": "test"})
        self.assertFalse(reply["usage_recorded"])
        self.assertEqual(ds.api.call_count, 1)
        self.assertEqual(len(ds.history(1)), 1)
        rows = ds.history()
        self.assertEqual([r["unknown"] for r in rows], [1, 2])
        self.assertIsNone(rows[1]["success_pct"])
        self.assertIsNone(rows[1]["total_tokens"])
        for days in (0, True, 366):
            with self.assertRaises(ds.Problem):
                ds.history(days)
