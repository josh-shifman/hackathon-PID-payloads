"""Native desktop for designing and testing hardware assemblies."""

import argparse
import os
from queue import Empty
import sqlite3
import tempfile
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import quote
from xml.etree.ElementTree import ParseError

from catalogue_window import CatalogueError
from core import CATALOG, ROOT, Workspace
from editor_pane import EditorPane, configure_display
from review_pane import RunReviewPane
from illustration import draw
from simulation import SimulationPanel
from theme import (
    ACCENT,
    BG,
    FIELD,
    LINE,
    MUTED,
    PANEL,
    TEXT,
    button,
    frame,
    label,
    scroll_panel,
    wrap_to_width,
    setup,
)

from workflow import WorkflowPanel

CAMERA = {
    "id": "inspection-camera",
    "name": "Inspection camera",
    "kind": "camera",
    "subtitle": "MuJoCo camera",
    "version": "1.0",
    "description": "Inspect the robot from a fixed viewpoint attached to a moving link.",
    "specs": {
        "Field of view": "55° vertical",
        "Orientation": "Body-local yaw and pitch",
        "Output": "MuJoCo camera view",
    },
    "provenance": "Scene camera. Use the camera control to look through its lens.",
}
PARTS = {**CATALOG, CAMERA["id"]: CAMERA}
KINDS = {
    "board": "Microcontroller",
    "sensor": "Distance sensor",
    "camera": "Scene camera",
}


