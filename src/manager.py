"""DeepSeek MCP personal controls for Windows. Run with python[w] -I -B."""

import hashlib
import importlib.util
import json
import os
import queue
import re
import sys
import threading
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import messagebox
except ImportError:
    tk = messagebox = None

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("ds_local_server", HERE / "server.py")
ds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ds)
try:
    import tomllib as toml
except ImportError:
    import tomli as toml
CONFIG = HERE.parent / "config.toml"
META = HERE / "installed.json"
BACKUPS = HERE.parent / "backups" / "deepseek-mcp"
TITLE = "DeepSeek MCP"
START = "# >>> DeepSeek MCP | local tools v1 >>>"
STOP = "# <<< DeepSeek MCP | local tools v1 <<<"
CONFIG_HEAD = "[mcp_servers.deepseek]"
RUN = "已启用"
OFF = "已暂停"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def entry(data):
    return toml.loads(data.decode("utf-8-sig")).get("mcp_servers", {}).get("deepseek")


def render(python, folder, enabled=True):
    def quote(value):
        return json.dumps(str(value), ensure_ascii=False)

    return "\n".join(
        [
            START,
            CONFIG_HEAD,
            "command = " + quote(python),
            'args = ["-I", "-B", "-u", ' + quote(folder / "server.py") + "]",
            "enabled = " + str(enabled).lower(),
            "startup_timeout_sec = 15",
            "tool_timeout_sec = 240",
            'default_tools_approval_mode = "prompt"',
            'tools.deepseek_status.approval_mode = "auto"',
            STOP,
            "",
        ]
    )


def add_block(original, python, folder):
    if entry(original) is not None or START.encode() in original or STOP.encode() in original:
        raise ds.Problem("检测到同名服务或残留标记，未覆盖原有设置。")
    sep = b"\r\n" if b"\r\n" in original else b"\n"
    if original and not original.endswith(b"\n"):
        original += sep
    data = original + render(python, folder).encode("utf-8").replace(b"\n", sep)
    if not entry(data).get("enabled"):
        raise ds.Problem("无法生成有效的 Codex 配置。")
    return data


def metadata():
    if not META.is_file() or HERE.name != "deepseek-mcp" or HERE.parent.resolve() != HERE.parent:
        raise ds.Problem("未找到本工具安装记录。")
    record = json.loads(META.read_text("utf-8"))
    if record.get("root") != str(HERE):
        raise ds.Problem("工具目录发生变化，请核对安装路径。")
    return record


def backup_path(m):
    p = BACKUPS / m["backup"]
    if (
        p.parent != BACKUPS
        or p.resolve() != p
        or not p.is_file()
        or sha(p.read_bytes()) != m["sha256"]
    ):
        raise ds.Problem("原始备份不在预期位置或校验值不匹配。不会用它覆盖现有配置。")
    return p


def owned(data):
    item = entry(data)
    if item is not None:
        args = item.get("args") or []
        if not args or Path(args[-1]) != HERE / "server.py":
            raise ds.Problem("同名 MCP 已被其他服务占用，未覆盖该项。")
    return item


def alter(data, action, m):
    current = owned(data)
    if current is None:
        if action == "enable":
            return add_block(data, Path(m["python"]), HERE)
        return data
    lines = data.splitlines(keepends=True)
    # Retain all unrelated bytes, even if the app added a new section at EOF.
    rx = re.compile(rb'^\s*\[mcp_servers\.(?:deepseek|"deepseek"|\'deepseek\')\]\s*(?:#.*)?$')
    matches = [i for i, line in enumerate(lines) if rx.match(line)]
    if len(matches) != 1:
        raise ds.Problem("服务配置的格式已改变，已停止自动改写。可在 Codex 的 MCP 设置中手动停用。")
    k = matches[0]
    if action == "uninstall":
        begin = k - 1 if k > 0 and lines[k - 1].strip() == START.encode() else k
        last = k + 1
        while last < len(lines):
            t = lines[last].strip()
            if t == STOP.encode():
                last += 1
                break
            if t.startswith(b"[") and not re.match(rb"^\[mcp_servers\.deepseek\.", t):
                break
            last += 1
        while last > k + 1 and (
            not lines[last - 1].strip()
            or (
                lines[last - 1].lstrip().startswith(b"#")
                and lines[last - 1].strip() != STOP.encode()
            )
        ):
            last -= 1
        candidate = b"".join(lines[:begin] + lines[last:])
        if m.get("injected_newline") and sha(candidate.rstrip(b"\r\n")) == m["sha256"]:
            candidate = candidate.rstrip(b"\r\n")
    else:
        if action not in ("enable", "pause"):
            raise ds.Problem("不支持的操作。")
        value = b"true" if action == "enable" else b"false"
        changed = False
        for i in range(k + 1, len(lines)):
            if lines[i].lstrip().startswith(b"["):
                break
            found = re.match(rb"^\s*enabled\s*=\s*(true|false)\b", lines[i])
            if found:
                lines[i] = lines[i][: found.start(1)] + value + lines[i][found.end(1) :]
                changed = True
                break
        if not changed:
            nl = b"\r\n" if lines[k].endswith(b"\r\n") else b"\n"
            lines.insert(k + 1, b"enabled = " + value + nl)
        candidate = b"".join(lines)
    expected = toml.loads(data.decode("utf-8-sig"))
    if action == "uninstall":
        del expected["mcp_servers"]["deepseek"]
        if not expected["mcp_servers"] and "mcp_servers" not in toml.loads(
            candidate.decode("utf-8-sig")
        ):
            del expected["mcp_servers"]
    else:
        expected["mcp_servers"]["deepseek"]["enabled"] = action == "enable"
    if toml.loads(candidate.decode("utf-8-sig")) != expected:
        raise ds.Problem("检查到可能影响其他设置，已取消改写。")
    return candidate


