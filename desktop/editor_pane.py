"""Windows VS Code host and firmware test pane for the component library."""

from contextlib import closing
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
import time
import tkinter as tk
from tkinter import messagebox, ttk

import zipfile

from core import CATALOG, ROOT, Workspace
from theme import wrap_to_width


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
    parent = wintypes.HWND(host.winfo_id())
    # The Electron workbench must become a child before Windows recalculates
    # its client area. Both windows use per-monitor DPI coordinates.
    style = api.GetWindowLongW(hwnd, -16)
    api.SetWindowLongW(hwnd, -16, (style & ~0x80CF0000) | 0x46000000)
    api.SetParent.restype = wintypes.HWND
    ctypes.set_last_error(0)
    if not api.SetParent(hwnd, parent) and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())
    api.SetMenu(hwnd, None)
    fit_window(hwnd, host)
    return hwnd


def fit_window(hwnd, host):
    api = ctypes.windll.user32
    rect = wintypes.RECT()
    if api.GetClientRect(wintypes.HWND(host.winfo_id()), ctypes.byref(rect)):
        api.SetWindowPos(hwnd, None, 0, 0, rect.right, rect.bottom, 0x34)


def configure_display():
    if os.name == "nt":
        # Call before creating Tk's first HWND. Mixed DPI modes cause Electron
        # to paint desktop-relative content into a pane-sized backing surface.
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def compile_sketch(sketch, fqbn, cli, events):
    """Worker thread: compile with Arduino CLI; report ("compiled", (sketch, hex)) or ("error", msg)."""
    try:
        with tempfile.TemporaryDirectory(prefix="pid-compile-") as temp:
            folder = Path(temp)
            source = folder / "Robot" / "Robot.ino"
            source.parent.mkdir()
            source.write_bytes(sketch)
            result = subprocess.run(
                [cli, "compile", "--fqbn", fqbn, "--output-dir", str(folder / "build"), str(source.parent)],
                capture_output=True, text=True, errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise ValueError((result.stderr or result.stdout).strip())
            events.put(("compiled", (sketch, (folder / "build" / "Robot.ino.hex").read_bytes())))
    except Exception as err:  # reported to the user in the pane
        events.put(("error", str(err)))


def simulate(temp, robot, sketch, board, fqbn, cli, events):
    try:
        with temp as directory:
            folder = Path(directory)
            source = folder / "Robot" / "Robot.ino"
            source.parent.mkdir()
            source.write_bytes(sketch)
            result = subprocess.run(
                [cli, "compile", "--fqbn", fqbn, "--output-dir", str(folder / "build"),
                 str(source.parent)], capture_output=True, text=True, errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise ValueError((result.stderr or result.stdout).strip())
            store = Workspace(folder / "workspace.sqlite3")
            try:
                store.attach(board, "source", source)
                store.attach(board, "firmware", folder / "build/Robot.ino.hex")
                bundle = folder / "robot.zip"
                store.export(bundle, robot=robot)
            finally:
                store.db.close()
            project = folder / "project"
            with zipfile.ZipFile(bundle) as archive:
                archive.extractall(project)
            runner = project / "MuJoCo Runner.exe"
            command = [str(runner)] if runner.exists() else [sys.executable, "run_sim.py"]
            events.put(("status", "Simulation running"))
            subprocess.run(command + ["--project", "."], cwd=project, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        events.put(("done", "Simulation closed"))
    except Exception as err:
        events.put(("error", str(err)))


class EditorPane(ttk.Frame):
    def __init__(self, parent, library):
        super().__init__(parent, padding=8)
        self.library = library
        self.attempted = False
        self.board = self.process = self.hwnd = self.sketch = None
        self.busy = False
        self.events = queue.Queue()
        header = ttk.Frame(self)
        header.pack(fill="x", padx=4, pady=(4, 6))
        controls = ttk.Frame(header)
        controls.pack(side="right", padx=(8, 0))
        self.run = ttk.Button(controls, text="Run in Simulation", style="Primary.TButton", command=self.test)
        self.run.pack(side="left")
        self.open = ttk.Button(controls, text="Open VS Code", command=self.launch)
        ttk.Label(header, text="Target microcontroller").pack(anchor="w")
        self.target = ttk.Label(header, font=("Segoe UI", 15, "bold"))
        self.target.pack(anchor="w")
        self.details = ttk.Label(header)
        self.details.pack(anchor="w")
        self.note = tk.StringVar()
        wrap_to_width(ttk.Label(self, textvariable=self.note)).pack(
            side="bottom", fill="x", padx=4, pady=(4, 0)
        )
        self.host = tk.Frame(self, bg="#1e1e1e")
        self.host.pack(fill="both", expand=True)
        self.host.bind("<Map>", lambda _: self.after_idle(self.activate))
        self.host.bind("<Configure>", self.resize)
        self.poll_job = self.after(200, self.poll)
        self.bind("<Destroy>", self.destroyed)

    def destroyed(self, event):
        # Stop the polling timer when the pane goes away (e.g. the project is closed).
        if event.widget is self and self.poll_job:
            self.after_cancel(self.poll_job)
            self.poll_job = None

    def refresh(self):
        board = self.library.store.picks().get("board")
        if self.board != board:
            self.close()
            self.attempted = False
            self.board = board
            self.sketch = None
            self.note.set("Open the editor and save your sketch before testing." if board else "")
        self.target.configure(text=CATALOG[board]["name"] if board else "No microcontroller selected")
        self.details.configure(text=CATALOG[board]["specs"]["Processor"] if board else
                               "Choose a board in the library and add it to your assembly.")
        if self.process or not board:
            self.open.pack_forget()
        else:
            self.open.pack(side="left", before=self.run, padx=(0, 8))
        if board and self.winfo_ismapped() and not self.attempted:
            self.after_idle(self.activate)
        self.run.configure(text="Building…" if self.busy and self.library.project else "Run in Simulation",
                           state="normal" if board and not self.busy else "disabled")

    def activate(self):
        if self.board and self.winfo_ismapped() and not self.attempted:
            self.launch()

    def close(self):
        if self.hwnd:
            ctypes.windll.user32.PostMessageW(self.hwnd, 0x0010, 0, 0)
        elif self.process and self.process.poll() is None:
            self.process.terminate()
        self.process = self.hwnd = None

    def prepare_sketch(self):
        """The board's working sketch: in the open project's folder, or the app data folder."""
        project = getattr(self.library, "project", None)
        if project:
            folder = project.sketch_folder(self.board)
        else:
            folder = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PID Payloads" / "sketches" / self.board
        folder.mkdir(parents=True, exist_ok=True)
        self.sketch = folder / "Robot.ino"
        if not self.sketch.exists():
            asset = self.library.store.asset(self.board, "source")
            self.sketch.write_bytes(asset[1] if asset else
                                    (ROOT / "examples/RangeControl/RangeControl.ino").read_bytes())
        return self.sketch

    def open_external(self):
        """macOS/Linux: open the sketch in a normal VS Code window."""
        code = shutil.which("code") or next((str(p) for p in (
            Path("/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"),
            Path.home() / "Applications/Visual Studio Code.app/Contents/Resources/app/bin/code") if p.exists()), None)
        if not code:
            self.note.set(f"Install VS Code (with its 'code' command) to edit the sketch, or edit {self.sketch} in any editor.")
            self.refresh()
            return
        try:
            subprocess.Popen([code, "--new-window", str(self.sketch)])
        except OSError as err:
            self.note.set(str(err))
        else:
            self.note.set(f"VS Code opened in its own window (embedding needs Windows). Save, then Run in Simulation.  ·  {self.sketch}")
        self.refresh()

    def launch(self):
        if self.process or not self.board:
            return
        self.attempted = True
        try:
            if os.name != "nt":
                self.prepare_sketch()
                self.open_external()
                return
            exe = code_executable()
            self.prepare_sketch()
            if os.name != "nt":
                # Embedding VS Code needs Windows; elsewhere open it in its own window.
                self.open_external()
                return
            profile = tempfile.mkdtemp(prefix="pid-vscode-")
            user = Path(profile) / "User"
            user.mkdir()
            settings = {
                "workbench.startupEditor": "none",
                "workbench.tips.enabled": False,
                "workbench.colorTheme": "Default Dark Modern",
                "workbench.activityBar.location": "hidden",
                "window.titleBarStyle": "native",
                "window.menuBarVisibility": "hidden",
                "editor.minimap.enabled": False,
                "breadcrumbs.enabled": False,
                "chat.disableAIFeatures": True,
                "workbench.secondarySideBar.defaultVisibility": "hidden",
                "extensions.ignoreRecommendations": True,
                "window.commandCenter": False,
                "files.associations": {"*.ino": "cpp"},
            }
            (user / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
            self.process = subprocess.Popen([
                str(exe), "--new-window", "--skip-welcome", "--skip-release-notes",
                "--disable-gpu", "--user-data-dir", profile, str(self.sketch),
            ])
            self.deadline = time.monotonic() + 45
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
            fit_window(self.hwnd, self.host)

    def poll(self):
        if not self.winfo_exists():  # the project was closed
            return
        if self.process and self.process.poll() is not None:
            self.process = self.hwnd = None
            self.refresh()
        if self.process and not self.hwnd and os.name == "nt":
            try:
                self.hwnd = embed_window(self.process.pid, self.host)
                if not self.hwnd and time.monotonic() >= self.deadline:
                    self.close()
                    self.note.set("VS Code did not open in time. Choose Open VS Code to retry.")
                    self.refresh()
                if self.hwnd:
                    self.note.set("Save with Ctrl+S before testing.")
                    self.refresh()
            except OSError as err:
                self.close()
                self.note.set(str(err))
                self.refresh()
        while not self.events.empty():
            kind, message = self.events.get_nowait()
            if kind == "compiled":
                self.busy = False
                self.run_compiled(*message)
                continue
            if kind in ("done", "error"):
                self.busy = False
                self.refresh()
            if kind == "error":
                self.note.set("Test failed. Check the build or simulation output.")
                messagebox.showerror("Firmware test failed", message, parent=self)
            else:
                self.note.set(message)
        self.poll_job = self.after(200, self.poll)

    def test(self):
        """Compile the saved sketch, attach it to this project, and run it in the Simulation tab."""
        cli = shutil.which("arduino-cli")
        store = self.library.store
        if not cli:
            install = ("brew install arduino-cli" if sys.platform == "darwin" else "install Arduino CLI")
            self.note.set(f"Compiling needs Arduino CLI: {install}, then  arduino-cli core install arduino:avr")
            return
        if not store.picks().get("sensor"):
            self.note.set("Add the range sensor to your assembly before testing.")
            return
        try:
            sketch = (self.sketch or self.prepare_sketch()).read_bytes()
            fqbn = json.loads(store.asset(self.board, "model")[1])["fqbn"]
        except (ValueError, OSError, KeyError, TypeError) as err:
            self.note.set(str(err))
            return
        simulation = self.library.simulation
        if not self.library.save_bindings() or not simulation.prepare_robot(select_tab=False):
            self.note.set(simulation.info.get())
            return
        if self.library.project:
            worker, args = compile_sketch, (sketch, fqbn, cli, self.events)
        else:
            temp = tempfile.TemporaryDirectory(prefix="pid-test-")
            try:
                folder = Path(temp.name)
                robot = simulation.doc.snapshot(folder / "scene") if simulation.doc else None
                with closing(sqlite3.connect(folder / "workspace.sqlite3")) as snapshot:
                    store.db.backup(snapshot)
            except (ValueError, OSError, sqlite3.Error, RuntimeError) as err:
                temp.cleanup()
                self.note.set(str(err))
                return
            worker, args = simulate, (temp, robot, sketch, self.board, fqbn, cli, self.events)
        self.busy = True
        self.refresh()
        self.note.set("Compiling saved sketch for " + fqbn)
        threading.Thread(target=worker, daemon=True, args=args).start()

    def run_compiled(self, sketch, firmware):
        """Back on the UI thread: attach the new build and run it on the robot in Simulation."""
        store = self.library.store
        try:
            with tempfile.TemporaryDirectory(prefix="pid-build-") as temp:
                source, hexfile = Path(temp) / "Robot.ino", Path(temp) / "Robot.ino.hex"
                source.write_bytes(sketch)
                hexfile.write_bytes(firmware)
                store.attach(self.board, "source", source)
                store.attach(self.board, "firmware", hexfile)
        except (ValueError, OSError, sqlite3.Error) as err:
            self.note.set(f"Built, but couldn't attach the firmware: {err}")
            self.refresh()
            return
        self.note.set("Firmware built and attached. Running in the Simulation tab.")
        self.refresh()
        sim = self.library.simulation
        self.library.tabs.select(sim)
        sim.run_on_robot()
