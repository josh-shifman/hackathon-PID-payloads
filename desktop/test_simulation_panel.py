"""Verify the embedded viewport with a real scene, firmware and native Tk widgets."""

import importlib.util
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from app import Library
from core import Workspace


@unittest.skipUnless(
    importlib.util.find_spec("mujoco") and shutil.which("node"),
    "requires MuJoCo and Node",
)
class SimulationPanelTest(unittest.TestCase):
    def test_firmware_plain_scene_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            store = Workspace(path / "library.sqlite")
            store.load_example("so101")
            root = tk.Tk()
            try:
                library = Library(root, store)
                panel = library.simulation
                library.tabs.select(panel)
                root.update()
                panel.run_preset()
                self.assertIsNotNone(panel.runtime, panel.info.get())
                self.assertEqual(panel.firmware_status.get(), "Firmware running")
                self.assertEqual(panel.firmware_action["text"], "Change firmware…")
                self.assertEqual(library.editor.run["text"], "Run in Simulation")
                worker = panel.runtime.worker
                for metres, active in ((0.47, True), (0.10, False)):
                    panel.set_target(metres)
                    target_time = panel.data.time + 0.2
                    deadline = time.monotonic() + 10
                    while panel.data.time < target_time and time.monotonic() < deadline:
                        root.update()
                    self.assertGreaterEqual(
                        panel.data.time, target_time, panel.info.get()
                    )
                    self.assertEqual(panel.runtime.last["duty"] > 0.1, active)
                panel.toggle()
                self.assertEqual(panel.firmware_status.get(), "Firmware paused")
                other_hex = path / "different.hex"
                other_hex.write_bytes(b":020000000000FE\n:00000001FF\n")
                with patch("app.filedialog.askopenfilename", return_value=str(other_hex)):
                    panel.firmware_action.invoke()
                self.assertEqual(panel.firmware_status.get(), "Firmware paused · New build ready")
                self.assertEqual(panel.firmware_action["text"], "Run new firmware")
                self.assertIs(panel.runtime.worker, worker)
                paused_at = panel.data.time
                root.update()
                self.assertEqual(paused_at, panel.data.time)
                self.assertFalse(panel.load(path / "missing.xml", firmware=False))
                self.assertIs(panel.runtime.worker, worker)
                scene = path / "robot.xml"
                scene.write_text(
                    '<mujoco><worldbody><body><joint name="j"/><geom size="0.1"/>'
                    '</body></worldbody><actuator><motor joint="j" name="turn" '
                    'ctrlrange="-2 2"/></actuator></mujoco>',
                    encoding="utf-8",
                )
                self.assertTrue(panel.load(scene, firmware=False), panel.info.get())
                self.assertEqual(panel.firmware_status.get(), "Physics only · Firmware ready")
                self.assertEqual(panel.firmware_action["text"], "Start firmware")
                self.assertIsNotNone(worker.poll())
                self.assertFalse(panel.playing)
                self.assertGreater(panel.image.width(), 0)
                panel.slider.set(1)
                self.assertEqual(panel.data.ctrl[0], 1)
            finally:
                root.destroy()
                store.db.close()
