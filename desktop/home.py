"""Home screen: pick a project to work on, KiCad style (recent projects, new, open, examples)."""

import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import projects
from theme import ACCENT, BG, FIELD, LINE, MUTED, PANEL, TEXT, button, frame, label

EXAMPLES = [
    ("SO-101 firmware demo", "so101", "Robot arm with an HC-SR04 and Arduino firmware, ready to run."),
    ("Sensor bench demo", "bench", "A linear probe driven by the example firmware."),
    ("Clean TurtleBot3", "turtlebot", "The stock TurtleBot3 Burger with no hardware attached."),
]


def logo(parent, bg):
    mark = tk.Canvas(parent, width=32, height=32, bg=bg, highlightthickness=0)
    for offset in [0, 8, 16]:
        mark.create_polygon(1 + offset, 24, 8 + offset, 8, 14 + offset, 8, 7 + offset, 24, fill=ACCENT, outline="")
    return mark


def when(iso: str) -> str:
    try:
        moment = datetime.fromisoformat(iso).astimezone()
    except (TypeError, ValueError):
        return ""
    return moment.strftime("%d %b %Y, %H:%M")


class NewProjectDialog(tk.Toplevel):
    """Name + location for a new project. `result` is the created Project, or None."""

    def __init__(self, master, title="New project", name=""):
        super().__init__(master, bg=BG, padx=22, pady=18)
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.result = None
        self.name = tk.StringVar(value=name)
        self.where = tk.StringVar(value=str(projects.default_folder()))
        label(self, title, 16, bold=True).pack(anchor="w")
        label(self, "Project name", 10, MUTED).pack(anchor="w", pady=(14, 3))
        entry = ttk.Entry(self, textvariable=self.name, width=46)
        entry.pack(fill="x")
        label(self, "Create it in", 10, MUTED).pack(anchor="w", pady=(12, 3))
        row = frame(self, BG)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.where, width=36).pack(side="left", fill="x", expand=True)
        button(row, "Choose…", self.choose).pack(side="left", padx=(8, 0))
        self.preview = label(self, "", 9, MUTED)
        self.preview.pack(anchor="w", pady=(8, 0))
        actions = frame(self, BG)
        actions.pack(fill="x", pady=(16, 0))
        button(actions, "Create project", self.create, True).pack(side="right")
        button(actions, "Cancel", self.destroy).pack(side="right", padx=(0, 8))
        for var in (self.name, self.where):
            var.trace_add("write", lambda *_: self.update_preview())
        self.update_preview()
        self.bind("<Return>", lambda _e: self.create())
        self.bind("<Escape>", lambda _e: self.destroy())
        entry.focus_set()
        entry.select_range(0, "end")

    def update_preview(self):
        name = self.name.get().strip() or "…"
        self.preview.configure(text=f"Folder: {Path(self.where.get()) / name}")

    def choose(self):
        folder = filedialog.askdirectory(parent=self, initialdir=self.where.get(), mustexist=False)
        if folder:
            self.where.set(folder)

    def create(self):
        try:
            self.result = projects.create_project(Path(self.where.get()).expanduser(), self.name.get())
        except (ValueError, OSError) as err:
            messagebox.showerror("Couldn't create the project", str(err), parent=self)
            return
        self.destroy()


