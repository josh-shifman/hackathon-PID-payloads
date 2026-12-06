"""Firmware editing and testing, with an embedded VS Code host on Windows."""

from contextlib import closing
import ctypes
from ctypes import wintypes
import errno
import hashlib
import json
import os
from pathlib import Path
import queue
import re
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
from theme import ACCENT, LINE, PANEL, SELECTED, SURFACE, TEXT, wrap_to_width


SOURCE_SUFFIXES = {".ino", ".c", ".cpp", ".h", ".hpp"}
TOKEN_COLORS = {
    "comment": "#526c47", "string": "#934328", "directive": "#75439a",
    "keyword": "#225d9f", "number": "#386840", "call": "#78580b",
}
ARDUINO_TOKENS = re.compile(
    r'(?P<comment>//[^\n]*|/\*[\s\S]*?(?:\*/|\Z))'
    r"""|(?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')"""
    r'|(?P<directive>^[ \t]*#\s*\w+)'
    r'|(?P<keyword>\b(?:void|bool|byte|char|int|long|short|float|double|unsigned|signed|const|'
    r'static|volatile|auto|class|struct|enum|if|else|switch|case|for|while|do|break|continue|'
    r'return|true|false|HIGH|LOW|INPUT|OUTPUT|INPUT_PULLUP)\b)'
    r'|(?P<number>\b(?:0[xX][0-9a-fA-F]+|[0-9]+(?:\.[0-9]*)?)(?:[uUlLfF]+)?\b)'
    r'|(?P<call>\b[A-Za-z_]\w*(?=[ \t]*\())',
    re.MULTILINE,
)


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


def reserve_code_profile(sketch):
    """Keep trust decisions for this sketch folder and isolate simultaneous IDEs."""
    import msvcrt

    folder = os.path.normcase(str(sketch.parent.resolve()))
    key = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:20]
    root = Path(os.environ["LOCALAPPDATA"]) / "PID Payloads" / "vscode" / key
    root.mkdir(parents=True, exist_ok=True)
    slot = 0
    while True:
        lease = (root / f"{slot}.lock").open("a+b")
        try:
            lease.seek(0)
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
            return root / str(slot), lease
        except OSError as err:
            lease.close()
            if err.errno != errno.EACCES:
                raise
            slot += 1


def start_code(exe, profile, *args):
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    return subprocess.Popen([str(exe), "--user-data-dir", str(profile), *args], env=env)


def is_docked(hwnd, host):
    api = ctypes.windll.user32
    api.GetParent.restype = wintypes.HWND
    return api.IsWindow(hwnd) and api.GetParent(hwnd) == host.winfo_id()


def focus_code(hwnd, host):
    if not host.winfo_viewable() or not is_docked(hwnd, host):
        return
    api = ctypes.windll.user32
    api.GetAncestor.restype = api.GetForegroundWindow.restype = wintypes.HWND
    root = api.GetAncestor(wintypes.HWND(host.winfo_id()), 2)  # GA_ROOT
    if api.GetForegroundWindow() not in (root, hwnd.value):
        return
    # Re-resolve the Chromium input window each time. A workbench reload
    # can replace the renderer while retaining the same outer window.
    api.FindWindowExW.restype = wintypes.HWND
    renderer = api.FindWindowExW(hwnd, None, "Chrome_RenderWidgetHostHWND", None)
    api.SetFocus(wintypes.HWND(renderer) if renderer else hwnd)


def embed_window(pid, host):
    api = ctypes.WinDLL("user32", use_last_error=True)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    api.GetWindow.restype = wintypes.HWND
    matches = []

    @callback
    def inspect(hwnd, unused):
        owner = wintypes.DWORD()
        api.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if (owner.value == pid and api.IsWindowVisible(wintypes.HWND(hwnd))
                and not api.GetWindow(wintypes.HWND(hwnd), 4)):  # GW_OWNER: skip owned dialogs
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


