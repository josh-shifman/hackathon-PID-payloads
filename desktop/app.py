"""Native desktop component library. Run with Python 3.10+ and Tk."""

import os
import sqlite3
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from xml.etree.ElementTree import ParseError

from core import CATALOG, ROOT, Workspace
from editor_pane import EditorPane, configure_display
from illustration import draw

PAPER, INK, MUTED, GREEN = "#f4f5ee", "#132d2a", "#4d655c", "#166149"
RAIL, RAIL_TEXT = "#142e2b", "#e3f1e7"
KINDS = {"board": "Microcontroller", "sensor": "Sensor"}
ROLES = {
    "model": "Simulation model",
    "source": "Arduino sketch",
    "firmware": "Compiled firmware",
}
TYPES = {"source": "*.ino", "firmware": "*.hex", "board": "*.json", "sensor": "*.xml"}


def label(parent, text, size=11, color=INK, bold=False, **kwargs):
    return tk.Label(
        parent,
        text=text,
        fg=color,
        bg=parent["bg"],
        anchor="w",
        font=("Segoe UI", size, "bold" if bold else "normal"),
        **kwargs,
    )


class Library:
    def __init__(self, root, workspace):
        self.root, self.store = root, workspace
        self.part_id = next(iter(CATALOG))
        self.query = tk.StringVar()
        self.status = tk.StringVar(value="Local workspace")
        root.title("PID Payloads  /  Component library")
        scale = root.winfo_fpixels("1i") / 96
        width = min(round(1030 * scale), root.winfo_screenwidth())
        height = min(round(735 * scale), root.winfo_screenheight() - round(65 * scale))
        root.geometry(f"{width}x{height}")
        root.minsize(min(width, round(780 * scale)), min(height, round(600 * scale)))
        root.configure(bg=PAPER)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TButton", font=("Segoe UI", 10), padding=(10, 6))
        style.configure(
            "Primary.TButton", background=GREEN, foreground="white", borderwidth=0
        )
        style.map("Primary.TButton", background=[("active", "#0c4939")])
        style.configure("TNotebook", background=PAPER, borderwidth=0)
        style.configure("TNotebook.Tab", font=("Segoe UI", 10), padding=(12, 6))
        style.map("TNotebook.Tab", background=[("selected", "#d6e9d9")])
        self.rail = tk.Frame(root, bg=RAIL, width=round(245 * scale), padx=round(16 * scale), pady=round(18 * scale))
        self.rail.pack(side="left", fill="y")
        self.rail.pack_propagate(False)
        label(self.rail, "PID Payloads", 22, RAIL_TEXT, True).pack(anchor="w")
        label(self.rail, "Component library", 12, "#a0c0b0").pack(
            anchor="w", pady=(0, 24)
        )
        label(self.rail, "Find a component", 10, RAIL_TEXT).pack(anchor="w")
        search = ttk.Entry(self.rail, textvariable=self.query)
        search.pack(fill="x", pady=(5, 8))
        ttk.Button(
            self.rail, text="Browse online catalogue…", command=self.open_catalogue
        ).pack(fill="x", pady=(0, 8))
        self.items = tk.Frame(self.rail, bg=RAIL)
        self.items.pack(fill="x")
        self.query.trace_add("write", lambda *_: self.catalog())
        self.assembly = tk.Frame(self.rail, bg=RAIL)
        self.assembly.pack(side="bottom", fill="x")
        main = tk.Frame(root, bg=PAPER, padx=22, pady=15)
        main.pack(fill="both", expand=True)
        footer = tk.Frame(main, bg=PAPER)
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(
            footer,
            text="Export MuJoCo project…",
            style="Primary.TButton",
            command=self.export,
        ).pack(side="right")
        label(footer, "", 9, MUTED, textvariable=self.status, wraplength=310).pack(
            side="left"
        )
        self.heading = tk.Frame(main, bg=PAPER)
        self.heading.pack(fill="x", pady=(0, 10))
        self.tabs = ttk.Notebook(main)
        self.tabs.pack(fill="both", expand=True)
        self.pages = {}
        for title in ("Overview", "Models & firmware", "Robot bindings"):
            wrapper = tk.Frame(self.tabs, bg=PAPER)
            self.tabs.add(wrapper, text=title)
            view = tk.Canvas(wrapper, bg=PAPER, highlightthickness=0)
            bar = ttk.Scrollbar(wrapper, command=view.yview)
            bar.pack(side="right", fill="y")
            view.configure(yscrollcommand=bar.set)
            view.pack(fill="both", expand=True)
            page = tk.Frame(view, bg=PAPER, padx=10, pady=12)
            item = view.create_window((0, 0), window=page, anchor="nw")
            page.bind(
                "<Configure>", lambda e, v=view: v.configure(scrollregion=v.bbox("all"))
            )
            view.bind(
                "<Configure>",
                lambda e, v=view, i=item: v.itemconfigure(i, width=e.width),
            )
            self.pages[title] = page
        self.editor = EditorPane(self.tabs, self)
        self.tabs.add(self.editor, text="VS Code")
        self.tabs.bind("<<NotebookTabChanged>>", self.tab_changed)
        self.binding_fields = {}
        self.build_bindings()
        self.refresh()

    def tab_changed(self, event):
        if self.tabs.select() == str(self.editor):
            self.heading.pack_forget()
            self.editor.after_idle(self.editor.activate)
        elif not self.heading.winfo_manager():
            self.heading.pack(before=self.tabs, fill="x", pady=(0, 10))

    @property
    def part(self):
        return CATALOG[self.part_id]

    @staticmethod
    def clear(frame):
        for child in frame.winfo_children():
            child.destroy()

    def catalog(self):
        self.clear(self.items)
        count = 0
        for key, c in CATALOG.items():
            if (
                self.query.get().casefold()
                not in (
                    c["name"] + " " + c["subtitle"] + " " + KINDS[c["kind"]]
                ).casefold()
            ):
                continue
            count += 1
            active = self.part_id == key
            tk.Button(
                self.items,
                text=c["name"] + "\n" + KINDS[c["kind"]],
                justify="left",
                anchor="w",
                padx=12,
                pady=8,
                relief="flat",
                cursor="hand2",
                font=("Segoe UI", 11),
                bg="#30564b" if active else RAIL,
                fg=RAIL_TEXT,
                activebackground="#355c50",
                activeforeground="white",
                command=lambda k=key: self.inspect(k),
            ).pack(fill="x", pady=2)
        if not count:
            label(self.items, "No matching components", 10, RAIL_TEXT).pack(anchor="w")

    def load_example(self, target="bench"):
        title = "SO-101 arm" if target == "so101" else "Sensor bench"
        if not messagebox.askyesno(
            "Load " + title,
            f"Load the {title} with the Uno, HC-SR04 and example firmware? This replaces the current assembly, its bindings and any customised files for these two parts.",
            parent=self.root,
        ):
            return
        try:
            self.store.load_example(target)
        except (OSError, ValueError, sqlite3.Error) as err:
            messagebox.showerror("Could not load example", str(err), parent=self.root)
            return
        for key, value in self.store.bindings().items():
            self.binding_fields[key].set(value)
        self.scene.set(title)
        self.inspect("uno-r3")
        self.tabs.select(2)
        self.status.set(title + " ready to export")

    def inspect(self, key):
        if self.tabs.select() == str(self.editor):
            self.tabs.select(0)
        self.part_id = key
        self.refresh()

    def open_catalogue(self):
        """The shared parts catalogue (same data as the website)."""
        from catalogue_window import CatalogueWindow

        def show_in_library(key):
            self.inspect(key)
            self.root.lift()

        CatalogueWindow(self.root, local_ids=CATALOG, open_local=show_in_library)

    def refresh(self):
        self.editor.refresh()
        self.catalog()
        self.clear(self.heading)
        self.clear(self.assembly)
        c = self.part
        picks = self.store.picks()
        label(self.assembly, "Your assembly", 12, RAIL_TEXT, True).pack(
            anchor="w", pady=5
        )
        for kind, title in KINDS.items():
            name = (
                CATALOG[picks[kind]]["name"]
                if kind in picks
                else "Choose " + title.lower()
            )
            label(self.assembly, name, 10, "#bed5c5").pack(anchor="w")
        ttk.Button(
            self.assembly,
            text="Load SO-101 example…",
            command=lambda: self.load_example("so101"),
        ).pack(anchor="w", pady=(10, 0))
        ttk.Button(
            self.assembly, text="Load bench example…", command=self.load_example
        ).pack(anchor="w", pady=(10, 0))
        label(
            self.heading, f"{KINDS[c['kind']]}   /   Profile v{c['version']}", 10, MUTED
        ).pack(anchor="w")
        action = ttk.Button(
            self.heading,
            text="Remove from assembly"
            if picks.get(c["kind"]) == c["id"]
            else "Add to assembly",
            command=self.toggle_selection,
            style="Primary.TButton",
        )
        action.pack(side="right", pady=6)
        label(self.heading, c["name"], 23, INK, True).pack(anchor="w")
        overview = self.pages["Overview"]
        self.clear(overview)
        draw(overview, c["kind"])
        label(overview, c["subtitle"], 15, INK, True).pack(anchor="w")
        label(
            overview, c["description"], 10, MUTED, wraplength=485, justify="left"
        ).pack(anchor="w", pady=(3, 10))
        table = tk.Frame(overview, bg=PAPER)
        table.pack(fill="x")
        for row, (name, value) in enumerate(c["specs"].items()):
            label(table, name, 10, MUTED).grid(
                row=row, column=0, sticky="w", padx=(0, 18)
            )
            label(table, value, 10).grid(row=row, column=1, sticky="w")
        label(overview, c["provenance"], 9, MUTED, wraplength=480, justify="left").pack(
            anchor="w", pady=8
        )
        ttk.Button(
            overview,
            text=c["reference"] + " ↗",
            command=lambda: webbrowser.open(c["source"]),
        ).pack(anchor="w")
        self.files()

    def toggle_selection(self):
        if self.store.picks().get(self.part["kind"]) == self.part_id:
            self.store.remove(self.part["kind"])
            self.status.set(self.part["name"] + " removed")
        else:
            self.store.select(self.part_id)
            self.status.set(self.part["name"] + " added")
        self.refresh()

    def files(self):
        frame = self.pages["Models & firmware"]
        self.clear(frame)
        roles = (
            ["model"]
            if self.part["kind"] == "sensor"
            else ["model", "source", "firmware"]
        )
        hints = {
            "model": "A compatible model is included. Import a replacement to customise this profile.",
            "source": "Optional .ino source. Changing the sketch clears its previous compiled image.",
            "firmware": "In Arduino IDE select Arduino Uno, then Sketch → Export Compiled Binary. Choose the .hex without bootloader.",
        }
        for role in roles:
            label(frame, ROLES[role], 14, INK, True).pack(anchor="w")
            label(frame, hints[role], 10, MUTED, wraplength=470, justify="left").pack(
                anchor="w", pady=3
            )
            asset = self.store.asset(self.part_id, role)
            label(frame, asset[0] if asset else "No file attached", 10, GREEN).pack(
                anchor="w"
            )
            ttk.Button(
                frame,
                text={
                    "model": "Import model…",
                    "source": "Attach sketch…",
                    "firmware": "Attach compiled .hex…",
                }[role],
                command=lambda r=role: self.attach(r),
            ).pack(anchor="w", pady=(3, 12))
        if self.part["kind"] == "board":
            ttk.Button(
                frame,
                text="Open example sketch folder",
                command=lambda: os.startfile(ROOT / "examples" / "RangeControl"),
            ).pack(anchor="w")

    def attach(self, role):
        pattern = TYPES[self.part["kind"] if role == "model" else role]
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose " + ROLES[role].lower(),
            filetypes=[(ROLES[role], pattern)],
        )
        if not path:
            return
        try:
            self.store.attach(self.part_id, role, Path(path))
        except (OSError, ValueError, ParseError, sqlite3.Error) as err:
            messagebox.showerror("Could not attach file", str(err), parent=self.root)
            return
        self.status.set("Saved " + Path(path).name)
        self.files()

    def build_bindings(self):
        frame = self.pages["Robot bindings"]
        label(frame, "Robot connection", 16, INK, True).pack(anchor="w")
        label(
            frame,
            "Enter the names from your robot’s MJCF and the pins used in your sketch. The exported bundle carries these settings to the simulation runner.",
            10,
            MUTED,
            wraplength=470,
            justify="left",
        ).pack(anchor="w", pady=(4, 12))
        label(frame, "Export scene", 10).pack(anchor="w")
        self.scene = tk.StringVar(
            value="SO-101 arm"
            if self.store.scene_target() == "so101"
            else "Sensor bench"
        )
        scenes = ttk.Combobox(
            frame,
            textvariable=self.scene,
            state="readonly",
            values=("Sensor bench", "SO-101 arm"),
        )
        scenes.pack(anchor="w", pady=(2, 6))

        def change_scene(event):
            self.binding_fields["actuator"].set(
                "gripper" if self.scene.get() == "SO-101 arm" else "probe_target"
            )

        scenes.bind("<<ComboboxSelected>>", change_scene)
        values = self.store.bindings()
        for key, title in (
            ("site", "Sensor mount site"),
            ("actuator", "Controlled actuator"),
            ("trigger_pin", "TRIG · Arduino digital pin"),
            ("echo_pin", "ECHO · Arduino digital pin"),
            ("pwm_pin", "Command · Arduino PWM pin"),
        ):
            label(frame, title, 10).pack(anchor="w")
            field = tk.StringVar(value=values[key])
            self.binding_fields[key] = field
            ttk.Entry(frame, textvariable=field, width=35).pack(anchor="w", pady=(2, 6))
        ttk.Button(frame, text="Save bindings", command=self.save_bindings).pack(
            anchor="w", pady=7
        )

    def save_bindings(self):
        try:
            self.store.save_bindings(
                {k: v.get().strip() for k, v in self.binding_fields.items()},
                "so101" if self.scene.get() == "SO-101 arm" else "bench",
            )
        except (ValueError, sqlite3.Error) as err:
            messagebox.showerror("Check robot bindings", str(err), parent=self.root)
            return False
        self.status.set("Robot bindings saved")
        return True

    def export(self):
        picks = self.store.picks()
        for kind, title in KINDS.items():
            if kind not in picks:
                self.inspect(next(k for k, c in CATALOG.items() if c["kind"] == kind))
                self.tabs.select(0)
                self.status.set("Add a " + title.lower() + " to your assembly.")
                return
        if not self.store.asset(picks["board"], "firmware"):
            self.inspect(picks["board"])
            self.tabs.select(1)
            self.status.set("Attach the compiled .hex before export.")
            return
        if not self.save_bindings():
            self.tabs.select(2)
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".zip",
            initialfile=(
                "SO-101" if self.scene.get() == "SO-101 arm" else "Sensor bench"
            )
            + " MuJoCo.zip",
            filetypes=[("Simulation bundle", "*.zip")],
        )
        if filename:
            try:
                self.store.export(
                    Path(filename),
                    "so101" if self.scene.get() == "SO-101 arm" else "bench",
                )
            except (OSError, ValueError, sqlite3.Error, ParseError) as err:
                messagebox.showerror("Export failed", str(err), parent=self.root)
                return
            self.status.set("Extract the ZIP and open Run simulation.cmd")


def main():
    configure_display()
    root = tk.Tk()
    directory = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PID Payloads"
    workspace = Workspace(directory / "library.sqlite3")
    try:
        library = Library(root, workspace)
        root.protocol("WM_DELETE_WINDOW", lambda: (library.editor.close(), root.destroy()))
        root.mainloop()
    finally:
        workspace.db.close()


if __name__ == "__main__":
    main()
