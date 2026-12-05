"""Regression for the actual downloadable sensor, firmware and MuJoCo closed loop."""

import importlib.util
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from bridge import RobotBridge, read_project
from core import Workspace
from runtime.run_sim import UnoRuntime, move_target


@unittest.skipUnless(
    shutil.which("node") and importlib.util.find_spec("mujoco"),
    "requires Node and MuJoCo",
)
class SimulationExportTests(unittest.TestCase):
    def test_uploaded_program_responds_to_near_and_far_targets(self):
        import mujoco

        for target in ("so101", "bench"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as folder:
                project = Path(folder)
                store = Workspace(project / "library.sqlite")
                try:
                    store.load_example(target)
                    store.export(project / "project.zip")
                    with zipfile.ZipFile(project / "project.zip") as archive:
                        archive.extractall(project)
                finally:
                    store.db.close()
                scene = project / "scene.xml"
                # The stock loader accepts the exported XML with no injected assets.
                standalone = mujoco.MjModel.from_xml_path(str(scene))
                self.assertEqual(standalone.nq, 6 if target == "so101" else 1)
                manifest, assets = read_project(project)
                bridge = RobotBridge(scene, manifest, assets)
                avr = UnoRuntime(project, manifest, assets)
                try:
                    joint = bridge.model.actuator_trnid[bridge.actuator, 0]
                    qpos = bridge.model.jnt_qposadr[joint]
                    positions = []
                    for distance, high in [(0.47, True), (0.10, False), (0.47, True)]:
                        move_target(bridge, distance)
                        elapsed = bridge.data.time
                        samples = []
                        while bridge.data.time - elapsed < 0.25:
                            bridge.physics_tick(avr.advance)
                            if bridge.data.time - elapsed > 0.18:
                                samples.append(avr.last["duty"])
                        mean = sum(samples) / len(samples)
                        if high:
                            self.assertAlmostEqual(mean, 160 / 255, delta=0.04)
                        else:
                            self.assertEqual(mean, 0)
                        positions.append(float(bridge.data.qpos[qpos]))
                    self.assertGreater(positions[0], positions[1] + 0.005)
                    self.assertGreater(positions[2], positions[1] + 0.005)
                    self.assertGreater(avr.last["echoes"], 5)
                    self.assertAlmostEqual(
                        avr.last["cycles"], bridge.data.time * 16e6, delta=5
                    )
                finally:
                    avr.close()