def compile_sketch(sketch, fqbn, cli, events, companions, assembly):
    """Worker thread: compile with Arduino CLI; report the build together with the expected assembly."""
    try:
        with tempfile.TemporaryDirectory(prefix="pid-compile-") as temp:
            folder = Path(temp)
            source = folder / "Robot" / "Robot.ino"
            source.parent.mkdir()
            source.write_bytes(sketch)
            for relative, content in companions.items():
                part = source.parent / relative
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(content)
            result = subprocess.run(
                [cli, "compile", "--fqbn", fqbn, "--output-dir", str(folder / "build"), str(source.parent)],
                capture_output=True, text=True, errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise ValueError((result.stderr or result.stdout).strip())
            events.put(("compiled", (sketch, (folder / "build" / "Robot.ino.hex").read_bytes(), assembly)))
    except Exception as err:  # reported to the user in the pane
        events.put(("error", str(err)))


def simulate(temp, robot, sketch, board, fqbn, cli, events, companions):
    try:
        with temp as directory:
            folder = Path(directory)
            source = folder / "Robot" / "Robot.ino"
            source.parent.mkdir()
            source.write_bytes(sketch)
            for relative, content in companions.items():
                part = source.parent / relative
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(content)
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
            if os.name == "nt" and runner.is_file():
                command = [str(runner)]
            else:
                python = sys.executable
                if sys.platform == "darwin":
                    launcher = Path(sys.executable).with_name("mjpython")
                    python = str(launcher) if launcher.is_file() else "mjpython"
                command = [python, "run_sim.py"]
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
        self.code_profile = None
        self.busy = False
        self.buffer = self.open_file = None
        self.dirty = False
        self.shortcuts = {}
        self.events = queue.Queue()
        header = ttk.Frame(self)
        header.pack(fill="x", padx=4, pady=(4, 6))
        controls = ttk.Frame(header)
        controls.pack(side="right", padx=(8, 0))
        self.run = ttk.Button(controls, text="Run in Simulation", style="Primary.TButton", command=self.test)
        self.run.pack(side="left")
        self.open = ttk.Button(controls, text="Open VS Code", command=self.open_sketch)
        ttk.Label(header, text="Target microcontroller").pack(anchor="w")
        self.target = ttk.Label(header, font=("Segoe UI", 15, "bold"))
        self.target.pack(anchor="w")
        self.details = ttk.Label(header)
        self.details.pack(anchor="w")
        self.note = tk.StringVar()
        wrap_to_width(ttk.Label(self, textvariable=self.note)).pack(
            side="bottom", fill="x", padx=4, pady=(4, 0)
        )
        self.host = tk.Frame(self, bg=SURFACE)
        self.host.pack(fill="both", expand=True)
        if sys.platform == "darwin":
            self.font_size = 13
            self.zoom_out = ttk.Button(
                controls, text="A−", width=3, command=lambda: self.zoom(-1)
            )
            self.zoom_in = ttk.Button(
                controls, text="A+", width=3, command=lambda: self.zoom(1)
            )
            self.zoom_out.pack(side="left", before=self.run, padx=(0, 3))
            self.zoom_in.pack(side="left", before=self.run, padx=(0, 8))
            style = ttk.Style(self)
            style.configure(
                "Firmware.Treeview", background=PANEL, fieldbackground=PANEL,
                foreground=TEXT, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                borderwidth=0,
            )
            style.map(
                "Firmware.Treeview", background=[("selected", SELECTED)],
                foreground=[("selected", TEXT)],
            )
            self.save = ttk.Button(
                controls, text="Save sketch", command=self.save_sketch, state="disabled"
            )
            self.save.pack(side="left", before=self.run, padx=(0, 8))
            body = ttk.Panedwindow(self.host, orient="horizontal")
            body.pack(fill="both", expand=True)
            sidebar = ttk.Frame(body, width=215, padding=(8, 5))
            editor = ttk.Frame(body)
            body.add(sidebar, weight=0)
            body.add(editor, weight=1)
            ttk.Label(sidebar, text="Microcontrollers").pack(anchor="w", pady=(0, 6))
            self.files = ttk.Treeview(
                sidebar, show="tree", selectmode="browse", style="Firmware.Treeview"
            )
            file_scroll = ttk.Scrollbar(
                sidebar, command=self.files.yview
            )
            file_scroll.pack(side="right", fill="y")
            self.files.configure(yscrollcommand=file_scroll.set)
            self.files.pack(fill="both", expand=True)
            self.files.column("#0", width=205, minwidth=120)
            self.files.bind("<<TreeviewSelect>>", self.select_file)
            self.file_paths = {}
            scrollbar = ttk.Scrollbar(editor)
            scrollbar.pack(side="right", fill="y")
            self.buffer = tk.Text(
                editor, bg=SURFACE, fg=TEXT, insertbackground=TEXT,
                selectbackground=SELECTED, selectforeground=TEXT, font=("Menlo", self.font_size), padx=12, pady=10,
                borderwidth=0, highlightthickness=1, highlightbackground=LINE,
                highlightcolor=ACCENT,
                undo=True, wrap="none", state="disabled", yscrollcommand=scrollbar.set,
            )
            self.buffer.pack(fill="both", expand=True)
            scrollbar.configure(command=self.buffer.yview)
            horizontal = ttk.Scrollbar(
                editor, orient="horizontal", command=self.buffer.xview,
            )
            horizontal.pack(fill="x")
            self.buffer.configure(xscrollcommand=horizontal.set)
            root = self.winfo_toplevel()
            for shortcut, action in (
                ("<Command-s>", self.save_sketch),
                ("<Command-equal>", lambda: self.zoom(1)),
                ("<Command-plus>", lambda: self.zoom(1)),
                ("<Command-minus>", lambda: self.zoom(-1)),
            ):
                self.shortcuts[shortcut] = root.bind(
                    shortcut, lambda _event, action=action: self.ide_shortcut(action), add="+"
                )
            for token, color in TOKEN_COLORS.items():
                self.buffer.tag_configure(token, foreground=color)
            self.buffer.tag_raise("sel")
            self.buffer.bind("<<Modified>>", self.buffer_changed)
        self.host.bind("<Map>", lambda _: self.after_idle(self.activate))
        self.host.bind("<Configure>", self.resize)
        self.poll_job = self.after(200, self.poll)
        self.bind("<Destroy>", self.destroyed)

    def zoom(self, delta):
        self.font_size = min(32, max(8, self.font_size + delta))
        self.buffer.configure(font=("Menlo", self.font_size))
        self.zoom_out.configure(state="disabled" if self.font_size == 8 else "normal")
        self.zoom_in.configure(state="disabled" if self.font_size == 32 else "normal")
        return "break"

    def destroyed(self, event):
        if event.widget is not self:
            return
        if self.poll_job:
            self.after_cancel(self.poll_job)
            self.poll_job = None
        root = self.winfo_toplevel()
        for shortcut, binding in self.shortcuts.items():
            root.unbind(shortcut, binding)

    def refresh(self):
        board = self.library.store.picks().get("board")
        if self.board != board:
            if self.buffer is not None and not self.save_sketch():
                return
            if self.buffer is not None:
                self.buffer.configure(state="normal")
                self.buffer.delete("1.0", "end")
                self.buffer.edit_reset()
                self.buffer.edit_modified(False)
                self.dirty = False
                self.open_file = None
                self.buffer.configure(state="disabled")
                self.save.configure(state="disabled")
            self.close()
            self.attempted = False
            self.board = board
            self.sketch = None
            self.note.set("Open the editor and save your sketch before testing." if board else "")
        self.target.configure(text=CATALOG[board]["name"] if board else "No microcontroller selected")
        self.details.configure(text=CATALOG[board]["specs"]["Processor"] if board else
                               "Choose a board in the library and add it to your assembly.")
        if self.buffer is not None or not board:
            self.open.pack_forget()
        else:
            self.open.configure(text="Return to sketch" if self.process else "Open VS Code")
            self.open.pack(side="left", before=self.run, padx=(0, 8))
        if self.buffer is not None:
            self.refresh_files()
        if board and self.winfo_ismapped() and not self.attempted:
            self.after_idle(self.activate)
        self.run.configure(text="Building…" if self.busy and self.library.project else "Run in Simulation",
                           state="normal" if board and not self.busy else "disabled")

    def activate(self):
        if not self.winfo_ismapped():
            return
        if self.board and not self.attempted:
            self.launch()
        elif self.hwnd:
            focus_code(self.hwnd, self.host)
        elif self.buffer is not None:
            self.refresh_files()

    def close(self):
        if self.hwnd and is_docked(self.hwnd, self.host):
            ctypes.windll.user32.PostMessageW(self.hwnd, 0x0010, 0, 0)
        elif self.process and self.process.poll() is None:
            self.process.terminate()
        self.process = self.hwnd = None

    def open_sketch(self):
        if not self.process:
            self.launch()
            return
        # Trust management is a separate VS Code tab. Select the existing
        # document through Code so dirty text and the undo stack survive.
        try:
            start_code(self.process.args[0], self.code_profile, "--reuse-window", str(self.sketch))
        except OSError as err:
            self.note.set(f"Couldn't reopen the sketch: {err}")
            return
        if self.hwnd:
            focus_code(self.hwnd, self.host)

    def sketches_root(self):
        project = getattr(self.library, "project", None)
        if project:
            return project.sketch_folder("").resolve()
        return (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PID Payloads" / "sketches").resolve()

    def prepare_sketch(self):
        """The active board's working sketch."""
        folder = self.sketches_root() / self.board
        folder.mkdir(parents=True, exist_ok=True)
        self.sketch = folder / "Robot.ino"
        if not self.sketch.exists():
            asset = self.library.store.asset(self.board, "source")
            self.sketch.write_bytes(asset[1] if asset else
                                    (ROOT / "examples/RangeControl/RangeControl.ino").read_bytes())
        return self.sketch

    def refresh_files(self):
        root = self.sketches_root()
        folders = {
            path.name: path for path in root.iterdir()
            if path.is_dir() and not path.is_symlink() and not path.name.startswith(".")
        } if root.is_dir() else {}
        if self.board:
            folders.setdefault(self.board, root / self.board)
        self.files.delete(*self.files.get_children())
        self.file_paths.clear()
        for board, folder in sorted(folders.items()):
            title = CATALOG.get(board, {}).get("name", board)
            if board == self.board:
                title += " (active)"
            node = self.files.insert("", "end", text=title, open=True)
            parents = {folder: node}
            for path in sorted(folder.rglob("*")):
                if path.is_symlink() or path.parent not in parents or path.name.startswith("."):
                    continue
                parent = parents[path.parent]
                if path.is_dir():
                    parents[path] = self.files.insert(parent, "end", text=path.name)
                elif path.is_file() and path.suffix.lower() in SOURCE_SUFFIXES:
                    item = self.files.insert(parent, "end", text=path.name)
                    self.file_paths[item] = path
                    if path == self.open_file:
                        self.files.selection_set(item)
                        self.files.see(item)

    def select_file(self, _event):
        path = next((self.file_paths.get(item) for item in self.files.selection()), None)
        if path is None or path == self.open_file or not self.save_sketch():
            return
        try:
            self.load_sketch(path)
        except (OSError, UnicodeError) as err:
            self.note.set(f"Couldn't open {path.name}: {err}")

    def highlight(self):
        text = self.buffer.get("1.0", "end-1c")
        for token in TOKEN_COLORS:
            self.buffer.tag_remove(token, "1.0", "end")
        spans = {token: [] for token in TOKEN_COLORS}
        for match in ARDUINO_TOKENS.finditer(text):
            spans[match.lastgroup].extend(
                (f"1.0+{match.start()}c", f"1.0+{match.end()}c")
            )
        for token, indices in spans.items():
            if indices:
                self.buffer.tag_add(token, *indices)

    def buffer_changed(self, _event):
        if self.buffer.edit_modified():
            self.dirty = True
            self.buffer.edit_modified(False)
            self.highlight()

    def load_sketch(self, path):
        text = path.read_text(encoding="utf-8")
        self.buffer.configure(state="normal")
        self.buffer.delete("1.0", "end")
        self.buffer.insert("1.0", text)
        self.buffer.edit_reset()
        self.buffer.edit_modified(False)
        self.open_file = path
        self.dirty = False
        self.highlight()
        self.save.configure(state="normal")
        self.note.set(f"Editing {path.name}  ·  ⌘S to save")
        self.buffer.focus_set()

    def save_sketch(self):
        if self.buffer is None or not (self.dirty or self.buffer.edit_modified()):
            return True
        try:
            with tempfile.TemporaryDirectory(dir=self.open_file.parent, prefix=".pid-save-") as folder:
                path = Path(folder) / self.open_file.name
                path.write_text(self.buffer.get("1.0", "end-1c"), encoding="utf-8")
                path.replace(self.open_file)
        except OSError as err:
            self.note.set(f"Couldn't save sketch: {err}")
            return False
        self.buffer.edit_modified(False)
        self.dirty = False
        self.note.set(f"Saved {self.open_file.name}")
        return True

    def ide_shortcut(self, action):
        if self.master.select() == str(self):
            action()
            return "break"
        return None

    def open_external(self):
        """Open the sketch in a separate VS Code window on Linux."""
        code = shutil.which("code")
        if not code:
            self.note.set(f"Install VS Code (with its 'code' command) to edit the sketch, or edit {self.sketch} in any editor.")
            self.refresh()
            return
        try:
            subprocess.Popen([code, "--new-window", str(self.sketch)])
        except OSError as err:
            self.note.set(str(err))
        else:
            self.note.set(f"VS Code opened in its own window. Save, then Run in Simulation.  ·  {self.sketch}")
        self.refresh()

    def launch(self):
        if self.process or not self.board:
            return
        self.attempted = True
        try:
            if self.buffer is not None:
                path = self.prepare_sketch()
                if self.open_file is None:
                    self.load_sketch(path)
                self.refresh_files()
                return
            if os.name != "nt":
                self.prepare_sketch()
                self.open_external()
                return
            exe = code_executable()
            self.prepare_sketch()
            profile, lease = reserve_code_profile(self.sketch)
            user = profile / "User"
            settings = {
                "workbench.startupEditor": "none",
                "window.restoreWindows": "none",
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
            try:
                user.mkdir(parents=True, exist_ok=True)
                settings_path = user / "settings.json"
                if not settings_path.exists():
                    settings_path.write_text(json.dumps(settings), encoding="utf-8")
                self.process = start_code(
                    exe, profile, "--new-window", "--skip-welcome", "--skip-release-notes",
                    "--disable-gpu", str(self.sketch.parent), "--goto", f"{self.sketch}:1:1",
                )
            except OSError:
                lease.close()
                raise
            self.code_profile = profile
            self.deadline = time.monotonic() + 45
            process = self.process
            def cleanup():
                with lease:
                    process.wait()
            threading.Thread(target=cleanup, daemon=True).start()
            self.note.set("Starting VS Code…")
        except (OSError, ValueError) as err:
            self.note.set(str(err))
        self.refresh()

    def resize(self, event):
        if self.hwnd and is_docked(self.hwnd, self.host):
            fit_window(self.hwnd, self.host)

    def poll(self):
        if not self.winfo_exists():  # the project was closed
            return
        if self.process and self.process.poll() is not None:
            self.note.set("VS Code closed. Choose Open VS Code to reopen your sketch.")
            self.process = self.hwnd = None
            self.refresh()
        if self.hwnd and not is_docked(self.hwnd, self.host):
            self.hwnd = None
            self.note.set("Reconnecting to the VS Code window…")
        if self.process and not self.hwnd and os.name == "nt":
            try:
                self.hwnd = embed_window(self.process.pid, self.host)
                if not self.hwnd and self.deadline is not None and time.monotonic() >= self.deadline:
                    self.deadline = None
                    self.note.set("Waiting for VS Code. Finish any open dialog, then choose Return to sketch.")
                if self.hwnd:
                    self.deadline = None
                    focus_code(self.hwnd, self.host)
                    self.note.set("Ctrl+S saves Robot.ino. After managing Workspace Trust, choose Return to sketch.")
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

    def build_assembly(self):
        library = self.library
        simulation = library.simulation
        store = library.store
        picks = store.picks()
        board = picks.get("board")
        sensor = picks.get("sensor")
        return (
            simulation.doc,
            simulation.doc.path.read_bytes() if simulation.doc else None,
            picks,
            store.scene_target(),
            store.bindings(),
            {key: value.get().strip() for key, value in library.binding_fields.items()},
            tuple(store.asset(board, role) for role in ("model", "source", "firmware")) if board else None,
            store.asset(sensor, "model") if sensor else None,
        )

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
        if not self.save_sketch():
            return
        try:
            path = self.sketch or self.prepare_sketch()
            sketch = path.read_bytes()
            companions = {
                source.relative_to(path.parent): source.read_bytes()
                for source in path.parent.rglob("*")
                if source != path and not source.is_symlink() and source.is_file()
                and source.suffix.lower() in SOURCE_SUFFIXES
            }
            fqbn = json.loads(store.asset(self.board, "model")[1])["fqbn"]
        except (ValueError, OSError, KeyError, TypeError) as err:
            self.note.set(str(err))
            return
        simulation = self.library.simulation
        if not self.library.save_bindings() or not simulation.prepare_robot(select_tab=False):
            self.note.set(simulation.info.get())
            return
        if self.library.project:
            try:
                assembly = self.build_assembly()
            except (OSError, sqlite3.Error) as err:
                self.note.set(f"Couldn't read the build's assembly: {err}")
                return
            worker, args = compile_sketch, (sketch, fqbn, cli, self.events, companions, assembly)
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
            worker, args = simulate, (temp, robot, sketch, self.board, fqbn, cli, self.events, companions)
        self.busy = True
        self.refresh()
        self.note.set("Compiling saved sketch for " + fqbn)
        threading.Thread(target=worker, daemon=True, args=args).start()

    def run_compiled(self, sketch, firmware, assembly):
        """Attach and run only when the project still matches the captured assembly."""
        store = self.library.store
        try:
            if self.build_assembly() != assembly:
                self.note.set("Robot, wiring, or attached firmware changed during the build. Run again.")
                self.refresh()
                return
            with tempfile.TemporaryDirectory(prefix="pid-build-") as temp:
                source, hexfile = Path(temp) / "Robot.ino", Path(temp) / "Robot.ino.hex"
                source.write_bytes(sketch)
                hexfile.write_bytes(firmware)
                store.attach_build(self.board, source, hexfile)
        except (ValueError, OSError, sqlite3.Error) as err:
            self.note.set(f"Built, but couldn't attach the firmware: {err}")
            self.refresh()
            return
        self.note.set("Firmware built and attached. Running in the Simulation tab.")
        self.refresh()
        sim = self.library.simulation
        self.library.tabs.select(sim)
        sim.run_on_robot()
