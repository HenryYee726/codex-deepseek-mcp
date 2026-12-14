"""Offline smoke test of a freshly extracted ZIP, without site-packages or credentials."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VERSION = "1.0.0"
NAME = f"codex-deepseek-mcp-{VERSION}-windows"

# This child is launched with -I -S. Dependencies must load from the verified ZIP.
CHECK = """
import importlib.util, os
from pathlib import Path
root = Path(os.environ["CODEX_HOME"]) / "deepseek-mcp"
spec = importlib.util.spec_from_file_location("controls", root/"manager.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import pypdf
assert ".whl" in pypdf.__file__
assert m.ds.active()
assert m.ds.call("deepseek_status", {})["key_configured"] is False
assert m.entry(m.CONFIG.read_bytes())["enabled"]
m.change("pause")
assert not m.ds.active()
m.change("enable")
assert m.ds.active()
m.change("uninstall")
assert not (root/"server.py").exists()
"""


def check(archive):
    expected = archive.with_suffix(".zip.sha256").read_text().split()[0]
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("Release hash mismatch")
    with tempfile.TemporaryDirectory(prefix="codex release ") as temp:
        base = Path(temp).resolve()
        home = base / "模拟用户" / ".codex"
        home.mkdir(parents=True)
        config = home / "config.toml"
        original = b'model = "unchanged"\n[projects.example]\ntrust_level = "trusted"\n'
        config.write_bytes(original)
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():
                if not (base / name).resolve().is_relative_to(base / NAME):
                    raise ValueError("Unexpected ZIP entry")
            z.extractall(base)
        src = base / NAME / "src"
        env = {
            k: os.environ[k]
            for k in ("SystemRoot", "WINDIR", "LANG", "LC_ALL", "COMSPEC", "PATH")
            if k in os.environ
        }
        env.update(
            {
                key: str(base)
                for key in (
                    "HOME",
                    "USERPROFILE",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "TEMP",
                    "TMP",
                    "TMPDIR",
                )
            }
        )
        env["CODEX_HOME"] = str(home)

        def run(args, payload=None):
            return subprocess.run(
                [sys.executable, "-I", "-B", "-S", *args],
                input=payload,
                cwd=base / NAME,
                env=env,
                check=True,
                timeout=35,
                stdout=subprocess.PIPE,
            ).stdout

        run([str(src / "install.py"), "install", "--no-gui"])
        svc = home / "deepseek-mcp" / "server.py"
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "deepseek_status", "arguments": {}},
            },
        ]
        stream = b"".join((json.dumps(x) + "\n").encode() for x in messages)
        results = [json.loads(v)["result"] for v in run([str(svc)], stream).splitlines()]
        assert len(results[1]["tools"]) == 5
        assert not json.loads(results[2]["content"][0]["text"])["key_configured"]
        run(["-c", CHECK])
        assert config.read_bytes() == original
        assert not (home / "AGENTS.md").exists()
        print(
            "PASS: ZIP integrity, isolated install, 5 tools, offline wheels, controls, clean rollback"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path, nargs="?", default=REPO / "dist" / (NAME + ".zip"))
    check(p.parse_args().archive)