class HomeScreen(tk.Frame):
    """`open_project(project, example=None)` opens a project; example is "so101", "bench" or "turtlebot"."""

    def __init__(self, master, open_project, open_catalogue=None):
        super().__init__(master, bg=BG)
        self.open_project = open_project

        side = frame(self, PANEL, width=300, padx=22, pady=22)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = frame(side, PANEL)
        brand.pack(anchor="w")
        logo(brand, PANEL).pack(side="left", padx=(0, 10))
        label(brand, "PID Payloads", 17, bold=True).pack(side="left")
        label(side, "Robotics workspace", 10, MUTED).pack(anchor="w", pady=(4, 22))
        button(side, "New project…", self.new_project, True).pack(fill="x")
        button(side, "Open project…", self.open_existing).pack(fill="x", pady=(8, 0))
        label(side, "Start from an example", 10, MUTED).pack(anchor="w", pady=(26, 6))
        for title, key, text in EXAMPLES:
            self.link(side, title, text, lambda key=key, title=title: self.from_example(key, title))
        if open_catalogue:
            frame(side, LINE, height=1).pack(fill="x", pady=18)
            button(side, "Browse shared catalogue…", open_catalogue).pack(fill="x")

        main = frame(self, BG, padx=34, pady=26)
        main.pack(side="left", fill="both", expand=True)
        label(main, "Projects", 24, bold=True).pack(anchor="w")
        label(main, "Each project keeps its own robot, parts, wiring and firmware in one folder.", 10, MUTED).pack(anchor="w", pady=(4, 18))
        self.list = frame(main, BG)
        self.list.pack(fill="both", expand=True)
        self.render()

    def link(self, parent, title, text, command):
        """A clickable row (labels, so macOS keeps the theme colours)."""
        row = tk.Frame(parent, bg=PANEL, padx=10, pady=8, cursor="hand2")
        row.pack(fill="x", pady=2)
        title_label = tk.Label(row, text=title, bg=PANEL, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w", justify="left")
        title_label.pack(anchor="w")
        text_label = tk.Label(row, text=text, bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=230)
        text_label.pack(anchor="w")
        for widget in (row, title_label, text_label):
            widget.bind("<Button-1>", lambda _e: command())
            widget.bind("<Enter>", lambda _e: [w.configure(bg=FIELD) for w in (row, title_label, text_label)])
            widget.bind("<Leave>", lambda _e: [w.configure(bg=PANEL) for w in (row, title_label, text_label)])

    def render(self):
        for child in self.list.winfo_children():
            child.destroy()
        recent = projects.recent_projects()
        legacy = projects.LEGACY_WORKSPACE.is_file()
        if not recent:
            empty = frame(self.list, PANEL, padx=22, pady=22)
            empty.pack(fill="x")
            label(empty, "No projects yet", 14, bold=True).pack(anchor="w")
            label(empty, "Create a new project, or start from an example on the left.", 10, MUTED).pack(anchor="w", pady=(4, 0))
            if legacy:
                label(empty, "You have a workspace from before projects existed.", 10, TEXT).pack(anchor="w", pady=(14, 6))
                button(empty, "Turn it into a project", self.import_legacy).pack(anchor="w")
            return
        for entry in recent:
            self.project_row(entry)
        if legacy and not any("previous workspace" in e["name"].lower() for e in recent):
            label(self.list, "").pack()
            button(self.list, "Import my workspace from before projects", self.import_legacy).pack(anchor="w")

    def project_row(self, entry):
        row = tk.Frame(self.list, bg=PANEL, padx=16, pady=12, cursor="hand2", highlightthickness=1, highlightbackground=LINE)
        row.pack(fill="x", pady=4)
        info = tk.Frame(row, bg=PANEL)
        info.pack(side="left", fill="x", expand=True)
        name = tk.Label(info, text=entry["name"], bg=PANEL, fg=TEXT, font=("Segoe UI", 13, "bold"), anchor="w")
        name.pack(anchor="w")
        where = tk.Label(info, text=f"{Path(entry['file']).parent}   ·   opened {when(entry.get('opened', ''))}",
                         bg=PANEL, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        where.pack(anchor="w")
        remove = tk.Label(row, text="Remove from list", bg=PANEL, fg=MUTED, font=("Segoe UI", 9), cursor="hand2")
        remove.pack(side="right")
        remove.bind("<Button-1>", lambda _e: (projects.forget(entry["file"]), self.render()))
        for widget in (row, info, name, where):
            widget.bind("<Button-1>", lambda _e: self.open_path(entry["file"]))
            widget.bind("<Enter>", lambda _e: [w.configure(bg=FIELD) for w in (row, info, name, where, remove)])
            widget.bind("<Leave>", lambda _e: [w.configure(bg=PANEL) for w in (row, info, name, where, remove)])

    # ---------- actions ----------

    def open_path(self, path, example=None):
        try:
            project = projects.open_project(Path(path))
        except (OSError, ValueError) as err:
            messagebox.showerror("Couldn't open the project", str(err), parent=self)
            return
        self.open_project(project, example)

    def new_project(self, name="", example=None, title="New project"):
        dialog = NewProjectDialog(self.winfo_toplevel(), title, name)
        self.wait_window(dialog)
        if dialog.result:
            self.open_project(dialog.result, example)

    def open_existing(self):
        path = filedialog.askopenfilename(
            parent=self, title="Open project", initialdir=projects.default_folder(),
            filetypes=[("PID Payloads project", f"*{projects.SUFFIX}"), ("All files", "*")])
        if path:
            self.open_path(path)

    def from_example(self, key, title):
        parent = projects.default_folder()
        self.new_project(projects.unique_name(parent, title), example=key, title=f"New project from “{title}”")

    def import_legacy(self):
        try:
            project = projects.import_legacy_workspace(projects.default_folder())
        except (OSError, ValueError) as err:
            messagebox.showerror("Couldn't import the workspace", str(err), parent=self)
            return
        if project:
            self.open_project(project)
