"""Exercise the Windows control panel without mapping a window or opening dialogs."""

import importlib.util
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SRC = Path(__file__).resolve().parents[1] / "src"


def load(script):
    spec = importlib.util.spec_from_file_location("ui_" + script.stem, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def children(root):
    for child in root.winfo_children():
        yield child
        yield from children(child)


@unittest.skipUnless(os.name == "nt", "Windows Tk and DPAPI required")
class PanelTests(unittest.TestCase):
    def test_hidden_controls(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("Tk not installed")
        with (
            tempfile.TemporaryDirectory(prefix="mcp-ui-") as folder,
            patch.dict(os.environ, {"CODEX_HOME": folder, "HOME": folder, "USERPROFILE": folder}),
            patch("socket.create_connection", side_effect=AssertionError("offline test")),
        ):
            home = Path(folder).resolve()
            (home / "config.toml").write_bytes(b'model = "test"\n')
            load(SRC / "install.py").install(home)
            manager = load(home / "deepseek-mcp" / "manager.py")
            self.assertEqual(manager.CONFIG.resolve(), home / "config.toml")
            manager.ds.api = Mock(side_effect=AssertionError("network disabled"))
            manager.messagebox = Mock()
            manager.messagebox.askyesno.return_value = False
            try:
                root = tk.Tk()
            except tk.TclError:
                self.skipTest("Tk is unavailable in this Windows session")
            root.withdraw()
            try:
                root.deiconify = root.wm_deiconify = Mock()
                root.report_callback_exception = Mock()
                manager.panel(root)
                root.update_idletasks()
                self.assertFalse(root.winfo_ismapped())
                widgets = list(children(root))
                self.assertTrue(
                    any(
                        isinstance(w, tk.Label) and "今日请求  0 次" in w.cget("text")
                        for w in widgets
                    )
                )
                buttons = {w.cget("text"): w for w in widgets if isinstance(w, tk.Button)}
                entry = next(w for w in widgets if isinstance(w, tk.Entry))
                self.assertTrue(entry.cget("show"))
                value = secrets.token_urlsafe(32)
                entry.insert(0, value)
                buttons["保存密钥"].invoke()
                self.assertFalse(entry.get())
                self.assertNotIn(value.encode(), manager.ds.SECRET.read_bytes())
                buttons["暂停"].invoke()
                self.assertFalse(manager.ds.active())
                buttons["启用"].invoke()
                self.assertTrue(manager.ds.active())
                buttons["开启长期授权"].invoke()
                self.assertFalse(manager.ds.standing_enabled())
                manager.messagebox.askyesno.return_value = True
                buttons["开启长期授权"].invoke()
                self.assertTrue(manager.ds.standing_enabled())
                self.assertEqual(buttons["开启长期授权"].cget("text"), "撤销长期授权")
                buttons["开启长期授权"].invoke()
                self.assertFalse(manager.ds.standing_enabled())
                with patch.object(tk.Toplevel, "deiconify", return_value=None):
                    buttons["近 30 天用量"].invoke()
                    win = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
                    win.withdraw()
                    win.update_idletasks()
                    self.assertGreater(win.winfo_reqwidth(), 500)
                    win.destroy()
                manager.messagebox.askyesno.reset_mock()
                manager.messagebox.askyesno.return_value = False
                buttons["卸载"].invoke()
                manager.messagebox.askyesno.assert_called_once()
                self.assertTrue(manager.ds.active())
                manager.messagebox.showerror.assert_not_called()
                manager.ds.api.assert_not_called()
                root.report_callback_exception.assert_not_called()
                self.assertFalse(root.winfo_ismapped())
            finally:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
