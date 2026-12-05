"""Project landing page and robot file drop target."""

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from simulation import ROBOT_FILE_TYPES, ask_robot_file
from theme import ACCENT, BG, LINE, MUTED, PANEL, button, frame, label


class WorkflowPanel(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG, padx=28, pady=20)
        self.app = app
        self.feedback = tk.StringVar(master=self)
        label(self, "Workflow", 26, bold=True).pack(anchor="w", pady=(0, 16))

        body = frame(self, BG)
        body.pack(fill="x")
        guide = frame(body, BG)
        guide.pack(side="left", fill="both", expand=True, padx=(0, 26))
        style = ttk.Style(self)
        style.configure("Workflow.TButton", foreground=ACCENT, background=BG, anchor="w")
        style.map("Workflow.TButton", foreground=[("active", ACCENT)])
        for title, detail, action in (
            ("1. Import robot CAD", "Choose a robot model or mesh.", self.browse),
            ("2. Choose components", "Add the parts your robot needs to the shopping cart.", app.show_library),
            (
                "3. Place components and assign pins",
                "Add cart items to Simulation, mount them, and set controller pins.",
                self.show_simulation,
            ),
            (
                "4. Write the firmware",
                "Open the IDE tab to edit your sketch.",
                lambda: app.tabs.select(app.editor),
            ),
            ("5. Simulation", "Run the model and test your firmware.", self.show_simulation),
        ):
            row = frame(guide, BG)
            row.pack(fill="x", pady=(0, 9))
            ttk.Button(row, text=title, command=action, style="Workflow.TButton").pack(fill="x")
            label(row, detail, color=MUTED, wraplength=400).pack(anchor="w", padx=10)

        drop = frame(
            body, PANEL, padx=22, pady=26, highlightthickness=1, highlightbackground=LINE
        )
        drop.pack(side="right", fill="both", expand=True)
        heading = label(drop, "Import robot CAD", 17, bold=True)
        heading.pack(anchor="w")
        hint = label(drop, "Choose an MJCF, URDF, STL or OBJ file.", color=MUTED)
        hint.pack(anchor="w", pady=(8, 4))
        formats = label(
            drop, "Keep any referenced meshes with the model.", color=MUTED, wraplength=290
        )
        formats.pack(anchor="w")
        browse = button(drop, "Browse files…", self.browse, primary=True)
        browse.pack(anchor="w", pady=(18, 0))
        label(drop, color=ACCENT, textvariable=self.feedback, wraplength=290).pack(
            anchor="w", pady=(10, 0)
        )

        if self.register_drop(drop, *drop.winfo_children()):
            hint.configure(text="Drop an MJCF, URDF, STL or OBJ file here.")

    def register_drop(self, *targets):
        try:
            from tkinterdnd2 import DND_FILES, TkinterDnD

            TkinterDnD.require(self.winfo_toplevel())
            for target in targets:
                target.drop_target_register(DND_FILES)
                target.dnd_bind("<<Drop>>", self.drop_file)
        except (ImportError, RuntimeError, tk.TclError):
            return False
        return True

    def show_simulation(self):
        self.app.tabs.select(self.app.simulation)

    def browse(self):
        name = ask_robot_file(self)
        if name:
            self.import_file(name)

    def drop_file(self, event):
        paths = self.tk.splitlist(event.data)
        if len(paths) != 1:
            self.feedback.set("Drop one robot model or mesh at a time.")
            return "refuse_drop"
        return "copy" if self.import_file(paths[0]) else "refuse_drop"

    def import_file(self, name):
        path = Path(name)
        if not path.is_file() or path.suffix.lower() not in ROBOT_FILE_TYPES:
            self.feedback.set("Choose an MJCF (.xml), URDF, STL or OBJ file.")
            return False
        simulation = self.app.simulation
        if not simulation.import_robot(path):
            self.feedback.set(simulation.info.get())
            return False
        self.feedback.set("")
        self.show_simulation()
        return True
