"""MuJoCo software viewport inside the desktop notebook. No external viewer window."""

import math
import tempfile
import time
import tkinter as tk
import zipfile
from contextlib import ExitStack
from pathlib import Path
from tkinter import filedialog, ttk

from bridge import RobotBridge, read_project
from runtime.run_sim import UnoRuntime, move_target


class SimulationPanel(ttk.Frame):
    def __init__(self, parent, store, save_bindings):
        super().__init__(parent, padding=8)
        self.store = store
        self.save_bindings = save_bindings
        self.resources = ExitStack()
        self.model = self.renderer = self.bridge = self.runtime = None
        self.scene = None
        self.timer = None
        self.playing = False
        self.drag = None
        self.info = tk.StringVar(
            value="Open a robot XML or run the assembly selected in the library."
        )
        self.stats = tk.StringVar()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        toolbar = ttk.Frame(self)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        ttk.Button(toolbar, text="Open robot XML…", command=self.choose_xml).pack(
            side="left"
        )
        ttk.Button(toolbar, text="Run library preset", command=self.run_preset).pack(
            side="left", padx=4
        )
        self.attach = ttk.Button(
            toolbar, text="Run assembly on robot", command=self.run_on_robot
        )
        self.attach.pack(side="left")
        self.attach.state(["disabled"])
        self.screen = tk.Label(self, bg="#162c2b", fg="#cedbd5", text="MuJoCo viewport")
        self.screen.grid(row=1, column=0, sticky="nsew")
        self.screen.bind("<ButtonPress-1>", self.start_drag)
        self.screen.bind("<B1-Motion>", self.orbit)
        self.screen.bind("<MouseWheel>", self.zoom)

        controls = ttk.Frame(self)
        controls.grid(row=2, column=0, sticky="ew", pady=6)
        self.play = ttk.Button(controls, text="Play", command=self.toggle)
        self.play.pack(side="left")
        self.play.state(["disabled"])
        self.targets = []
        for text, metres in (("Target 10 cm", 0.10), ("Target 47 cm", 0.47)):
            button = ttk.Button(
                controls, text=text, command=lambda m=metres: self.set_target(m)
            )
            button.pack(side="left", padx=(4, 0))
            button.state(["disabled"])
            self.targets.append(button)
        self.drive = ttk.Frame(self)
        self.drive.grid(row=3, column=0, sticky="ew")
        self.actuator = ttk.Combobox(self.drive, state="readonly", width=16)
        self.actuator.pack(side="left")
        self.actuator.bind("<<ComboboxSelected>>", lambda _: self.select_actuator())
        self.slider = ttk.Scale(self.drive, command=self.set_control)
        self.slider.pack(side="left", fill="x", expand=True, padx=6)
        self.drive.grid_remove()
        ttk.Label(self, textvariable=self.stats).grid(row=4, column=0, sticky="w")
        ttk.Label(self, textvariable=self.info, wraplength=500).grid(
            row=5, column=0, sticky="w"
        )
        self.bind("<Destroy>", self.destroyed)

    def choose_xml(self):
        name = filedialog.askopenfilename(
            parent=self,
            title="Open a MuJoCo scene",
            filetypes=[("MuJoCo XML", "*.xml")],
        )
        if name:
            self.load(Path(name), firmware=False)

    def run_preset(self):
        if self.save_bindings():
            self.load(None, firmware=True)

    def run_on_robot(self):
        if self.scene and self.save_bindings():
            self.load(self.scene, firmware=True)

    def load(self, path, firmware):
        # Compile and draw the new scene before replacing the currently open scene.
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
                self.store.export(
                    archive, target="bench" if path else None, include_runner=False
                )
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
            width = min(640, model.vis.global_.offwidth)
            height = min(360, model.vis.global_.offheight)
            renderer = stack.enter_context(
                mujoco.Renderer(model, height=height, width=width)
            )
            camera = mujoco.MjvCamera()
            mujoco.mjv_defaultFreeCamera(model, camera)
            renderer.update_scene(data, camera=camera)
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
        self.resources.close()
        self.resources = stack
        self.mj, self.model, self.data = mujoco, model, data
        self.bridge, self.runtime = bridge, runtime
        self.renderer, self.camera, self.scene = renderer, camera, path
        self.image = image
        self.screen.configure(image=image, text="")
        self.play.state(["!disabled"])
        self.attach.state(["!disabled" if path else "disabled"])
        has_target = bool(
            bridge
            and "pid_echo_target" in [model.body(i).name for i in range(model.nbody)]
        )
        for button in self.targets:
            button.state(["!disabled" if has_target else "disabled"])
        if model.nu and not firmware:
            self.drive.grid()
            self.actuator["values"] = [
                model.actuator(i).name or f"Actuator {i}" for i in range(model.nu)
            ]
            self.actuator.current(0)
            self.select_actuator()
        else:
            self.drive.grid_remove()
        title = path.name if path else manifest["scene"]
        self.info.set(
            f"{title} · {'Uno firmware' if firmware else 'Physics only'} · Drag to orbit, scroll to zoom."
        )
        self.playing = firmware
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
        self.renderer.update_scene(self.data, camera=self.camera)
        self.image = self.photo(self.renderer.render())
        self.screen.configure(image=self.image)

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
                self.play.configure(text="Play")
                self.info.set(f"Simulation paused: {err}")
        self.timer = self.after(
            16 if self.playing and self.winfo_ismapped() else 80, self.tick
        )

    def refresh_stats(self):
        summary = f"Time {self.data.time:.2f} s"
        if self.bridge:
            metres = self.bridge.distance()
            reading = f"{100 * metres:.1f} cm" if metres >= 0 else "no return"
            summary += f"     Range {reading}"
            if hasattr(self.runtime, "last"):
                summary += f"     PWM {self.runtime.last['duty']:.0%}"
        self.stats.set(summary)

    def toggle(self):
        self.playing = not self.playing
        self.last_tick = time.monotonic()
        self.play.configure(text="Pause" if self.playing else "Play")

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
        move_target(self.bridge, distance)
        self.mj.mj_forward(self.model, self.data)
        self.draw()
        self.refresh_stats()

    def start_drag(self, event):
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
        if self.model is not None:
            scale = math.exp(-0.12 if event.delta > 0 else 0.12)
            self.camera.distance = max(0.02, min(10000, self.camera.distance * scale))
            self.draw()

    def stop_clock(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None

    def destroyed(self, event):
        if event.widget == self:
            self.stop_clock()
            self.resources.close()