def change(action):
    m = metadata()
    if action in ("pause", "uninstall"):
        ds.ACTIVE.unlink(missing_ok=True)
    if CONFIG.resolve() != CONFIG or not CONFIG.is_file():
        raise ds.Problem("配置文件不在预期位置。")
    data = CONFIG.read_bytes()
    new = alter(data, action, m)
    if new != data:
        ds.atomic(CONFIG, new, expected=data)
    if action == "enable":
        ds.atomic(ds.ACTIVE, b"1")
    if action == "uninstall":
        # No recursive deletion. Keep all input documents, backups and foreign files.
        for p in (
            ds.SECRET,
            ds.LEDGER,
            HERE / "usage.sqlite3-journal",
            HERE / "usage.sqlite3-wal",
            HERE / "usage.sqlite3-shm",
        ):
            p.unlink(missing_ok=True)
        if ds.INBOX.is_dir() and not any(ds.INBOX.iterdir()):
            ds.INBOX.rmdir()
        for name in ("server.py", "manager.py", *ds.WHEELS):
            path = HERE / name
            if (
                path.is_file()
                and path.resolve() == path
                and sha(path.read_bytes()) == m["files"].get(name)
            ):
                path.unlink()
        META.unlink(missing_ok=True)
        if HERE.is_dir() and not any(HERE.iterdir()):
            HERE.rmdir()


def explain(e):
    if isinstance(e, ds.Problem):
        return str(e)
    if isinstance(e, PermissionError):
        return "文件被占用或不可写。请关闭其他控制台和 Codex 后重试。"
    return "操作未完成。请检查配置、文件权限和安装目录。错误类型 " + type(e).__name__


def confirm_remove(root):
    if not messagebox.askyesno(
        "卸载 DeepSeek MCP",
        "将关闭工具、移除本服务的注册项、程序、加密密钥和本机请求计数。\n\n"
        "保留原始配置备份、输入文档及其他 Codex 配置。已发送的请求无法撤销。是否继续？",
        parent=root,
        default="no",
        icon="warning",
    ):
        return False
    change("uninstall")
    messagebox.showinfo(
        TITLE, "已卸载。请重启 Codex。原始备份、控制台快捷入口和你放入的资料已保留。", parent=root
    )
    return True


