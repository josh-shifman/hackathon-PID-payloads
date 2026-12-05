"""Exercise a new assembly from the two-tab UI through a portable MuJoCo export."""

import importlib.util
import shutil
import tempfile
import tkinter as tk
import unittest
import zipfile
from pathlib import Path

from app import Library
from bridge import RobotBridge, read_project
from core import Workspace
from robot_document import SAMPLE, RobotDocument


@unittest.skipUnless(importlib.util.find_spec("mujoco"), "requires MuJoCo")
class RobotDesignTest(unittest.TestCase):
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
                    ["Simulation", "Component library", "VS Code"],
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
