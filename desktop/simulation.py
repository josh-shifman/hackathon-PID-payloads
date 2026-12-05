"""MuJoCo software viewport inside the desktop notebook. No external viewer window."""

import json
import math
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import zipfile
from contextlib import ExitStack
from pathlib import Path
from tkinter import filedialog, ttk
from xml.etree import ElementTree as ET

from bridge import RobotBridge, read_project
from core import CATALOG, ROOT
from mount_preview import add_mount_preview, pick_surface, snapped_pose
from robot_document import SAMPLE, SAMPLE_KEY, RobotDocument
from runtime.run_sim import UnoRuntime, move_target
from theme import ACCENT, BG, LINE, MUTED, PANEL, button, frame, label, scroll_panel, wrap_to_width


ROBOT_FILE_TYPES = (".xml", ".urdf", ".stl", ".obj")


def ask_robot_file(parent):
    return filedialog.askopenfilename(
        parent=parent,
        title="Import robot or mesh",
        filetypes=[
            ("Robot or mesh", " ".join("*" + suffix for suffix in ROBOT_FILE_TYPES)),
            ("All files", "*.*"),
        ],
    )


class SimulationPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app, self.store, self.save_bindings = app, app.store, app.save_bindings
        self.resources = ExitStack()
        self.model = self.renderer = self.bridge = self.runtime = None
        self.scene = self.doc = self.timer = self.drag = None
        self.playing = False
        self.native = self.native_timer = self.native_folder = None
        self.mounts = {}
        self.placing = None
        self.has_point = self.follow_pointer = self.setting_pose = False
        self.tip_at = self.preview_job = None
        self.resize_job = self.zoom_job = None
        self.range_id = None
        self.camera_id = -1
        self.info = tk.StringVar(value="Import a robot to begin.")
        self.stats = tk.StringVar()
        self.title = tk.StringVar(value="Simulation")
        self.summary = tk.StringVar()
        self.body = tk.StringVar()
        self.pose = [tk.StringVar(value="0") for _ in range(5)]
        self.editor_kind = "sensor"
        self.pending_kind = None
        self.host = frame(self, BG)
        self.host.pack(side="left", fill="both", expand=True, padx=(0, 9))
        heads = frame(self.host, BG)
        heads.pack(fill="x", pady=(0, 8))
        label(heads, "", 18, bold=True, textvariable=self.title).pack(side="left")
        button(heads, "Import robot…", self.choose_xml, True).pack(side="right")
        firmware_bar = frame(self.host)
        firmware_bar.pack(fill="x", pady=(0, 6))
        self.firmware_status = tk.StringVar()
        self.firmware_action = button(firmware_bar, "", self.run_on_robot)
        self.firmware_action.pack(side="right", padx=5, pady=4)
        self.firmware_label = wrap_to_width(label(
            firmware_bar, "", 10, ACCENT, bold=True, textvariable=self.firmware_status
        ))
        self.firmware_label.pack(
            side="left", fill="x", expand=True, padx=8
        )
        self.active_firmware = None
        self.canvas_shell = frame(self.host, PANEL)
        self.canvas_shell.pack(fill="both", expand=True)
        self.screen = tk.Label(
            self.canvas_shell,
            bg=PANEL,
            fg=MUTED,
            text="Open a robot to inspect its geometry.",
            width=1,
            height=1,
        )
        self.screen.pack(fill="both", expand=True)
        self.tip = tk.Label(self.canvas_shell, bg="#10261c", fg="#c2ffcf",
                            justify="left", padx=8, pady=5, highlightthickness=1,
                            highlightbackground="#5aa774", font=("TkDefaultFont", 9))
        self.screen.bind("<ButtonPress-1>", self.start_drag)
        self.screen.bind("<Motion>", self.hover_mount)
        self.screen.bind("<B1-Motion>", self.drag_primary)
        self.screen.bind("<ButtonRelease-1>", self.release_mount)
        self.screen.bind("<Leave>", self.leave_surface)
        self.screen.bind("<ButtonPress-3>", self.start_orbit)
        self.screen.bind("<B3-Motion>", self.orbit)
        self.screen.bind("<Escape>", lambda _: self.cancel_mount())
        self.screen.bind("<MouseWheel>", self.zoom)
        self.precise_scroll = bool(self.tk.call("info", "commands", "tk::PreciseScrollDeltas"))
        if self.precise_scroll:
            self.screen.bind("<TouchpadScroll>", self.zoom_touchpad)
        if self.tk.call("tk", "windowingsystem") == "x11":
            self.screen.bind("<Button-4>", lambda _: self.zoom_by(1))
            self.screen.bind("<Button-5>", lambda _: self.zoom_by(-1))
        self.screen.bind("<Configure>", self.resize_view)
        toolbar = frame(self.host, BG)
        toolbar.pack(fill="x", pady=(7, 0))
        self.play = button(toolbar, "Play", self.toggle)
        self.play.pack(side="left")
        self.play.state(["disabled"])
        button(toolbar, "Step", self.single_step).pack(side="left", padx=3)
        button(toolbar, "Reset", self.reset).pack(side="left")
        self.native_button = button(toolbar, "MuJoCo controls", self.toggle_native)
        self.native_button.pack(side="right")
        button(toolbar, "Camera", self.switch_camera).pack(side="right", padx=4)
        button(toolbar, "Zoom +", lambda: self.zoom_by(1)).pack(side="right", padx=(3, 0))
        button(toolbar, "Zoom −", lambda: self.zoom_by(-1)).pack(side="right")
        self.editor_buttons = [
            b for b in toolbar.winfo_children() if b != self.native_button
        ]
        self.drive = frame(self.host, BG)
        self.actuator = ttk.Combobox(self.drive, state="readonly", width=16)
        self.actuator.pack(side="left")
        self.actuator.bind("<<ComboboxSelected>>", lambda _: self.select_actuator())
        self.slider = ttk.Scale(self.drive, command=self.set_control)
        self.slider.pack(side="left", fill="x", expand=True, padx=6)
        label(self.host, "", 10, ACCENT, textvariable=self.stats).pack(
            anchor="w", pady=(6, 0)
        )
        wrap_to_width(label(self.host, "", 9, MUTED, textvariable=self.info)).pack(fill="x")
        self.inspector, self.inside = scroll_panel(self)
        self.inspector.configure(width=306)
        self.inspector.pack(side="right", fill="y", before=self.host)
        self.inspector.pack_propagate(False)
        q = self.inside
        wrap_to_width(label(q, "Attached components", 15, bold=True)).pack(fill="x")
        wrap_to_width(label(q, "", 10, MUTED, textvariable=self.summary)).pack(
            fill="x", pady=(3, 8)
        )
        wrap_to_width(label(q, "Shopping cart", 13, bold=True)).pack(fill="x", pady=(8, 4))
        self.cart_items = frame(q)
        self.cart_items.pack(fill="x")
        button(q, "Choose components…", app.show_library).pack(fill="x")
        self.mode = tk.StringVar(value="Sensor mount")
        mode = ttk.Combobox(
            q,
            state="readonly",
            textvariable=self.mode,
            values=("Sensor mount", "Camera mount", "Controller wiring"),
        )
        mode.pack(fill="x", pady=(18, 7))
        mode.bind(
            "<<ComboboxSelected>>",
            lambda _: self.edit_component(
                {
                    "Sensor mount": "sensor",
                    "Camera mount": "camera",
                    "Controller wiring": "board",
                }[self.mode.get()]
            ),
        )
        self.mount_frame = frame(q)
        self.wiring = frame(q)
        self.mount_hint = label(self.mount_frame, "", 9, MUTED, wraplength=248)
        self.mount_hint.pack(anchor="w", pady=(0, 6))
        label(self.mount_frame, "Parent body", color=MUTED).pack(anchor="w")
        self.body_menu = ttk.Combobox(
            self.mount_frame, textvariable=self.body, state="readonly"
        )
        self.body_menu.pack(fill="x", pady=(3, 6))
        button(self.mount_frame, "Place on robot", self.arm_pick).pack(fill="x")
        row = frame(self.mount_frame)
        row.pack(fill="x", pady=7)
        for i, name in enumerate(("X · m", "Y · m", "Z · m", "Yaw · °", "Pitch · °")):
            col = i if i < 3 else i - 3
            y = 0 if i < 3 else 2
            label(row, name, 9, MUTED).grid(row=y, column=col, sticky="w")
            ttk.Entry(row, width=7, textvariable=self.pose[i]).grid(
                row=y + 1, column=col, sticky="ew", padx=(0, 3), pady=(1, 5)
            )
            row.columnconfigure(col, weight=1)
        self.apply_button = button(self.mount_frame, "Apply mount", self.apply_mount, True)
        self.apply_button.pack(fill="x")
        self.cancel_button = button(self.mount_frame, "Cancel placement", self.cancel_mount)
        for variable in (self.body, *self.pose):
            variable.trace_add("write", self.pose_changed)
        label(self.wiring, "Control output", color=MUTED).pack(anchor="w")
        self.control_menu = ttk.Combobox(
            self.wiring, textvariable=app.binding_fields["actuator"]
        )
        self.control_menu.pack(fill="x", pady=(2, 7))
        for key, title in (
            ("trigger_pin", "Trigger pin"),
            ("echo_pin", "Echo pin"),
            ("pwm_pin", "PWM pin"),
            ("site", "Rangefinder site"),
        ):
            row = frame(self.wiring)
            row.pack(fill="x", pady=2)
            label(row, title, 10, MUTED).pack(side="left")
            ttk.Entry(row, textvariable=app.binding_fields[key], width=14).pack(
                side="right"
            )
        button(self.wiring, "Save wiring", self.save_wiring).pack(fill="x", pady=5)
        button(
            self.wiring, "Edit sketch in IDE", lambda: app.tabs.select(app.editor)
        ).pack(fill="x")
        self.mount_hint.configure(text="Choose a component to mount it on the robot.")
        self.actions = frame(q)
        self.actions.pack(fill="x", pady=(14, 0))
        frame(self.actions, LINE, height=1).pack(fill="x", pady=(0, 10))
        self.target_row = frame(self.actions)
        self.target_add = button(self.actions, "Add range test target", self.add_target)
        self.targets = []
        for text, m in (("Near · 10 cm", 0.10), ("Far · 47 cm", 0.47)):
            b = button(self.target_row, text, lambda metres=m: self.set_target(metres))
            b.pack(side="left", expand=True, fill="x")
            self.targets.append(b)
        button(self.actions, "Save robot scene…", self.save_scene).pack(
            fill="x", pady=4
        )
        self.examples = ttk.Combobox(
            self.actions,
            state="readonly",
            values=("Clean TurtleBot3", "SO-101 firmware demo", "Sensor bench demo"),
        )
        self.examples.set("Open an example…")
        self.examples.pack(fill="x", pady=4)
        self.examples.bind("<<ComboboxSelected>>", self.open_example)
        self.bind("<Destroy>", self.destroyed)

    def startup(self, explicit):
        row = self.store.db.execute(
            "SELECT value FROM settings WHERE key='robot_document'"
        ).fetchone()
        saved = json.loads(row[0]) if row else {}
        source = explicit or saved.get("source") or SAMPLE_KEY
        if source == SAMPLE_KEY:
            source = SAMPLE
        restored = self.import_robot(
            source, restore=None if explicit else saved.get("mounts", {})
        )
        if restored and (self.mounts.get("sensor") or self.store.picks().get("sensor")):
            self.edit_component("sensor", pick=False)
        self.update_summary()

    def persist(self):
        data = (
            {
                "source": SAMPLE_KEY
                if self.doc.source == SAMPLE
                else str(self.doc.source),
                "mounts": self.mounts,
            }
            if self.doc
            else {}
        )
        with self.store.db:
            self.store.db.execute(
                "INSERT OR REPLACE INTO settings VALUES ('robot_document',?)",
                (json.dumps(data),),
            )

    def update_summary(self):
        picks = self.store.picks()
        names = []
        for kind, part_id in picks.items():
            if part_id in CATALOG:
                name = CATALOG[part_id]["name"]
                if kind == "sensor" and self.doc and kind not in self.mounts:
                    name += " (awaiting mount)"
                elif kind in self.mounts:
                    name += f"  ·  {self.mounts[kind]['body']}"
                names.append(name)
        if "camera" in self.mounts:
            names.append(f"Inspection camera  ·  {self.mounts['camera']['body']}")
        self.summary.set("\n".join(f"•  {name}" for name in names) or "No components attached")

    def choose_xml(self):
        name = ask_robot_file(self)
        if name:
            self.import_robot(Path(name))

    def open_example(self, _=None):
        idx = self.examples.current()
        self.examples.set("Open an example…")
        if idx == 0:
            self.import_robot(SAMPLE)
        elif idx in (1, 2):
            self.app.load_example("so101" if idx == 1 else "bench")

    def import_robot(self, source, restore=None):
        self.close_native()
        try:
            new = RobotDocument(source)
            if restore:
                try:
                    new.write(
                        restore,
                        self.app.binding_fields["site"].get(),
                        self.store.asset("hc-sr04", "model")[1],
                    )
                except Exception:
                    new.close()
                    raise
        except (OSError, ValueError, RuntimeError, ImportError, KeyError) as err:
            self.info.set(f"Import failed: {err}")
            return False
        old = self.doc
        self.doc = new
        if not self.load(new.path, False):
            self.doc = old
            new.close()
            return False
        if old:
            old.close()
        self.mounts = new.mounts.copy()
        self.body_menu["values"] = new.bodies
        self.set_fields("base" if "base" in new.bodies else next(iter(new.bodies), ""), [])
        self.control_menu["values"] = self.actuator["values"]
        if (
            self.model.nu
            and self.app.binding_fields["actuator"].get() not in self.actuator["values"]
        ):
            self.app.binding_fields["actuator"].set(self.model.actuator(0).name or "")
        self.title.set(new.title)
        self.update_summary()
        self.persist()
        if not self.store.picks():
            self.mount_frame.pack_forget()
            self.wiring.pack_forget()
        self.info.set("Physics only  ·  Drag to orbit. Scroll to zoom.")
        if self.pending_kind:
            kind = self.pending_kind
            self.pending_kind = None
            self.edit_component(kind)
        return True

    def forget_document(self):
        self.close_native()
        self.end_placement()
        if self.doc:
            self.doc.close()
        self.doc = None
        self.mounts = {}
        self.persist()

    def edit_component(self, kind, pick=True):
        self.close_native()
        self.end_placement()
        self.editor_kind = kind
        self.mode.set(
            {
                "board": "Controller wiring",
                "sensor": "Sensor mount",
                "camera": "Camera mount",
            }[kind]
        )
        self.mount_frame.pack_forget()
        self.wiring.pack_forget()
        box = self.wiring if kind == "board" else self.mount_frame
        box.pack(fill="x", before=self.actions)
        if kind == "board":
            self.info.set(
                "Choose the actuator and pins. The Uno runs as a logical controller."
            )
            return
        self.mount_hint.configure(
            text="Yaw 0° points along the parent body’s +X axis. Positive pitch aims upward."
        )
        if not self.doc:
            self.pending_kind = kind
            self.info.set(
                "Import a robot or open the clean TurtleBot example to place this component."
            )
            return
        pose = self.mounts.get(kind)
        self.set_fields(pose["body"] if pose else self.body.get(),
                        [*pose["xyz"], *pose["angles"]] if pose else [0] * 5)
        if pick:
            self.arm_pick()

    def arm_pick(self):
        if not self.doc:
            self.info.set("Import a robot first.")
            return
        self.placing = self.editor_kind
        self.has_point = self.has_point or self.placing in self.mounts
        self.follow_pointer = True
        self.tip_at = None
        self.cancel_button.pack(fill="x", pady=(3, 0))
        self.screen.configure(cursor="crosshair")
        self.queue_preview()
        self.info.set(
            "Drag to snap to a robot surface. The arrow points out from the face. Release, then choose Apply mount."
        )

    def set_fields(self, body, values):
        self.setting_pose = True
        try:
            self.body.set(body)
            for var, value in zip(self.pose, values):
                var.set(str(value))
        finally:
            self.setting_pose = False

    def pose_changed(self, *_):
        if self.setting_pose or not self.doc or not self.mount_frame.winfo_manager():
            return
        self.placing = self.editor_kind
        self.has_point = True
        self.follow_pointer = False
        self.tip_at = None
        self.cancel_button.pack(fill="x", pady=(3, 0))
        self.queue_preview()

    def end_placement(self):
        active = self.placing
        self.placing = self.tip_at = self.drag = None
        self.follow_pointer = self.has_point = False
        self.screen.configure(cursor="")
        self.tip.place_forget()
        self.cancel_button.pack_forget()
        self.apply_button.state(["!disabled"])
        if active:
            self.queue_preview()

    def cancel_mount(self):
        if self.placing:
            self.edit_component(self.editor_kind, pick=False)
            self.info.set("Placement cancelled.")

    def queue_preview(self):
        if self.preview_job is None:
            self.preview_job = self.after(16, self.refresh_preview)

    def refresh_preview(self):
        self.preview_job = None
        if self.renderer and not self.native and self.winfo_ismapped():
            self.draw()

    def preview_values(self):
        if not self.has_point or self.body.get() not in self.doc.bodies:
            return None
        try:
            values = [float(v.get()) for v in self.pose]
        except ValueError:
            return None
        return values if all(map(math.isfinite, values)) else None

    def hover_mount(self, event):
        if self.placing and self.follow_pointer:
            self.pick(event)

    def leave_surface(self, _):
        if self.placing and self.follow_pointer and self.has_point:
            self.has_point = False
            self.queue_preview()

    def drag_primary(self, event):
        if self.placing:
            self.pick(event)
        else:
            self.orbit(event)

    def release_mount(self, event):
        if self.placing:
            self.pick(event)
            if self.has_point:
                self.follow_pointer = False
                self.info.set("Snapped to the body. Choose Apply mount to attach, or drag to another face.")
        self.drag = None

    def pick(self, event):
        w, h = self.image.width(), self.image.height()
        x = (event.x - (self.screen.winfo_width() - w) / 2) / w
        y = 1 - (event.y - (self.screen.winfo_height() - h) / 2) / h
        hit = None
        if 0 <= x <= 1 and 0 <= y <= 1:
            hit = pick_surface(
                self.mj, self.model, self.data, self.renderer.scene,
                self.display_options, x, y, w / h, self.ignored_pick_geoms,
            )
        if hit is None or hit[0] == 0 or self.model.body(hit[0]).name not in self.doc.bodies:
            self.has_point = False
            self.queue_preview()
            return
        body, point, normal = hit
        pose = snapped_pose(self.placing, point, normal, self.data.xpos[body],
                            self.data.xmat[body].reshape(3, 3))
        self.set_fields(self.model.body(body).name, [f"{value:.7f}" for value in pose])
        self.has_point = True
        self.tip_at = (event.x, event.y)
        self.queue_preview()

    def apply_document(self):
        if not self.doc:
            return False
        try:
            self.doc.write(
                self.mounts,
                self.app.binding_fields["site"].get(),
                self.store.asset("hc-sr04", "model")[1],
            )
        except (KeyError, ValueError, RuntimeError, OSError) as err:
            self.info.set(f"Mount could not be applied: {err}")
            return False
        if not self.load(self.doc.path, False):
            return False
        self.title.set(self.doc.title)
        self.persist()
        self.update_summary()
        return True

    def apply_mount(self):
        if not self.doc:
            self.info.set("Import a robot first.")
            return
        kind = self.editor_kind
        if self.placing and self.preview_values() is None:
            self.info.set("Pick a point on the robot or enter finite mount coordinates and angles.")
            return
        if kind == "sensor" and self.store.picks().get("sensor") != "hc-sr04":
            self.app.show_library("hc-sr04")
            self.app.status.set("Choose Add to simulation to place this sensor.")
            return
        try:
            values = [float(v.get()) for v in self.pose]
        except ValueError:
            self.info.set("Use numbers for position, yaw and pitch.")
            return
        old = self.mounts
        self.mounts = {
            **old,
            kind: {"body": self.body.get(), "xyz": values[:3], "angles": values[3:]},
        }
        if not self.apply_document():
            self.mounts = old
            return
        self.info.set(
            f"Mounted on {self.body.get()}. "
            + (
                "Use Camera to look through it."
                if kind == "camera"
                else "Add a range test target to check its direction."
            )
        )
        self.app.refresh()

    def remove_mount(self, kind):
        if self.placing == kind:
            self.cancel_mount()
        if kind not in self.mounts:
            return True
        old = self.mounts
        self.mounts = {
            k: v
            for k, v in old.items()
            if k != kind and not (kind == "sensor" and k == "target")
        }
        if self.apply_document():
            return True
        self.mounts = old
        return False

    def prepare_robot(self, *, select_tab=True):
        if self.doc:
            if select_tab:
                self.app.tabs.select(self)
            try:
                sensor_xml = self.store.asset("hc-sr04", "model")[1]
                site_name = self.app.binding_fields["site"].get().strip()
                self.doc.write(self.mounts, site_name, sensor_xml)
                model = self.mj.MjModel.from_xml_path(str(self.doc.path))
                name = ET.fromstring(sensor_xml).find("sensor/rangefinder").get("name")
                sensor = model.sensor(name).id
                if (
                    model.sensor_type[sensor] != self.mj.mjtSensor.mjSENS_RANGEFINDER
                    or model.sensor_objid[sensor] != model.site(site_name).id
                    or model.sensor_dim[sensor] != 1
                ):
                    raise ValueError(
                        "The selected HC-SR04 needs a scalar rangefinder on its configured site."
                    )
                actuator = model.actuator(
                    self.app.binding_fields["actuator"].get().strip()
                ).id
                if not model.actuator_ctrllimited[actuator]:
                    raise ValueError("Choose an actuator with a finite control range.")
            except (KeyError, ValueError, RuntimeError, OSError) as err:
                self.info.set(f"Check the sensor mount and controller wiring: {err}")
                return False
        return True

    def save_wiring(self):
        if self.save_bindings():
            self.info.set("Controller wiring saved.")

    def save_scene(self):
        if not self.doc:
            self.info.set("Import a robot to save an edited scene.")
            return
        out = filedialog.asksaveasfilename(
            parent=self,
            defaultextension=".zip",
            initialfile="Robot scene.zip",
            filetypes=[("Scene and assets", "*.zip")],
        )
        if out:
            try:
                self.doc.save_scene(out)
                self.info.set("Saved scene.xml and referenced assets.")
            except OSError as err:
                self.info.set(str(err))

    def run_preset(self):
        if self.save_bindings():
            self.load(None, firmware=True)

    def update_firmware_controls(self):
        board = self.store.picks().get("board")
        attached = self.store.asset(board, "firmware") if board else None
        def choose():
            if board:
                self.app.attach("firmware", board)
            else:
                self.app.show_library("uno-r3")

        if self.native:
            status = "Firmware in native viewer" if self.runtime else "Physics only in native viewer"
            self.firmware_action.pack_forget()
            self.firmware_status.set(status)
            return
        elif self.runtime:
            status = "Firmware running" if self.playing else "Firmware paused"
            if attached and attached[1] != self.active_firmware:
                status += " · New build ready"
                action, command = "Run new firmware", self.run_on_robot
            else:
                action, command = "Change firmware…", choose
        elif attached:
            status, action, command = "Firmware ready", "Start firmware", self.run_on_robot
        else:
            status, action, command = "No firmware attached", "Choose firmware…", choose
        if self.model is not None and not self.runtime:
            status = "Physics only · " + status
        self.firmware_action.pack(side="right", padx=5, pady=4, before=self.firmware_label)
        self.firmware_status.set(status)
        self.firmware_action.configure(text=action, command=command)

    def run_on_robot(self):
        if not self.app.ready():
            return
        if self.doc and not self.prepare_robot():
            return
        self.load(self.doc.path if self.doc else None, firmware=True)

    def single_step(self):
        if self.model is None:
            return
        if self.playing:
            self.toggle()
        if self.runtime:
            self.bridge.physics_tick(self.runtime.advance)
        else:
            self.mj.mj_step(self.model, self.data)
        self.draw()
        self.refresh_stats()

    def reset(self):
        if self.model is not None:
            self.load(self.scene, firmware=self.runtime is not None)

    def switch_camera(self):
        if self.model is None:
            return
        self.camera_id += 1
        if self.camera_id >= self.model.ncam:
            self.camera_id = -1
        self.draw()
        self.info.set(
            "Free camera"
            if self.camera_id == -1
            else "Camera: " + str(self.model.camera(self.camera_id).name)
        )

    def toggle_native(self):
        if self.native:
            self.close_native()
            return
        if self.model is None:
            return
        if self.placing:
            self.cancel_mount()
        scene = self.scene or (self.active_project / "scene.xml")
        self.native_folder = tempfile.TemporaryDirectory(prefix="pid-controls-")
        signal = Path(self.native_folder.name) / "window"
        self.native_host = tk.Frame(self.canvas_shell, bg=BG)
        self.native_host.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.native_host.update_idletasks()
        args = [sys.executable]
        if not getattr(sys, "frozen", False):
            args.append(str(ROOT / "app.py"))
        args += [
            "--native-host",
            str(self.native_host.winfo_id()),
            "--signal",
            str(signal),
            "--scene",
            str(scene),
        ]
        if self.runtime:
            args += ["--firmware", str(self.active_project)]
        if self.playing:
            self.toggle()
        try:
            self.native = subprocess.Popen(
                args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        except OSError as err:
            self.native_folder.cleanup()
            self.native_folder = None
            self.native_host.destroy()
            self.info.set(f"Could not open MuJoCo controls: {err}")
            return
        self.update_firmware_controls()
        self.native_button.configure(text="Return to editor")
        self.inspector.pack_forget()
        for btn in self.editor_buttons:
            btn.state(["disabled"])
        self.drive.pack_forget()
        self.stats.set("")
        self.info.set("Opening the official MuJoCo controls…")
        self.poll_native()

    def poll_native(self):
        self.native_timer = None
        if not self.native:
            return
        folder = Path(self.native_folder.name)
        if self.native.poll() is not None:
            err = folder / "window.error"
            msg = (
                err.read_text("utf-8")
                if err.exists()
                else "Returned to the placement editor."
            )
            self.close_native()
            self.info.set(msg)
            return
        if (folder / "window").exists():
            self.info.set(
                "MuJoCo controls  ·  Independent live session. Return to editor to change mounts."
            )
        self.native_timer = self.after(300, self.poll_native)

    def close_native(self):
        if not self.native:
            return
        if self.native_timer:
            self.after_cancel(self.native_timer)
            self.native_timer = None
        (Path(self.native_folder.name) / "window.stop").touch()
        try:
            self.native.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.native.terminate()
            self.native.wait(timeout=5)
        self.native = None
        self.native_folder.cleanup()
        self.native_folder = None
        self.native_host.destroy()
        self.update_firmware_controls()
        self.native_button.configure(text="MuJoCo controls")
        self.inspector.pack(side="right", fill="y", before=self.host)
        for btn in self.editor_buttons:
            btn.state(["!disabled"])
        if self.model.nu and not self.runtime:
            self.drive.pack(fill="x", pady=4)
        self.refresh_stats()

    def resize_view(self, _):
        if self.resize_job:
            self.after_cancel(self.resize_job)
        self.resize_job = self.after(160, self.fit_view)

    def fit_view(self):
        self.resize_job = None
        if self.native or not self.renderer or not self.screen.winfo_ismapped():
            return
        width = min(1280, max(2, self.screen.winfo_width()))
        height = min(850, max(2, self.screen.winfo_height()))
        if (width, height) == (self.renderer.width, self.renderer.height):
            return
        self.model.vis.global_.offwidth = max(width, self.model.vis.global_.offwidth)
        self.model.vis.global_.offheight = max(height, self.model.vis.global_.offheight)
        replacement = self.mj.Renderer(self.model, height=height, width=width)
        self.renderer.close()
        self.renderer = replacement
        self.draw()

    def load(self, path, firmware):
        # Compile and draw the new scene before replacing the currently open scene.
        self.close_native()
        stack = ExitStack()
        try:
            import mujoco

            bridge = runtime = None
            if firmware:
                folder = Path(
                    stack.enter_context(
                        tempfile.TemporaryDirectory(prefix="pid-preview-")
                    )
                )
                archive = folder / "project.zip"
                self.store.export(archive, include_runner=False, robot=self.doc)
                with zipfile.ZipFile(archive) as bundle:
                    bundle.extractall(folder)
                manifest, assets = read_project(folder)
                bridge = RobotBridge(path or folder / "scene.xml", manifest, assets)
                runtime = UnoRuntime(folder, manifest, assets)
                stack.callback(runtime.close)
                model, data = bridge.model, bridge.data
            else:
                model = mujoco.MjModel.from_xml_path(str(path))
                data = mujoco.MjData(model)
            mujoco.mj_forward(model, data)
            width = min(1280, max(480, self.screen.winfo_width()))
            height = min(850, max(300, self.screen.winfo_height()))
            model.vis.global_.offwidth = max(model.vis.global_.offwidth, width)
            model.vis.global_.offheight = max(model.vis.global_.offheight, height)
            renderer = mujoco.Renderer(model, height=height, width=width)
            stack.callback(renderer.close)
            camera = mujoco.MjvCamera()
            mujoco.mjv_defaultFreeCamera(model, camera)
            if self.doc and self.doc.source.name == "scene_turtlebot3_burger.xml":
                camera.lookat[:] = [0, 0, 0.09]
                camera.distance = 0.59
                camera.azimuth = 140
                camera.elevation = -22
            options = mujoco.MjvOption()
            renderer.update_scene(data, camera=camera, scene_option=options)
            pixels = renderer.render()
            image = self.photo(pixels)
        except (
            ImportError,
            OSError,
            ValueError,
            KeyError,
            RuntimeError,
            tk.TclError,
        ) as err:
            stack.close()
            self.info.set(f"Could not open simulation: {err}")
            return False

        self.stop_clock()
        self.end_placement()
        if self.renderer:
            self.renderer.close()
        self.resources.close()
        self.resources = stack
        self.mj, self.model, self.data = mujoco, model, data
        self.bridge, self.runtime = bridge, runtime
        self.renderer, self.camera, self.scene = renderer, camera, path
        self.active_project = folder if firmware else None
        self.display_options = options
        self.ignored_pick_geoms = []
        if self.doc and "sensor" in self.doc.mounts:
            for name in self.doc.transducer_names:
                geom_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, name)
                if geom_id >= 0:
                    self.ignored_pick_geoms.append(geom_id)
        self.camera_id = -1
        self.image = image
        self.screen.configure(image=image, text="")
        self.play.state(["!disabled"])

        sensor_xml = self.store.asset("hc-sr04", "model")[1]
        sensor_name = ET.fromstring(sensor_xml).find("sensor/rangefinder").get("name")
        try:
            self.range_id = model.sensor(sensor_name).id
        except KeyError:
            self.range_id = None
        has_target = self.range_id is not None and "pid_echo_target" in [
            model.body(i).name for i in range(model.nbody)
        ]
        self.target_add.pack_forget()
        if self.range_id is not None and not has_target and self.doc:
            self.target_add.pack(fill="x", pady=4)
        if has_target:
            self.target_row.pack(fill="x", pady=4)
        else:
            self.target_row.pack_forget()
        for target_button in self.targets:
            target_button.state(["!disabled" if has_target else "disabled"])
        if model.nu and not firmware:
            self.drive.pack(fill="x", pady=4)
            self.actuator["values"] = [
                model.actuator(i).name or f"Actuator {i}" for i in range(model.nu)
            ]
            self.actuator.current(0)
            self.select_actuator()
        else:
            self.drive.pack_forget()
        title = (
            self.doc.title if self.doc else (path.stem if path else manifest["scene"])
        )
        self.title.set(title)
        self.info.set(
            f"{title} · {'Uno firmware' if firmware else 'Physics only'} · Drag to orbit, scroll to zoom."
        )
        self.active_firmware = assets["board", "firmware"] if firmware else None
        self.playing = firmware
        self.update_firmware_controls()
        self.play.configure(text="Pause" if firmware else "Play")
        self.last_tick = time.monotonic()
        self.remainder = 0
        self.refresh_stats()
        self.timer = self.after(1, self.tick)
        return True

    def photo(self, pixels):
        height, width = pixels.shape[:2]
        ppm = f"P6\n{width} {height}\n255\n".encode("ascii") + pixels.tobytes()
        return tk.PhotoImage(master=self, data=ppm, format="PPM")

    def draw(self):
        self.renderer.update_scene(
            self.data,
            camera=self.camera if self.camera_id < 0 else self.camera_id,
            scene_option=self.display_options,
        )
        if self.placing and self.doc:
            values = self.preview_values()
            self.apply_button.state(["!disabled" if values is not None else "disabled"])
            if values is None:
                self.tip.place_forget()
            else:
                body = self.model.body(self.body.get()).id
                rotation = self.data.xmat[body].reshape(3, 3)
                origin = self.data.xpos[body] + rotation @ values[:3]
                add_mount_preview(self.mj, self.renderer.scene, self.placing, origin,
                                  rotation, values[3:])
                self.show_mount_tip(values)
        self.image = self.photo(self.renderer.render())
        self.screen.configure(image=self.image)

    def show_mount_tip(self, values):
        x, y, z, yaw, pitch = values
        kind = "HC-SR04" if self.placing == "sensor" else "Inspection camera"
        self.tip.configure(text=(
            f"{kind}  ·  {self.body.get()} (local)\n"
            f"X {x * 1000:.1f}   Y {y * 1000:.1f}   Z {z * 1000:.1f} mm\n"
            f"Yaw {yaw:.1f}°   Pitch {pitch:.1f}°"
        ), wraplength=max(80, self.screen.winfo_width() - 30))
        width, height = self.tip.winfo_reqwidth(), self.tip.winfo_reqheight()
        px, py = 10, 10
        if self.tip_at:
            mx, my = self.tip_at
            px = mx + 14 if mx + 14 + width <= self.screen.winfo_width() else mx - width - 14
            py = my + 14 if my + 14 + height <= self.screen.winfo_height() else my - height - 14
        self.tip.place(x=max(0, px), y=max(0, py))
        self.tip.lift()

    def tick(self):
        self.timer = None
        now = time.monotonic()
        elapsed = min(now - self.last_tick, 0.06)
        self.last_tick = now
        if self.playing and self.winfo_ismapped():
            try:
                dt = self.model.opt.timestep
                self.remainder += elapsed
                # Bound each UI callback even for expensive firmware or tiny timesteps.
                deadline = now + 0.018
                while self.remainder >= dt and time.monotonic() < deadline:
                    if self.runtime:
                        self.bridge.physics_tick(self.runtime.advance)
                    else:
                        self.mj.mj_step(self.model, self.data)
                    self.remainder -= dt
                self.remainder = min(self.remainder, max(dt, 0.05))
                self.draw()
                self.refresh_stats()
            except (
                ImportError,
                OSError,
                ValueError,
                KeyError,
                RuntimeError,
                tk.TclError,
            ) as err:
                self.playing = False
                self.update_firmware_controls()
                self.play.configure(text="Play")
                self.info.set(f"Simulation paused: {err}")
        self.timer = self.after(
            16 if self.playing and self.winfo_ismapped() else 80, self.tick
        )

    def refresh_stats(self):
        summary = f"Time {self.data.time:.2f} s"
        if self.range_id is not None:
            metres = float(self.data.sensordata[self.model.sensor_adr[self.range_id]])
            reading = f"{100 * metres:.1f} cm" if metres >= 0 else "no return"
            summary += f"     Range {reading}"
            if hasattr(self.runtime, "last"):
                summary += f"     PWM {self.runtime.last['duty']:.0%}"
        self.stats.set(summary)

    def toggle(self):
        self.playing = not self.playing
        self.update_firmware_controls()
        self.last_tick = time.monotonic()
        self.play.configure(text="Pause" if self.playing else "Play")

    def show_actuator(self, index):
        self.app.tabs.select(self)
        if self.runtime:
            self.info.set("Firmware is controlling the robot. Open a physics-only scene for manual control.")
            return
        self.actuator.current(index)
        self.select_actuator()

    def select_actuator(self):
        idx = self.actuator.current()
        if self.model.actuator_ctrllimited[idx]:
            lo, hi = self.model.actuator_ctrlrange[idx]
        else:
            lo, hi = -1.0, 1.0
        self.slider.configure(from_=lo, to=hi)
        self.slider.set(self.data.ctrl[idx])

    def set_control(self, value):
        idx = self.actuator.current()
        if self.model is not None and self.runtime is None and idx >= 0:
            self.data.ctrl[idx] = float(value)

    def set_target(self, distance):
        if self.range_id is None:
            return
        if self.bridge:
            move_target(self.bridge, distance)
        else:
            body = self.model.body("pid_echo_target").id
            mocap = self.model.body_mocapid[body]
            if mocap < 0:
                return
            site = self.model.sensor_objid[self.range_id]
            axis = self.data.site_xmat[site].reshape(3, 3)[:, 2]
            self.data.mocap_pos[mocap] = self.data.site_xpos[site] + axis * (
                distance + 0.04
            )
        self.mj.mj_forward(self.model, self.data)
        self.draw()
        self.refresh_stats()

    def add_target(self):
        if self.range_id is None or not self.doc:
            return
        site = self.model.sensor_objid[self.range_id]
        axis = self.data.site_xmat[site].reshape(3, 3)[:, 2]
        pos = (self.data.site_xpos[site] + 0.51 * axis).tolist()
        previous = self.mounts
        self.mounts = {**previous, "target": {"world": pos}}
        if not self.apply_document():
            self.mounts = previous
            return
        self.info.set(
            "Test target added. Use Near and Far to compare the sensor readings."
        )

    def start_drag(self, event):
        if self.placing:
            self.screen.focus_set()
            self.follow_pointer = True
            self.pick(event)
            self.drag = None
            return
        self.start_orbit(event)

    def start_orbit(self, event):
        self.tip_at = None
        self.drag = (event.x, event.y)

    def orbit(self, event):
        if self.model is not None and self.drag:
            x, y = self.drag
            self.camera.azimuth -= (event.x - x) * 0.4
            self.camera.elevation = max(
                -89, min(89, self.camera.elevation + (event.y - y) * 0.4)
            )
            self.drag = (event.x, event.y)
            self.draw()

    def zoom(self, event):
        # Tk 8 on Aqua uses small integer deltas. Tk 9 wheel notches are 120.
        aqua_legacy = sys.platform == "darwin" and not self.precise_scroll
        return self.zoom_by(event.delta / (8 if aqua_legacy else 120))

    def zoom_touchpad(self, event):
        _, delta_y = self.tk.call("tk::PreciseScrollDeltas", event.delta)
        return self.zoom_by(int(delta_y) / 36)

    def zoom_by(self, steps):
        if self.model is not None and steps:
            if self.camera_id >= 0:
                self.camera_id = -1
                self.info.set("Free camera  ·  Drag to orbit. Scroll to zoom.")
            extent = self.model.stat.extent
            scale = math.exp(-0.12 * max(-8, min(8, steps)))
            self.camera.distance = max(
                extent * 0.035, min(extent * 300, self.camera.distance * scale)
            )
            if self.zoom_job is None and not self.playing:
                self.zoom_job = self.after(16, self.draw_zoom)
        return "break"

    def draw_zoom(self):
        self.zoom_job = None
        if self.renderer and self.screen.winfo_ismapped():
            self.draw()

    def stop_clock(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None

    def destroyed(self, event):
        if event.widget == self:
            self.close_native()
            self.stop_clock()
            if self.resize_job:
                self.after_cancel(self.resize_job)
            if self.zoom_job is not None:
                self.after_cancel(self.zoom_job)
            if self.preview_job is not None:
                self.after_cancel(self.preview_job)
            if self.renderer:
                self.renderer.close()
            self.resources.close()
            if self.doc:
                self.doc.close()
