"""Windows VS Code host and firmware test pane for the component library."""

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk
import zipfile

from core import CATALOG, ROOT, Workspace


def code_executable():
    for base, relative in (("LOCALAPPDATA", "Programs/Microsoft VS Code/Code.exe"),
                           ("ProgramFiles", "Microsoft VS Code/Code.exe")):
        path = Path(os.environ.get(base, "")) / relative
        if path.is_file():
            return path
    launcher = shutil.which("code")
    if launcher:
        path = Path(launcher).resolve().parent.parent / "Code.exe"
        if path.is_file():
            return path
    raise ValueError("Install VS Code for Windows, then reopen the editor.")


def embed_window(pid, host):
    api = ctypes.WinDLL("user32", use_last_error=True)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    matches = []

    @callback
    def inspect(hwnd, unused):
        owner = wintypes.DWORD()
        api.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid and api.IsWindowVisible(wintypes.HWND(hwnd)):
            name = ctypes.create_unicode_buffer(128)
            api.GetClassNameW(wintypes.HWND(hwnd), name, len(name))
            if name.value == "Chrome_WidgetWin_1":
                matches.append(hwnd)
        return True

    api.EnumWindows(inspect, 0)
    if not matches:
        return None
    hwnd = wintypes.HWND(matches[0])
    api.SetParent.restype = wintypes.HWND
    ctypes.set_last_error(0)
    if not api.SetParent(hwnd, wintypes.HWND(host.winfo_id())) and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())
    style = api.GetWindowLongW(hwnd, -16)
    api.SetWindowLongW(hwnd, -16, (style & ~0x80CF0000) | 0x40000000)
    api.SetWindowPos(hwnd, None, 0, 0, host.winfo_width(), host.winfo_height(), 0x34)
    return hwnd


def simulate(database, sketch, board, fqbn, cli, events):
    try:
        with tempfile.TemporaryDirectory(prefix="pid-test-") as temp:
            folder = Path(temp)
            source = folder / "Robot" / "Robot.ino"
            source.parent.mkdir()
            source.write_bytes(sketch)
            result = subprocess.run(
                [cli, "compile", "--fqbn", fqbn, "--output-dir", str(folder / "build"),
                 str(source.parent)], capture_output=True, text=True, errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise ValueError((result.stderr or result.stdout).strip())
            store = Workspace(database)
            try:
                store.attach(board, "source", source)
                store.attach(board, "firmware", folder / "build/Robot.ino.hex")
                bundle = folder / "robot.zip"
                store.export(bundle)
            finally:
                store.db.close()
            project = folder / "project"
            with zipfile.ZipFile(bundle) as archive:
                archive.extractall(project)
            runner = project / "MuJoCo Runner.exe"
            command = [str(runner)] if runner.exists() else [sys.executable, "run_sim.py"]
            events.put(("status", "Simulation running"))
            subprocess.run(command + ["--project", "."], cwd=project, check=True)
        events.put(("done", "Simulation closed"))
    except Exception as err:
        events.put(("done", str(err)))
    finally:
        database.unlink(missing_ok=True)


class EditorPane(ttk.Frame):
    def __init__(self, parent, library):
        super().__init__(parent, padding=8)
        self.library = library
        self.board = self.process = self.hwnd = None
        self.busy = False
        self.events = queue.Queue()
        self.target = ttk.Label(self, font=("Segoe UI", 15, "bold"))
        self.target.pack(anchor="w")
        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=6)
        self.open = ttk.Button(controls, text="Open VS Code", command=self.launch)
        self.open.pack(side="left")
        self.run = ttk.Button(controls, text="Test saved sketch in MuJoCo", command=self.test)
        self.run.pack(side="left", padx=8)
        self.note = tk.StringVar()
        ttk.Label(self, textvariable=self.note, wraplength=520).pack(anchor="w")
        self.host = tk.Frame(self, bg="#1e1e1e")
        self.host.pack(fill="both", expand=True)
        self.host.bind("<Configure>", self.resize)
        self.after(200, self.poll)

    def refresh(self):
        board = self.library.store.picks().get("board")
        if self.board != board:
            self.close()
            self.board = board
            self.note.set("Open the editor and save your sketch before testing." if board else "")
        self.target.configure(text=(CATALOG[board]["name"] + "  ·  " +
                              CATALOG[board]["specs"]["Processor"]) if board else
                              "Add a microcontroller to your assembly")
        self.open.configure(state="normal" if board and not self.process else "disabled")
        self.run.configure(state="normal" if board and self.hwnd and not self.busy else "disabled")

    def close(self):
        if self.hwnd:
            ctypes.windll.user32.PostMessageW(self.hwnd, 0x0010, 0, 0)
        elif self.process and self.process.poll() is None:
            self.process.terminate()
        self.process = self.hwnd = None

    def launch(self):
        try:
            exe = code_executable()
            folder = Path(os.environ["LOCALAPPDATA"]) / "PID Payloads" / "sketches" / self.board
            folder.mkdir(parents=True, exist_ok=True)
            self.sketch = folder / "Robot.ino"
            if not self.sketch.exists():
                asset = self.library.store.asset(self.board, "source")
                self.sketch.write_bytes(asset[1] if asset else
                                        (ROOT / "examples/RangeControl/RangeControl.ino").read_bytes())
            profile = tempfile.mkdtemp(prefix="pid-vscode-")
            self.process = subprocess.Popen([str(exe), "--new-window", "--user-data-dir", profile,
                                            str(self.sketch)])
            process = self.process
            def cleanup():
                process.wait()
                shutil.rmtree(profile, ignore_errors=True)
            threading.Thread(target=cleanup, daemon=True).start()
            self.note.set("Starting VS Code…")
        except (OSError, ValueError) as err:
            self.note.set(str(err))
        self.refresh()

    def resize(self, event):
        if self.hwnd:
            ctypes.windll.user32.MoveWindow(self.hwnd, 0, 0, event.width, event.height, True)

    def poll(self):
        if self.process and self.process.poll() is not None:
            self.process = self.hwnd = None
            self.refresh()
        if self.process and not self.hwnd:
            try:
                self.hwnd = embed_window(self.process.pid, self.host)
                if self.hwnd:
                    self.note.set("Save with Ctrl+S before testing.")
                    self.refresh()
            except OSError as err:
                self.close()
                self.note.set(str(err))
                self.refresh()
        while not self.events.empty():
            kind, message = self.events.get_nowait()
            if kind == "done":
                self.busy = False
                self.refresh()
            self.note.set(message)
        self.after(200, self.poll)

    def test(self):
        cli = shutil.which("arduino-cli")
        store = self.library.store
        if not cli:
            self.note.set("Install Arduino CLI and the arduino:avr core to compile the sketch.")
            return
        if not store.picks().get("sensor"):
            self.note.set("Add the range sensor to your assembly before testing.")
            return
        if not self.library.save_bindings():
            return
        try:
            sketch = self.sketch.read_bytes()
            fqbn = json.loads(store.asset(self.board, "model")[1])["fqbn"]
            with tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False) as file:
                database = Path(file.name)
            snapshot = sqlite3.connect(database)
            try:
                store.db.backup(snapshot)
            finally:
                snapshot.close()
        except (ValueError, OSError, sqlite3.Error) as err:
            self.note.set(str(err))
            return
        self.busy = True
        self.refresh()
        self.note.set("Compiling saved sketch for " + fqbn)
        threading.Thread(target=simulate, daemon=True,
                         args=(database, sketch, self.board, fqbn, cli, self.events)).start()
