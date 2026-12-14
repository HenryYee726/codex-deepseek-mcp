"""Offline MCP stdio smoke test. No successful tool call is made."""

import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

VERSION = "2025-06-18"
TIMEOUT = 20
DEFAULT_SERVER = Path(__file__).resolve().parents[1] / "src" / "server.py"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_stdout(pipe, lines):
    try:
        for line in pipe:
            lines.put(line)
    finally:
        lines.put(None)


def run_checks(proc):
    lines = queue.Queue()
    reader = threading.Thread(target=read_stdout, args=(proc.stdout, lines), daemon=True)
    reader.start()
    deadline = time.monotonic() + TIMEOUT

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def exchange(method, request_id=None, params=None):
        payload = {"jsonrpc": "2.0", "method": method}
        if request_id is not None:
            payload["id"] = request_id
        if params is not None:
            payload["params"] = params
        proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        proc.stdin.flush()
        if request_id is None:
            return None
        try:
            raw = lines.get(timeout=remaining())
        except queue.Empty:
            raise TimeoutError("timeout waiting for " + method) from None
        check(raw is not None, "premature stdout EOF on " + method)
        check(raw.endswith(b"\n"), "unterminated stdout on " + method)
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise ValueError("non-UTF-8 or non-JSON stdout on " + method) from None
        check(
            isinstance(msg, dict)
            and msg.get("jsonrpc") == "2.0"
            and msg.get("id") == request_id
            and "method" not in msg
            and (("result" in msg) != ("error" in msg)),
            "unexpected response or stdout pollution on " + method,
        )
        if "error" in msg:
            err = msg["error"]
            check(
                isinstance(err, dict)
                and type(err.get("code")) is int
                and isinstance(err.get("message"), str),
                "malformed error on " + method,
            )
        else:
            check(isinstance(msg["result"], dict), "malformed result on " + method)
        return msg

    init = exchange(
        "initialize",
        1,
        {
            "protocolVersion": VERSION,
            "capabilities": {},
            "clientInfo": {"name": "离线协议自检", "version": "1.0"},
        },
    ).get("result", {})
    check(init.get("protocolVersion") == VERSION, "wrong negotiated MCP version")
    check("tools" in init.get("capabilities", {}), "tools capability missing")
    exchange("notifications/initialized")
    tools = exchange("tools/list", 2, {}).get("result", {}).get("tools")
    check(isinstance(tools, list) and tools, "empty tools/list")
    names = set()
    target = None
    for tool in tools:
        check(isinstance(tool, dict), "malformed tool")
        name = tool.get("name")
        check(isinstance(name, str) and name and name not in names, "invalid tool name")
        names.add(name)
        schema = tool.get("inputSchema")
        check(isinstance(schema, dict) and schema.get("type") == "object", "invalid inputSchema")
        if target is None and (schema.get("required") or schema.get("minProperties", 0) > 0):
            target = name
    # The Chinese JSON-RPC id must survive a complete round trip.
    check(exchange("ping", "中文往返").get("result") == {}, "ping failed")
    unknown = exchange("offline/unknown_method", 4, {})
    check(unknown.get("error", {}).get("code") == -32601, "unknown method was not rejected")
    check(target is not None, "no tool whose schema rejects {}. Skipping unsafe call")
    missing = "offline_unknown_tool"
    while missing in names:
        missing += "_"
    for rid, name, reason in [(5, missing, "unknown tool"), (6, target, "empty arguments")]:
        msg = exchange("tools/call", rid, {"name": name, "arguments": {}})
        check(
            msg.get("error", {}).get("code") == -32602
            or msg.get("result", {}).get("isError") is True,
            reason + " was not rejected",
        )
    proc.stdin.close()
    check(proc.wait(timeout=remaining()) == 0, "server exited unsuccessfully")
    reader.join(timeout=remaining())
    check(not reader.is_alive() and lines.get_nowait() is None, "extra or unclosed stdout")
    return len(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--server",
        type=Path,
        default=DEFAULT_SERVER,
        help="Server script to copy and test (default: src/server.py)",
    )
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()
    args.server = args.server.resolve()
    if args.server.suffix.lower() != ".py" or not args.server.is_file():
        parser.error("--server must be a path to a Python script")
    python = shutil.which(args.python)
    if not python:
        parser.error("Python executable not found")
    with tempfile.TemporaryDirectory(prefix="stdio-verify-") as folder:
        script = Path(folder) / args.server.name
        shutil.copyfile(args.server, script)
        # Do not forward provider credentials or the user's home directory.
        env = {
            k: os.environ[k] for k in ("SystemRoot", "WINDIR", "LANG", "LC_ALL") if k in os.environ
        }
        env.update(
            {
                k: folder
                for k in (
                    "CODEX_HOME",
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
        # Preserve a venv's python symlink and disable bytecode writes.
        with subprocess.Popen(
            [os.path.abspath(python), "-I", "-B", "-u", str(script)],
            cwd=folder,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as proc:
            try:
                count = run_checks(proc)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3)
    print(f"PASS: MCP {VERSION}, {count} tools, UTF-8, ping, negative cases, clean stdout and EOF")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.TimeoutExpired, queue.Empty) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        sys.exit(1)