class Library:
    def __init__(self, root, workspace, project=None, on_close=None):
        """`project` (projects.Project) is the open project, if any; `on_close` returns to
        the Home screen. Without them this is the single shared workspace, as before."""
        self.root, self.store = root, workspace
        self.project, self.on_close = project, on_close
        self.part_id = "uno-r3"
        self.inspected_actuator = None
        self.inspected_catalogue_part = None
        self.saved_parts = workspace.catalogue_parts() if project else {}
        self.status = tk.StringVar(value="Local workspace")
        self.search = tk.StringVar()
        self.binding_fields = {
            k: tk.StringVar(value=v) for k, v in workspace.bindings().items()
        }
        setup(root)
        root.title(f"Actuate  /  {project.name}" if project else "Actuate  /  Component library")
        root.geometry("1230x790")
        root.minsize(970, 660)
        top = frame(root, BG, padx=20, pady=11)
        top.pack(fill="x")
        mark = tk.Canvas(top, width=32, height=32, bg=BG, highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        for offset in [0, 8, 16]:
            mark.create_polygon(
                1 + offset,
                24,
                8 + offset,
                8,
                14 + offset,
                8,
                7 + offset,
                24,
                fill=ACCENT,
                outline="",
            )
        label(top, "Actuate", 17, bold=True).pack(side="left")
        if project:
            label(top, "/", 14, MUTED).pack(side="left", padx=(12, 0))
            label(top, project.name, 14, ACCENT, bold=True).pack(side="left", padx=(10, 0))
        else:
            label(top, "Robotics workspace", 10, MUTED).pack(side="left", padx=16)
        button(top, "Export project…", self.export, True).pack(side="right")
        if on_close:
            button(top, "← Projects", self.close_project).pack(side="right", padx=(0, 8))
        if project:
            button(top, "Back to Workflow", lambda: self.tabs.select(self.workflow)).pack(
                side="right", padx=(0, 8)
            )
        frame(root, LINE, height=1).pack(fill="x")
        main = frame(root, BG, padx=18, pady=8)
        main.pack(fill="both", expand=True)
        self.tabs = ttk.Notebook(main)
        self.tabs.pack(fill="both", expand=True)
        self.simulation = SimulationPanel(self.tabs, self)
        self.library = frame(self.tabs, BG)
        self.tabs.add(self.library, text="Component library")
        self.tabs.add(self.simulation, text="Simulation")
        self.rail = frame(self.library, PANEL, width=280, padx=16, pady=18)
        self.rail.pack(side="left", fill="y", padx=(0, 10))
        self.rail.pack_propagate(False)
        label(self.rail, "Components", 18, bold=True).pack(anchor="w")
        label(self.rail, "Search library", 10, MUTED).pack(anchor="w", pady=(16, 4))
        ttk.Entry(self.rail, textvariable=self.search).pack(fill="x")
        button(self.rail, "Add from shared catalogue…", self.open_catalogue, True).pack(
            fill="x", pady=(8, 0)
        )
        list_shell, self.items = scroll_panel(self.rail)
        list_shell.pack(fill="both", expand=True, pady=12)
        self.search.trace_add("write", lambda *_: self.catalog())
        shell, self.detail = scroll_panel(self.library)
        shell.pack(fill="both", expand=True)
        # Firmware editor: embedded VS Code for the selected board (Windows; see editor_pane.py).
        self.editor = EditorPane(self.tabs, self)
        self.tabs.add(self.editor, text="IDE")
        self.run_review = RunReviewPane(self.tabs, self)
        self.tabs.add(self.run_review, text="Alloy Run Review")
        if project:
            self.workflow = WorkflowPanel(self.tabs, self)
            self.tabs.insert(0, self.workflow, text="Workflow")
            self.tabs.select(self.workflow)
        else:
            self.tabs.select(self.simulation)
        bottom = frame(root, BG, padx=20, pady=5)
        bottom.pack(fill="x")
        label(bottom, "", 9, MUTED, textvariable=self.status).pack(anchor="w")
        self.refresh()
        self.tabs.bind("<<NotebookTabChanged>>", self.tab_changed)

    @property
    def part(self):
        return PARTS[self.part_id]

    @staticmethod
    def clear(parent):
        for child in parent.winfo_children():
            child.destroy()

    def tab_changed(self, _):
        selected = self.tabs.select()
        if selected != str(self.simulation):
            self.simulation.close_native()
        if selected == str(self.editor):
            self.editor.after_idle(self.editor.activate)
        elif selected == str(self.library):
            self.refresh()
        elif selected == str(self.run_review):
            self.run_review.activate()

    def catalog(self):
        self.clear(self.items)
        query = self.search.get().strip().casefold()
        found = False
        picks = self.store.picks()
        cart = self.store.cart()
        for key, component in PARTS.items():
            title = component["name"] + "\n" + KINDS[component["kind"]]
            if query in title.casefold():
                self.catalog_row(
                    title + ("\nIn assembly" if self.is_in_assembly(key, picks) else "")
                    + ("\nIn cart" if cart.get(key) is False else ""),
                    self.inspected_actuator is None
                    and self.inspected_catalogue_part is None and key == self.part_id,
                    lambda key=key: self.inspect(key),
                )
                found = True
        actuators = [
            (key, name) for key, name in self.robot_actuators()
            if query in (name + " robot actuator").casefold()
        ]
        if actuators:
            label(self.items, "From imported robot", 10, MUTED, bold=True).pack(
                anchor="w", pady=(12, 4)
            )
            for key, name in actuators:
                self.catalog_row(
                    name, key == self.inspected_actuator,
                    lambda key=key: self.inspect_actuator(key),
                )
        saved = [
            (key, bundle) for key, (_, bundle) in self.saved_parts.items()
            if query in f"{bundle['name']} {bundle['kind']} {key}".casefold()
        ]
        if saved:
            label(self.items, "Saved from catalogue", 10, MUTED, bold=True).pack(
                anchor="w", pady=(12, 4)
            )
            for key, bundle in saved:
                self.catalog_row(
                    bundle["name"] + ("\nIn cart" if cart.get(key) is True else ""),
                    key == self.inspected_catalogue_part,
                    lambda key=key: self.inspect_catalogue_part(key),
                )
        if not found and not actuators and not saved:
            label(self.items, "No matching components", color=MUTED).pack(anchor="w")

    def catalog_row(self, title, selected, command):
        row = label(
            self.items, title, 11, ACCENT if selected else TEXT,
            padx=12, pady=10, cursor="hand2",
        )
        row.configure(bg=FIELD if selected else PANEL)
        row.bind("<Button-1>", lambda _event: command())
        if not selected:
            row.bind("<Enter>", lambda _event: row.configure(bg=FIELD))
            row.bind("<Leave>", lambda _event: row.configure(bg=PANEL))
        wrap_to_width(row, inset=30).pack(fill="x", pady=1)

    def robot_actuators(self):
        simulation = self.simulation
        if simulation.doc is None or simulation.model is None:
            return
        model = simulation.model
        for index in range(model.nu):
            name = model.actuator(index).name or f"Actuator {index + 1}"
            yield (simulation.doc.source, index, name), name

    def inspect_actuator(self, key):
        self.inspected_catalogue_part = None
        self.inspected_actuator = key
        self.refresh()

    def inspect(self, key):
        self.inspected_catalogue_part = None
        self.inspected_actuator = None
        self.part_id = key
        self.refresh()

    def show_actuator_details(self):
        _, index, name = self.inspected_actuator
        model = self.simulation.model
        label(self.detail, "Robot actuator", 10, ACCENT).pack(anchor="w")
        label(self.detail, name, 24, bold=True).pack(anchor="w", pady=(3, 10))
        label(self.detail, self.simulation.doc.title, 11, MUTED).pack(anchor="w")
        if model.actuator_ctrllimited[index]:
            lo, hi = model.actuator_ctrlrange[index]
            label(self.detail, f"Control range  {lo:g} to {hi:g}", 11).pack(
                anchor="w", pady=(12, 4)
            )
        button(
            self.detail, "Show in Simulation",
            lambda: self.simulation.show_actuator(index), True,
        ).pack(anchor="w", pady=(12, 0))

    def inspect_catalogue_part(self, part_id):
        self.inspected_actuator = None
        self.inspected_catalogue_part = part_id
        self.refresh()

    def save_catalogue_part(self, part_id, catalogue_url, bundle):
        self.store.save_catalogue_part(part_id, catalogue_url, bundle)
        self.saved_parts[part_id] = (catalogue_url, bundle)
        if self.tabs.select() == str(self.library):
            self.refresh()
        self.status.set(f"Added to library · {bundle['name']}")

    def show_saved_part(self):
        part_id = self.inspected_catalogue_part
        catalogue_url, bundle = self.saved_parts[part_id]
        label(self.detail, "Saved from catalogue", 10, ACCENT).pack(anchor="w")
        label(self.detail, bundle["name"], 24, bold=True).pack(anchor="w", pady=(3, 10))
        label(self.detail, f"{bundle['kind']}  ·  Version {bundle['version']}", 11, MUTED).pack(anchor="w")
        label(self.detail, f"Catalogue ID  {part_id}", 10, MUTED).pack(anchor="w", pady=(4, 0))
        label(
            self.detail, f"Model  {bundle.get('model_file') or 'No model provided'}", 11
        ).pack(anchor="w", pady=(12, 4))
        profile = bundle.get("profile")
        if isinstance(profile, dict) and profile.get("name"):
            label(self.detail, f"Saved profile  {profile['name']}", 11).pack(anchor="w")
        for name, value in (bundle.get("specs") or {}).items():
            label(self.detail, f"{name}  {value}", 10, MUTED, wraplength=550).pack(
                anchor="w", pady=(3, 0)
            )
        actions = frame(self.detail)
        actions.pack(fill="x", pady=(14, 4))
        self.cart_button(actions, part_id, from_catalogue=True).pack(side="left", padx=(0, 8))
        if not self.simulation_available(part_id, from_catalogue=True):
            label(
                self.detail, "Available for planning and purchasing. Simulation is unavailable for this part.",
                10, MUTED, wraplength=460,
            ).pack(anchor="w", pady=(4, 0))
        button(
            actions, "View prices and vendors ↗",
            lambda: webbrowser.open(f"{catalogue_url}/#/part/{quote(part_id, safe='')}"),
        ).pack(side="left")

    def open_catalogue(self):
        """Show the shared catalogue in its own tab (created the first time)."""
        if getattr(self, "catalogue", None) is not None:
            self.tabs.select(self.catalogue)
            return
        from catalogue_window import CataloguePanel

        def open_local(part_id):
            self.search.set("")
            self.show_library(part_id)

        self.catalogue = CataloguePanel(
            self.tabs, local_ids=PARTS, open_local=open_local,
            use_model=self.use_catalogue_model if not self.project else None,
            save_part=self.save_catalogue_part if self.project else None,
        )
        self.tabs.add(self.catalogue, text="Shared catalogue")
        self.tabs.select(self.catalogue)

    def use_catalogue_model(self, key, filename, data):
        # Validate like a manual import before selecting the part for placement or wiring.
        if (not isinstance(filename, str) or filename in {"", ".", ".."}
                or "/" in filename or "\\" in filename):
            raise ValueError("The catalogue returned an invalid model filename.")
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not isinstance(data, bytes):
            raise ValueError("The catalogue returned an invalid model file.")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / filename
            path.write_bytes(data)
            try:
                self.store.attach(key, "model", path)
            except ParseError as err:
                raise ValueError(f"Invalid model XML: {err}") from err
        self.inspected_actuator = self.inspected_catalogue_part = None
        self.part_id = key
        self.search.set("")
        self.add()
        self.status.set(f"Added {PARTS[key]['name']} from the shared catalogue")

    def cart_button(self, parent, part_id, from_catalogue=False):
        in_cart = self.store.cart().get(part_id) is from_catalogue
        return button(
            parent, "Remove from cart" if in_cart else "Add to cart",
            lambda: self.change_cart(part_id, from_catalogue, remove=in_cart),
            not in_cart,
        )

    def change_cart(self, part_id, from_catalogue, *, remove):
        if remove:
            self.store.remove_cart_part(part_id)
        else:
            self.store.save_cart_part(part_id, from_catalogue)
        name = (self.saved_parts[part_id][1] if from_catalogue else PARTS[part_id])["name"]
        self.status.set(f"{'Removed from cart' if remove else 'Added to cart'} · {name}")
        self.refresh()

    def simulation_available(self, part_id, from_catalogue):
        if not from_catalogue:
            return part_id in PARTS
        _, bundle = self.saved_parts[part_id]
        return part_id in CATALOG and bool(bundle.get("model_file") and bundle.get("model_content"))

    def refresh_cart(self):
        panel = self.simulation.cart_items
        self.clear(panel)
        picks = self.store.picks()
        cart = self.store.cart()
        if not cart:
            label(panel, "Choose parts in Component library.", 10, MUTED, wraplength=225).pack(
                anchor="w", pady=(0, 5)
            )
            return
        for part_id, from_catalogue in cart.items():
            component = (
                self.saved_parts.get(part_id, (None, None))[1]
                if from_catalogue else PARTS.get(part_id)
            )
            if component is None:
                continue
            row = frame(panel)
            row.pack(fill="x", pady=(2, 7))
            wrap_to_width(label(row, component["name"], 10, bold=True)).pack(fill="x")
            if not self.simulation_available(part_id, from_catalogue):
                label(row, "Simulation unavailable", 9, MUTED).pack(anchor="w")
                continue
            attached = self.is_in_assembly(part_id, picks)
            button(
                row, "Configure" if attached else "Add to simulation",
                lambda part_id=part_id, from_catalogue=from_catalogue, attached=attached:
                    self.add_cart_part(part_id, from_catalogue, attached),
            ).pack(anchor="w", pady=(2, 0))

    def add_cart_part(self, part_id, from_catalogue, attached):
        self.inspected_actuator = self.inspected_catalogue_part = None
        self.part_id = part_id
        try:
            if from_catalogue and not attached:
                _, bundle = self.saved_parts[part_id]
                self.use_catalogue_model(part_id, bundle["model_file"], bundle["model_content"])
            else:
                self.add()
        except (ValueError, OSError, sqlite3.Error) as err:
            self.simulation.info.set(f"Couldn't add this part: {err}")

    def is_in_assembly(self, part_id, picks):
        kind = PARTS[part_id]["kind"]
        if kind == "camera":
            return kind in self.simulation.mounts
        return picks.get(kind) == part_id

    def included(self):
        return self.is_in_assembly(self.part_id, self.store.picks())

    def refresh(self):
        self.editor.refresh()
        self.refresh_cart()
        if self.inspected_actuator is not None and not any(
            key == self.inspected_actuator for key, _ in self.robot_actuators()
        ):
            self.inspected_actuator = None
        self.catalog()
        self.clear(self.detail)
        if self.inspected_catalogue_part is not None:
            self.show_saved_part()
            return
        if self.inspected_actuator is not None:
            self.show_actuator_details()
            return
        c = self.part
        label(
            self.detail, KINDS[c["kind"]] + "   /   v" + c["version"], 10, ACCENT
        ).pack(anchor="w")
        head = frame(self.detail)
        head.pack(fill="x", pady=(3, 5))
        label(head, c["name"], 24, bold=True).pack(side="left")
        actions = frame(head)
        actions.pack(side="right")
        attached = self.included()
        self.cart_button(actions, self.part_id).pack(fill="x")
        if attached:
            button(actions, "Configure in simulation", self.add).pack(fill="x", pady=(4, 0))
            button(actions, "Remove from assembly", self.remove).pack(fill="x", pady=(4, 0))
        label(self.detail, c["description"], 11, MUTED, wraplength=610).pack(
            anchor="w", pady=(0, 15)
        )
        if c["kind"] in ("board", "sensor"):
            draw(self.detail, c["kind"])
        for name, value in c["specs"].items():
            row = frame(self.detail)
            row.pack(fill="x", pady=2)
            label(row, name, 10, MUTED, width=17).pack(side="left")
            label(row, value, 10).pack(side="left")
        label(self.detail, c["provenance"], 9, MUTED, wraplength=600).pack(
            anchor="w", pady=10
        )
        if c.get("source"):
            button(
                self.detail, c["reference"] + " ↗", lambda: webbrowser.open(c["source"])
            ).pack(anchor="w")
        if c["kind"] != "camera":
            frame(self.detail, LINE, height=1).pack(fill="x", pady=14)
            for role, title in (
                ("model", "Simulation model"),
                ("source", "Arduino sketch"),
                ("firmware", "Compiled firmware"),
            ):
                if role != "model" and c["kind"] != "board":
                    continue
                row = frame(self.detail)
                row.pack(fill="x", pady=3)
                asset = self.store.asset(c["id"], role)
                label(row, title, 10, bold=True, width=17).pack(side="left")
                label(row, asset[0] if asset else "No file attached", 10, MUTED).pack(
                    side="left"
                )
                button(row, "Choose file…", lambda r=role: self.attach(r)).pack(
                    side="right"
                )
            if c["kind"] == "board":
                label(
                    self.detail,
                    "Attach the sketch first, then the Uno application HEX exported from Arduino IDE.",
                    9,
                    MUTED,
                    wraplength=610,
                ).pack(anchor="w", pady=5)
                button(self.detail, "Use example firmware", self.example_firmware).pack(
                    anchor="w"
                )
        self.simulation.update_summary()
        self.simulation.update_firmware_controls()

    def close_project(self):
        """Close this project and go back to the Home screen."""
        if not self.save_before_close():
            return
        self.editor.close()
        self.simulation.close_native()
        for child in self.root.winfo_children():
            child.destroy()
        self.store.db.close()
        if self.on_close:
            self.on_close()

    def save_before_close(self):
        if self.editor.save_sketch():
            return True
        self.tabs.select(self.editor)
        return False

    def show_library(self, key=None):
        if key:
            self.inspect(key)
        self.tabs.select(self.library)

    def add(self):
        kind = self.part["kind"]
        if kind != "camera":
            self.store.select(self.part_id)
        self.tabs.select(self.simulation)
        self.simulation.edit_component(kind)
        self.refresh()

    def remove(self):
        kind = self.part["kind"]
        if kind == "board" and not self.save_before_close():
            return
        if kind in ("sensor", "camera") and not self.simulation.remove_mount(kind):
            return
        if kind != "camera":
            self.store.remove(kind)
        self.refresh()

    def toggle_selection(self):
        if self.included():
            self.remove()
        else:
            self.add()

    def attach(self, role, part_id=None):
        part_id = part_id or self.part_id
        pattern = {
            "source": "*.ino",
            "firmware": "*.hex",
            "model": "*.json" if PARTS[part_id]["kind"] == "board" else "*.xml",
        }[role]
        name = filedialog.askopenfilename(
            parent=self.root, filetypes=[(role.title(), pattern)]
        )
        if name:
            try:
                self.store.attach(part_id, role, Path(name))
            except (ValueError, OSError, sqlite3.Error, ParseError) as err:
                messagebox.showerror(
                    "Could not attach file", str(err), parent=self.root
                )
                return
            self.status.set("Attached " + Path(name).name)
            self.refresh()

    def example_firmware(self):
        path = ROOT / "examples" / "RangeControl"
        if self.store.asset("uno-r3", "firmware") and not messagebox.askyesno(
            "Replace firmware",
            "Use the bundled example sketch and compiled image?",
            parent=self.root,
        ):
            return
        self.store.attach("uno-r3", "source", path / "RangeControl.ino")
        self.store.attach("uno-r3", "firmware", path / "RangeControl.ino.hex")
        self.refresh()

    def save_bindings(self):
        try:
            self.store.save_bindings(
                {k: v.get().strip() for k, v in self.binding_fields.items()},
                self.store.scene_target(),
            )
        except (ValueError, sqlite3.Error) as err:
            self.simulation.info.set(str(err))
            return False
        return True

    def ready(self):
        picks = self.store.picks()
        for key in ("uno-r3", "hc-sr04"):
            if key not in picks.values():
                self.show_library(key)
                self.status.set("Add " + PARTS[key]["name"] + " to the simulation.")
                return False
        if not self.store.asset("uno-r3", "firmware"):
            self.show_library("uno-r3")
            self.status.set("Attach compiled firmware or choose Use example firmware.")
            return False
        return self.save_bindings()

    def export(self):
        if not self.ready():
            return
        doc = self.simulation.doc
        if doc and not self.simulation.prepare_robot():
            return
        name = filedialog.asksaveasfilename(
            parent=self.root,
            initialfile="Robot project.zip",
            defaultextension=".zip",
            filetypes=[("MuJoCo project", "*.zip")],
        )
        if name:
            try:
                self.store.export(Path(name), robot=doc)
            except (ValueError, OSError, sqlite3.Error, ParseError) as err:
                messagebox.showerror("Export failed", str(err), parent=self.root)
                return
            self.status.set("Exported " + Path(name).name)

    def load_example(self, target):
        if not messagebox.askyesno(
            "Load example",
            "Replace the current component selections, bindings and firmware with the working example?",
            parent=self.root,
        ):
            return
        self.store.load_example(target)
        for k, v in self.store.bindings().items():
            self.binding_fields[k].set(v)
        self.simulation.forget_document()
        self.tabs.select(self.simulation)
        self.simulation.run_preset()
        self.refresh()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", type=Path)
    parser.add_argument(
        "--controls",
        action="store_true",
        help="Open the robot in the full MuJoCo controls pane.",
    )
    parser.add_argument("--native-host", type=int)
    parser.add_argument("--signal", type=Path)
    parser.add_argument("--firmware", type=Path)
    parser.add_argument("--project", type=Path, help="Open this project (.pidproj file or folder).")
    args = parser.parse_args()
    if args.native_host is not None:
        from native_controls import launch

        launch(args.scene, args.native_host, args.signal, args.firmware)
        return
    configure_display()
    root = tk.Tk()
    if args.scene or args.controls:
        # Direct launch on a robot file: the single shared workspace, as before projects.
        directory = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PID Payloads"
        store = Workspace(directory / "library.sqlite3")
        try:
            app = Library(root, store)
            def close():
                if app.save_before_close():
                    app.editor.close()
                    root.destroy()

            root.protocol("WM_DELETE_WINDOW", close)

            def open_workspace():
                app.simulation.startup(args.scene)
                if args.controls and app.simulation.model is not None:
                    root.after_idle(app.simulation.native_button.invoke)

            root.after_idle(open_workspace)
            root.mainloop()
        finally:
            store.db.close()
        return
    shell = Shell(root)
    shell.enable_catalogue_handoff()
    if args.project:
        shell.open_path(args.project)
    else:
        shell.show_home()
    root.mainloop()


class Shell:
    """KiCad-style flow: a Home screen listing projects; opening one shows the workspace tabs."""

    def __init__(self, root):
        self.root, self.library = root, None
        self.catalogue_handoff = self.catalogue_job = None
        self.catalogue_import = None
        setup(root)
        root.geometry("1230x790")
        root.minsize(970, 660)
        root.protocol("WM_DELETE_WINDOW", self.quit)

    def enable_catalogue_handoff(self):
        from catalogue_handoff import CatalogueHandoff, HANDOFF_PORT
        from catalogue_window import CatalogueClient

        self.catalogue_client = CatalogueClient()
        try:
            self.catalogue_handoff = CatalogueHandoff(self.catalogue_client.base)
        except OSError:
            messagebox.showwarning(
                "Website import unavailable",
                f"Actuate couldn't listen on local port {HANDOFF_PORT}. "
                "If another Actuate window is already running, open the destination project in that window.",
                parent=self.root,
            )
            return
        self.catalogue_job = self.root.after(250, self.check_catalogue_handoff)

    def check_catalogue_handoff(self):
        if self.catalogue_import is not None:
            library, part_id, reply, download = self.catalogue_import
            if reply.cancelled():
                self.catalogue_import = None
            elif download.done():
                self.catalogue_import = None
                if reply.set_running_or_notify_cancel():
                    reply.set_result(self.finish_catalogue_import(library, part_id, download))
        if self.catalogue_import is None:
            try:
                part_id, reply = self.catalogue_handoff.requests.get_nowait()
            except Empty:
                pass
            else:
                if self.library is None:
                    if reply.set_running_or_notify_cancel():
                        reply.set_result((409, "Open the destination project in Actuate, then try again."))
                elif not reply.cancelled():
                    self.catalogue_import = (
                        self.library, part_id, reply, self.catalogue_client.fetch_bundle(part_id),
                    )
        self.catalogue_job = self.root.after(100, self.check_catalogue_handoff)

    def finish_catalogue_import(self, library, part_id, download):
        if self.library is not library:
            return 409, "The destination project changed while loading the part. Open it and try again."
        try:
            library.save_catalogue_part(part_id, self.catalogue_client.base, download.result())
        except (ValueError, OSError, sqlite3.Error, CatalogueError) as err:
            return 400, str(err)
        return 200, f"Added to library · {library.project.name}"

    def show_home(self):
        from home import HomeScreen

        self.library = None
        for child in self.root.winfo_children():
            child.destroy()
        self.root.title("Actuate  /  Projects")
        HomeScreen(self.root, self.open_project).pack(fill="both", expand=True)

    def open_path(self, path):
        import projects

        try:
            self.open_project(projects.open_project(path))
        except (OSError, ValueError) as err:
            messagebox.showerror("Couldn't open the project", str(err), parent=self.root)
            self.show_home()

    def open_project(self, project, example=None):
        """Open a project; `example` ("so101", "bench", "turtlebot") fills a new project."""
        import projects

        for child in self.root.winfo_children():
            child.destroy()
        project.touch()
        projects.remember(project)
        store = Workspace(project.workspace)
        self.library = Library(self.root, store, project=project, on_close=self.show_home)

        def start():
            sim = self.library.simulation
            if example in ("so101", "bench"):
                store.load_example(example)
                for key, value in store.bindings().items():
                    self.library.binding_fields[key].set(value)
                sim.forget_document()
                sim.run_preset()
            else:
                sim.startup(None)

        self.root.after_idle(start)

    def quit(self):
        if self.library:
            if not self.library.save_before_close():
                return
            self.library.editor.close()
            self.library.simulation.close_native()
            self.library.store.db.close()
        if self.catalogue_handoff is not None:
            self.root.after_cancel(self.catalogue_job)
            if self.catalogue_import is not None:
                _, _, reply, _ = self.catalogue_import
                if reply.set_running_or_notify_cancel():
                    reply.set_result((503, "Actuate closed before saving the part."))
            self.catalogue_handoff.close()
            self.catalogue_handoff = None
        self.root.destroy()


if __name__ == "__main__":
    main()