def panel(root):
    root.title(TITLE + "  ·  本机控制台")
    root.configure(bg="#f2f5f8")
    root.resizable(False, False)
    fg, muted, blue, white = "#10263e", "#516477", "#1553a5", "#ffffff"
    font = "Microsoft YaHei UI"

    def label(parent, txt, size=10, color=fg, bold=False, **kw):
        return tk.Label(
            parent,
            text=txt,
            bg=parent.cget("background"),
            fg=color,
            font=(font, size, "bold" if bold else "normal"),
            anchor="w",
            justify="left",
            **kw,
        )

    def button(parent, title, command, color=fg, bg="#e7edf5"):
        return tk.Button(
            parent,
            text=title,
            command=command,
            relief="flat",
            cursor="hand2",
            bg=bg,
            fg=color,
            font=(font, 10, "bold"),
            bd=0,
            padx=13,
            pady=7,
            activebackground="#cfdef1",
            activeforeground=fg,
        )

    def guard(fn):
        def run():
            try:
                return fn()
            except Exception as exc:
                messagebox.showerror(TITLE, explain(exc), parent=root)

        return run

    head = tk.Frame(root, bg=fg, padx=24, pady=19)
    head.pack(fill="x")
    label(head, "DeepSeek MCP", 17, white, True).pack(anchor="w")
    label(head, "Codex 本机工具    /    deepseek-flash", 10, "#b3d6ff").pack(
        anchor="w", pady=(2, 0)
    )
    body = tk.Frame(root, bg=root.cget("bg"), padx=20, pady=16)
    body.pack(fill="both")
    status = label(body, "", 11, fg, True)
    status.pack(fill="x", pady=(0, 12))
    card = tk.Frame(body, bg=white, padx=16, pady=14)
    card.pack(fill="x")
    label(card, "API 密钥", 11, fg, True).pack(anchor="w")
    label(card, "只在本机输入，使用 Windows 当前账户加密。留空不会更改密钥。", 9, muted).pack(
        anchor="w", pady=(3, 8)
    )
    row = tk.Frame(card, bg=white)
    row.pack(fill="x")
    box = tk.Entry(
        row,
        show="●",
        font=("Consolas", 12),
        width=34,
        relief="solid",
        bd=1,
        exportselection=False,
        highlightthickness=1,
        highlightbackground="#c4cfdb",
    )
    box.pack(side="left", expand=True, fill="both", padx=(0, 10))
    note = tk.StringVar()

    def refresh():
        enabled = ds.active() and (owned(CONFIG.read_bytes()) or {}).get("enabled", False)
        status.configure(
            text="{}    ·    {}    ·    今日请求  {} / {}".format(
                RUN if enabled else OFF,
                "已保存密钥" if ds.SECRET.is_file() else "待录入密钥",
                ds.allowance(),
                ds.DAY_LIMIT,
            ),
            fg="#07644c" if enabled else "#8c4a05",
        )

    def save():
        value = box.get().strip()
        box.delete(0, "end")
        ds.save_key(value)
        refresh()
        note.set("已加密保存。点「验证连接」即可检查账户，密钥不会显示在对话中。")

    button(row, "保存密钥", guard(save), white, blue).pack(side="left")
    box.bind("<Return>", lambda _: guard(save)())

    def test():
        q = queue.Queue()
        test_button.configure(state="disabled")
        note.set("正在访问 api.deepseek.com/models，不提交对话或文件…")

        def work():
            try:
                ds.verify_account()
                q.put("已通过在线鉴权，账户可用 deepseek-flash。未调用付费推理。")
            except Exception as exc:
                q.put(explain(exc))

        def finish():
            if q.empty():
                root.after(90, finish)
                return
            note.set(q.get())
            test_button.configure(state="normal")

        threading.Thread(target=work, daemon=True).start()
        finish()

    def toggle(which):
        change(which)
        refresh()
        note.set(
            (
                "已启用。请重启 Codex，打开新对话。"
                if which == "enable"
                else "已暂停。新请求被阻止，已经发出的请求可能继续完成。"
            )
        )

    toolbar = tk.Frame(body, bg=body.cget("bg"))
    toolbar.pack(fill="x", pady=(15, 6))
    test_button = button(toolbar, "验证连接", guard(test), white, blue)
    test_button.pack(side="left", padx=(0, 8))
    for title, which in (("启用", "enable"), ("暂停", "pause")):
        button(toolbar, title, guard(lambda w=which: toggle(w))).pack(side="left", padx=(0, 8))
    button(
        toolbar,
        "卸载",
        guard(lambda: confirm_remove(root) and root.destroy()),
        "#962d28",
        "#fbe9e7",
    ).pack(side="right")
    note.set("首次接入或切换状态后，请重启 Codex。密钥更新后无需重启。")
    label(body, "", 9, muted, textvariable=note, wraplength=460, height=3).pack(fill="x")
    folders = tk.Frame(body, bg=body.cget("bg"))
    folders.pack(fill="x", pady=(3, 7))
    button(folders, "打开资料目录", guard(lambda: os.startfile(str(ds.INBOX)))).pack(
        side="left", padx=(0, 8)
    )
    button(
        folders, "查看原始备份", guard(lambda: os.startfile(str(backup_path(metadata()).parent)))
    ).pack(side="left")
    label(
        body,
        "只有调用远程工具时才会发送所选内容。请勿放入未脱敏的私人材料。\n文件工具只读取资料目录内指定文件的文字，图片和扫描件请另行处理。",
        9,
        muted,
    ).pack(fill="x", pady=(2, 2))
    refresh()
    root.update_idletasks()
    root.geometry(
        "+%d+%d"
        % (
            max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2),
            max(0, (root.winfo_screenheight() - root.winfo_reqheight()) // 2),
        )
    )
    root.deiconify()
    box.focus_set()


def ui():
    if not tk:
        raise SystemExit("Install Python with Tcl/Tk support to use the control panel.")
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    root.withdraw()
    action = sys.argv[1] if len(sys.argv) > 1 else "panel"
    try:
        if action == "panel":
            panel(root)
            root.mainloop()
            return
        if action == "uninstall":
            confirm_remove(root)
        elif action in ("enable", "pause"):
            change(action)
            text = (
                "DeepSeek MCP 已启用。重启 Codex 后生效。"
                if action == "enable"
                else "已拦截新的 DeepSeek 请求。已发出的请求仍可能完成。重启 Codex 可移除本轮工具入口。"
            )
            if action == "enable" and not ds.SECRET.exists():
                text += "\n尚未录入密钥，请打开控制台设置。"
            messagebox.showinfo(TITLE, text, parent=root)
    except Exception as exc:
        messagebox.showerror(TITLE, explain(exc), parent=root)
    finally:
        try:
            root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    ui()
