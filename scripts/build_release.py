"""Build a deterministic Windows ZIP from an explicit allowlist and verified wheels."""

import argparse
import ast
import hashlib
import io
import json
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLUG = "codex-deepseek-mcp"
VERSION = "1.2.1"
FILES = (
    "LICENSE",
    "README.md",
    "docs/usage.md",
    "examples/AGENTS.optional.md",
    "Install.cmd",
    "Manage.cmd",
    "Enable.cmd",
    "Pause.cmd",
    "Uninstall.cmd",
    "scripts/run.cmd",
    "src/install.py",
    "src/manager.py",
    "src/server.py",
    "requirements.txt",
)


def wheel_map():
    tree = ast.parse((ROOT / "src/server.py").read_text(encoding="utf-8"))
    return next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "WHEELS"
    )


def acquire(filename, digest, cache):
    if cache:
        blob = (cache / filename).read_bytes()
    else:
        pkg, version = filename.split("-")[:2]
        with urllib.request.urlopen(f"https://pypi.org/pypi/{pkg}/{version}/json", timeout=30) as r:
            listing = json.load(r)
        url = next(item["url"] for item in listing["urls"] if item["filename"] == filename)
        if not url.startswith("https://files.pythonhosted.org/"):
            raise ValueError("Unexpected wheel host")
        with urllib.request.urlopen(url, timeout=60) as response:
            blob = response.read(10_000_000)
    if hashlib.sha256(blob).hexdigest() != digest:
        raise ValueError("Checksum mismatch: " + filename)
    return blob


def create(output, cache):
    output.mkdir(exist_ok=True, parents=True)
    name = f"{SLUG}-{VERSION}-windows"
    path = output / (name + ".zip")
    entries = {}
    for file in FILES:
        if (ROOT / file).resolve() != ROOT / file:
            raise RuntimeError("Refusing symlink in release inputs")
        text = (ROOT / file).read_text(encoding="utf-8")
        if file.endswith(".cmd"):
            text = text.replace("\n", "\r\n")
        entries[file] = text.encode()
    for filename, digest in wheel_map().items():
        blob = acquire(filename, digest, cache)
        entries["src/" + filename] = blob
        with zipfile.ZipFile(io.BytesIO(blob)) as wheel:
            license_path = next(n for n in wheel.namelist() if n.endswith("/LICENSE"))
            entries["licenses/" + filename.split("-")[0] + ".txt"] = wheel.read(license_path)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for fname, blob in sorted(entries.items()):
            info = zipfile.ZipInfo(name + "/" + fname, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_bytes(f"{digest}  {path.name}\n".encode())
    print(path.name, digest, len(entries), "files")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=ROOT / "dist")
    p.add_argument("--wheel-dir", type=Path, help="Use matching offline wheels instead of PyPI")
    args = p.parse_args()
    create(args.output, args.wheel_dir)
