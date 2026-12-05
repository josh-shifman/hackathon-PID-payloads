"""Exercise the design workspace, firmware editor and portable MuJoCo export."""

import importlib.util
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import Library
from bridge import RobotBridge, read_project
from core import Workspace
from robot_document import CAMERA_HALF_DEPTH, SAMPLE, TRANSDUCER_HALF_DEPTH, RobotDocument, mount_axes


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "requires MuJoCo")
class RobotDesignTest(unittest.TestCase):
    def test_drag_previews_local_pose_until_apply(self):
        import numpy as np

        with tempfile.TemporaryDirectory() as tmp, ExitStack() as cleanup:
            folder = Path(tmp)
            scene = folder / "robot.xml"
            scene.write_text(
                '<mujoco><worldbody><body name="link" pos="1 2 .5">'
                '<geom type="sphere" size=".1"/></body></worldbody></mujoco>',
                encoding="utf-8",
            )
            store = Workspace(folder / "state.sqlite")
            cleanup.callback(store.db.close)
            root = tk.Tk()
            cleanup.callback(root.destroy)
            panel = Library(root, store).simulation
            root.update()
            self.assertTrue(panel.import_robot(scene), panel.info.get())
            store.select("hc-sr04")
            panel.edit_component("sensor")
            saved = panel.doc.path.read_bytes()
            center = SimpleNamespace(x=panel.screen.winfo_width() // 2,
                                     y=panel.screen.winfo_height() // 2)
            panel.start_drag(center)
            self.assertTrue(panel.has_point)
            first = [v.get() for v in panel.pose[:3]]
            end = SimpleNamespace(x=center.x + 10, y=center.y)
            panel.drag_primary(end)
            panel.release_mount(end)
            self.assertTrue(panel.has_point)
            self.assertFalse(panel.follow_pointer)
            self.assertNotEqual(first, [v.get() for v in panel.pose[:3]])
            origin = np.array([float(v.get()) for v in panel.pose[:3]])
            angles = [float(v.get()) for v in panel.pose[3:]]
            forward = np.array(mount_axes(angles)[0])
            # The back of the sensor touches the sphere and points radially outward.
            np.testing.assert_allclose(origin - 2 * TRANSDUCER_HALF_DEPTH * forward,
                                       .1 * forward, atol=1e-6)
            panel.pose[3].set("45")
            panel.draw()
            self.assertIn("link (local)", panel.tip["text"])
            self.assertIn("Yaw 45.0°", panel.tip["text"])
            self.assertEqual(panel.doc.path.read_bytes(), saved)
            self.assertFalse(panel.mounts)
            panel.apply_mount()
            self.assertEqual(panel.mounts["sensor"]["angles"], [45, angles[1]])
            mounted = panel.doc.path.read_bytes()
            panel.edit_component("camera")
            panel.start_drag(end)
            self.assertTrue(panel.has_point)
            camera_origin = np.array([float(v.get()) for v in panel.pose[:3]])
            self.assertAlmostEqual(np.linalg.norm(camera_origin), .1 + 2 * CAMERA_HALF_DEPTH, places=5)
            panel.start_drag(SimpleNamespace(x=-10000, y=-10000))
            self.assertFalse(panel.has_point)
            panel.pose[0].set("0.03")
            panel.draw()
            self.assertIn("Inspection camera", panel.tip["text"])
            panel.cancel_mount()
            self.assertEqual(panel.doc.path.read_bytes(), mounted)
            self.assertFalse(panel.tip.winfo_manager())

    def test_fixed_urdf_link_accepts_a_mount(self):
        import mujoco

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "fixed.urdf"
            source.write_text(
                '<robot name="sample"><link name="base"><collision><geometry><box size=".1 .1 .1"/></geometry></collision></link></robot>',
                encoding="utf-8",
            )
            robot = RobotDocument(source)
            try:
                self.assertIn("base", robot.bodies)
                robot.write(
                    {"camera": {"body": "base", "xyz": [0, 0, 0.05], "angles": [0, 0]}},
                    "site",
                    None,
                )
                model = mujoco.MjModel.from_xml_path(str(robot.path))
                self.assertEqual(
                    model.cam_bodyid[model.camera("pid_inspection").id],
                    model.body("base").id,
                )
            finally:
                robot.close()

    def test_standalone_mesh_roundtrip(self):
        import mujoco

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            obj = folder / "part.obj"
            obj.write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n",
                encoding="ascii",
            )
            robot = RobotDocument(obj)
            try:
                self.assertIn("chassis", robot.bodies)
                robot.save_scene(folder / "part.zip")
            finally:
                robot.close()
            obj.unlink()
            with zipfile.ZipFile(folder / "part.zip") as archive:
                archive.extractall(folder / "out")
            self.assertEqual(
                mujoco.MjModel.from_xml_path(str(folder / "out" / "scene.xml")).nmesh, 1
            )

    def test_imported_mesh_zoom_uses_precise_scroll_deltas(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as cleanup:
            folder = Path(tmp)
            mesh = folder / "small.obj"
            mesh.write_text(
                "v 0 0 0\nv .002 0 0\nv 0 .002 0\nv 0 0 .002\n"
                "f 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n",
                encoding="ascii",
            )
            store = Workspace(folder / "workspace.sqlite")
            cleanup.callback(store.db.close)
            root = tk.Tk()
            cleanup.callback(root.destroy)
            panel = Library(root, store).simulation
            root.update()
            self.assertTrue(panel.import_robot(mesh), panel.info.get())
            start = panel.camera.distance
            panel.screen.event_generate("<MouseWheel>", delta=120)
            self.assertLess(panel.camera.distance, start)
            self.assertLess(panel.camera.distance, 0.02)
            pending = panel.zoom_job
            if panel.precise_scroll:
                with_horizontal = (40 << 16) | 2
                panel.screen.event_generate("<TouchpadScroll>", delta=with_horizontal)
                closer = panel.camera.distance
                self.assertLess(closer, start * 0.886)
                panel.screen.event_generate("<TouchpadScroll>", delta=0xffff & -2)
                self.assertGreater(panel.camera.distance, closer)
                distance = panel.camera.distance
                panel.screen.event_generate("<TouchpadScroll>", delta=40 << 16)
                self.assertEqual(panel.camera.distance, distance)
            self.assertIsNotNone(pending)
            self.assertEqual(panel.zoom_job, pending)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_mount_run_export_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            store = Workspace(folder / "workspace.sqlite")
            root = tk.Tk()
            original = SAMPLE.read_bytes()
            try:
                ui = Library(root, store)
                root.update()
                p = ui.simulation
                p.startup(None)
                self.assertEqual(
                    [ui.tabs.tab(t, "text") for t in ui.tabs.tabs()],
                    ["Simulation", "Component library", "IDE", "Alloy Run Review"],
                )
                base_sensors = p.model.nsensor
                self.assertFalse(p.mounts)
                ui.show_library("hc-sr04")
                ui.add()
                self.assertEqual(ui.tabs.select(), str(p))
                self.assertEqual(p.placing, "sensor")
                p.body.set("base")
                for v, n in zip(p.pose, (0.09, 0, 0.1, 0, 0)):
                    v.set(str(n))
                p.apply_mount()
                self.assertEqual(p.model.nsensor, base_sensors + 1, p.info.get())
                p.add_target()
                for distance in (0.1, 0.47):
                    p.set_target(distance)
                    self.assertAlmostEqual(
                        p.data.sensordata[p.model.sensor_adr[p.range_id]],
                        distance,
                        places=4,
                    )
                ui.show_library("inspection-camera")
                ui.add()
                p.body.set("base")
                p.apply_mount()
                self.assertGreaterEqual(p.model.camera("pid_inspection").id, 0)
                ui.show_library("uno-r3")
                ui.example_firmware()
                ui.add()
                self.assertEqual(p.editor_kind, "board")
                p.run_on_robot()
                self.assertIsNotNone(p.runtime, p.info.get())
                p.single_step()
                self.assertGreater(p.runtime.last["cycles"], 0)
                self.assertTrue(p.prepare_robot(), p.info.get())
                store.export(folder / "robot.zip", robot=p.doc, include_runner=False)
                out = folder / "export"
                with zipfile.ZipFile(folder / "robot.zip") as archive:
                    archive.extractall(out)
                config, assets = read_project(out)
                bridge = RobotBridge(out / "scene.xml", config, assets)
                self.assertEqual(
                    bridge.model.actuator(bridge.actuator).name, "wheel_left"
                )
                self.assertEqual(
                    bridge.model.camera("pid_inspection").name, "pid_inspection"
                )
                self.assertEqual(SAMPLE.read_bytes(), original)
                mounts = p.mounts.copy()
                root.destroy()
                root = tk.Tk()
                ui = Library(root, store)
                root.update()
                ui.simulation.startup(None)
                self.assertEqual(ui.simulation.mounts, mounts, ui.simulation.info.get())
            finally:
                root.destroy()
                store.db.close()

    def test_editor_runs_sketch_on_the_robot_selected_at_build_start(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as cleanup:
            folder = Path(tmp)
            store = Workspace(folder / "workspace.sqlite")
            cleanup.callback(store.db.close)
            store.load_example("so101")
            root = tk.Tk()
            cleanup.callback(root.destroy)
            ui = Library(root, store)
            panel = ui.simulation
            sensor = {"body": "base", "xyz": [0.09, 0, 0.10], "angles": [0, 0]}
            self.assertTrue(
                panel.import_robot(SAMPLE, restore={"sensor": sensor}), panel.info.get()
            )
            panel.edit_component("board")
            edit = next(
                b for b in panel.wiring.winfo_children()
                if b.winfo_class() == "TButton" and b.cget("text") == "Edit sketch in IDE"
            )
            with (
                patch("editor_pane.code_executable", side_effect=ValueError("Test editor")),
                patch.object(ui.editor, "open_external") as open_external,
            ):
                edit.invoke()
                root.update()
            editor = ui.editor
            self.assertEqual(ui.tabs.select(), str(editor))
            source = "void setup() {}\nvoid loop() {}\n"
            expected_source = source.encode("utf-8")
            if editor.buffer is not None:
                open_external.assert_not_called()
                self.assertEqual(editor.buffer.cget("state"), "normal")
                editor.buffer.replace("1.0", "end-1c", source)
            else:
                editor.sketch = folder / "Robot.ino"
                editor.sketch.write_text(source, encoding="utf-8")
                expected_source = editor.sketch.read_bytes()
            firmware = store.asset("uno-r3", "firmware")[1]
            resume_compile = threading.Event()
            observed = {}

            def run_tool(command, **options):
                if command[0] == "arduino-cli":
                    if not resume_compile.wait(timeout=10):
                        raise RuntimeError("Timed out waiting for robot switch")
                    build = Path(command[command.index("--output-dir") + 1])
                    build.mkdir()
                    (build / "Robot.ino.hex").write_bytes(firmware)
                else:
                    project = options["cwd"]
                    manifest, assets = read_project(project)
                    bridge = RobotBridge(project / "scene.xml", manifest, assets)
                    observed.update(
                        scene=manifest["scene"],
                        source=assets["board", "source"],
                        actuator=bridge.model.actuator(bridge.actuator).name,
                    )
                return subprocess.CompletedProcess(command, 0)

            with (
                patch("editor_pane.shutil.which", return_value="arduino-cli"),
                patch("editor_pane.subprocess.run", side_effect=run_tool),
            ):
                editor.test()
                self.assertTrue(editor.busy, editor.note.get())
                self.assertEqual(ui.tabs.select(), str(editor))
                panel.forget_document()
                store.load_example("bench")
                resume_compile.set()
                event = editor.events.get(timeout=30)
                self.assertEqual(event, ("status", "Simulation running"))
                self.assertEqual(editor.events.get(timeout=30), ("done", "Simulation closed"))
            self.assertEqual(
                observed,
                {"scene": SAMPLE.stem, "source": expected_source, "actuator": "wheel_left"},
            )
