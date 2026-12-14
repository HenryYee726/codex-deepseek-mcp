"""Backup-first installation. Source files and installed state are kept separate."""

import datetime
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("dscontrols", BASE / "manager.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def install(home):
    home = Path(home).absolute()
    root = home / "deepseek-mcp"
    config = home / "config.toml"
    folder = home / "backups" / "deepseek-mcp"
    if (
        home.resolve() != home
        or config.resolve() != config
        or folder.resolve() != folder
        or root.resolve() != root
    ):
        raise RuntimeError("Redirected install paths are not supported.")
    if not config.is_file():
        raise RuntimeError("Start Codex first. No config.toml found under CODEX_HOME.")
    # An uninstalled instance may have left the user's inbox intact.
    reuse = root.is_dir() and {p.name for p in root.iterdir()} == {"inbox"}
    if os.path.lexists(root) and not (
        reuse and (root / "inbox").is_dir() and (root / "inbox").resolve() == root / "inbox"
    ):
        raise RuntimeError(
            "Installation directory already exists. Use Manage.cmd or inspect it first."
        )
    before = config.read_bytes()
    python = Path(sys.executable)
    target = m.add_block(before, python, root)
    when = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = folder / ("config.before-deepseek." + when + ".toml")
    folder.mkdir(parents=True, exist_ok=True)
    with backup.open("xb") as f:
        f.write(before)
        f.flush()
        os.fsync(f.fileno())
    if backup.read_bytes() != before:
        raise RuntimeError("Backup verification failed. Configuration unchanged.")

    names = ["server.py", "manager.py"] + [n for n in m.ds.WHEELS if (BASE / n).is_file()]
    with tempfile.TemporaryDirectory(prefix="ds-install-", dir=home) as temp:
        stage = Path(temp)
        hashes = {}
        for name in names:
            data = (BASE / name).read_bytes()
            hashes[name] = m.sha(data)
            if name in m.ds.WHEELS and hashes[name] != m.ds.WHEELS[name]:
                raise RuntimeError("Download a fresh copy. Package checksum mismatch.")
            m.ds.atomic(stage / name, data)
            if m.sha((stage / name).read_bytes()) != hashes[name]:
                raise RuntimeError("Copy verification failed. Configuration unchanged.")
        manifest = dict(
            root=str(root),
            python=str(python),
            files=hashes,
            backup=backup.name,
            sha256=m.sha(before),
            injected_newline=bool(before and not before.endswith(b"\n")),
        )
        m.ds.atomic(stage / "installed.json", json.dumps(manifest, indent=2).encode())
        m.ds.atomic(stage / "enabled.flag", b"1")
        if not reuse:
            root.mkdir()
        added = []
        try:
            if not reuse:
                (root / "inbox").mkdir()
            for path in stage.iterdir():
                dest = root / path.name
                with dest.open("xb") as output:
                    added.append(dest)
                    output.write(path.read_bytes())
                if dest.read_bytes() != path.read_bytes():
                    raise RuntimeError("Installation verification failed.")
            m.ds.atomic(config, target, expected=before)
        except Exception:
            # Only roll back files created by this attempt. Never touch the user's inbox.
            for dest in added:
                dest.unlink(missing_ok=True)
            if not reuse and (root / "inbox").is_dir() and not any((root / "inbox").iterdir()):
                (root / "inbox").rmdir()
            if not any(root.iterdir()):
                root.rmdir()
            raise
    if m.entry(config.read_bytes()) != m.entry(target):
        raise RuntimeError("Configuration changed during setup. Inspect the deepseek entry.")
    print("DeepSeek MCP installed. Backup SHA-256:", m.sha(before))
    print("Backup:", backup)
    return root


def main():
    if sys.platform != "win32" or sys.version_info < (3, 10):
        raise SystemExit("Windows with Python 3.10+ is required.")
    if m.tk is None:
        raise SystemExit("Install Python with Tcl/Tk support.")
    try:
        import pypdf

        if not pypdf.PdfReader:
            raise ImportError
    except ImportError:
        raise SystemExit(
            "Download the Windows ZIP from Releases or install requirements.txt first."
        )
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not home.is_absolute() or str(home).startswith("\\\\"):
        raise SystemExit("CODEX_HOME must be an absolute path on this computer.")
    action = sys.argv[1] if len(sys.argv) > 1 else "install"
    if action not in ("install", "enable", "pause", "uninstall", "panel"):
        raise SystemExit("Unknown action.")
    root = home / "deepseek-mcp"
    if action == "install":
        root = install(home)
        if "--no-gui" in sys.argv[2:]:
            return
        action = "panel"
    manager = root / "manager.py"
    if (
        not (root / "installed.json").is_file()
        or not manager.is_file()
        or manager.resolve() != manager
    ):
        raise SystemExit("No local installation found. Run Install.cmd first.")
    windowed = Path(sys.executable).with_name("pythonw.exe")
    if not windowed.is_file():
        raise SystemExit("Install Python with pythonw and Tcl/Tk support.")
    subprocess.Popen([str(windowed), "-I", "-B", str(manager), action], cwd=root.parent)


if __name__ == "__main__":
    try:
        main()
    except (m.ds.Problem, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError) as exc:
        raise SystemExit(
            "Check the Codex configuration and write access. " + type(exc).__name__
        ) from None
