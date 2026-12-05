"""Run from this directory with python -m unittest -v."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from bridge import RobotBridge, read_bundle
from core import DEFAULT_BINDINGS, ROOT, Workspace, check_hex, checked_bindings

# Two reset-vector bytes for parser fixtures only.
FIXTURE = b":020000000000FE\n:00000001FF\n"


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = Workspace(self.folder / "catalog.sqlite")
        self.addCleanup(self.db.db.close)
        self.hex = self.folder / "firmware.hex"
        self.hex.write_bytes(FIXTURE)
        self.bundle = self.folder / "assembly.zip"
        self.values = dict(DEFAULT_BINDINGS, actuator="probe_target")

    def prepare(self):
        for part in ("uno-r3", "hc-sr04"):
            self.db.select(part)
        self.db.attach("uno-r3", "firmware", self.hex)
        self.db.save_bindings(self.values)

    def test_saved_catalogue_part_remains_private_and_keeps_its_bundle(self):
        bundle = {
            "format": "pid-part/1", "id": "wheel-65mm", "kind": "wheel", "name": "65 mm wheel",
            "version": "1.2", "model_file": "wheel.xml", "model_content": "<mujoco/>",
            "profile": {"name": "Standard", "params": {"diameter": 0.065}},
        }
        another_project = Workspace(self.folder / "second.sqlite")
        self.addCleanup(another_project.db.close)
        self.db.save_catalogue_part("wheel-65mm", "http://localhost:8000", bundle)
        with self.assertRaises(ValueError):
            self.db.save_catalogue_part("wheel-65mm", "http://localhost:8000", {})
        self.db.save_cart_part("wheel-65mm", from_catalogue=True)
        self.db.save_cart_part("uno-r3")
        self.db.remove_cart_part("uno-r3")
        reopened = Workspace(self.folder / "catalog.sqlite")
        self.addCleanup(reopened.db.close)
        self.assertEqual(reopened.catalogue_parts()["wheel-65mm"], ("http://localhost:8000", bundle))
        self.assertEqual(another_project.catalogue_parts(), {})
        self.assertEqual(reopened.picks(), {})
        self.assertEqual(reopened.cart(), {"wheel-65mm": True})
        self.assertEqual(another_project.cart(), {})

    def test_export_and_reopen(self):
        self.prepare()
        self.db.save_bindings(dict(self.values, site="tool_mount"))
        self.db.export(self.bundle)
        manifest, assets = read_bundle(self.bundle)
        self.assertEqual(manifest["bindings"]["site"], "tool_mount")
        sensor = ET.fromstring(assets["sensor", "model"]).find("sensor/rangefinder")
        self.assertEqual(sensor.get("site"), "tool_mount")
        self.assertEqual(assets["board", "firmware"], FIXTURE)
        other = Workspace(self.folder / "catalog.sqlite")
        try:
            self.assertEqual(other.picks(), self.db.picks())
            self.assertEqual(other.asset("uno-r3", "firmware")[1], FIXTURE)
        finally:
            other.db.close()

    def test_replace_source_invalidates_binary_atomically(self):
        self.prepare()
        sketch = ROOT / "examples" / "RangeControl" / "RangeControl.ino"
        self.db.attach("uno-r3", "source", sketch)
        self.assertIsNone(self.db.asset("uno-r3", "firmware"))
        self.db.attach("uno-r3", "firmware", self.hex)
        self.db.attach("uno-r3", "source", sketch)
        self.assertIsNotNone(self.db.asset("uno-r3", "firmware"))

    def test_failed_import_preserves_existing_firmware(self):
        self.prepare()
        self.hex.write_bytes(b":00000001FE")
        with self.assertRaises(ValueError):
            self.db.attach("uno-r3", "firmware", self.hex)
        self.assertEqual(self.db.asset("uno-r3", "firmware")[1], FIXTURE)

    def test_incomplete_export_preserves_destination(self):
        self.prepare()
        self.db.remove("sensor")
        self.bundle.write_bytes(b"before")
        with self.assertRaises(ValueError):
            self.db.export(self.bundle)
        self.assertEqual(self.bundle.read_bytes(), b"before")

    def test_invalid_inputs(self):
        for data in (b"", b":00000001FF", FIXTURE + FIXTURE, b":020000000000FF"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                check_hex(data)
        for key, value in (("actuator", ""), ("trigger_pin", 8), ("pwm_pin", 12)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                checked_bindings(dict(self.values, **{key: value}))

    def test_bundled_example_is_ready_for_the_bench(self):
        self.db.load_example()
        self.db.export(self.bundle)
        manifest, assets = read_bundle(self.bundle)
        self.assertEqual(manifest["bindings"], self.values)
        image = ROOT / "examples" / "RangeControl" / "RangeControl.ino.hex"
        self.assertEqual(assets["board", "firmware"], image.read_bytes())
        self.assertIn(b"analogWrite", assets["board", "source"])

    def test_custom_models(self):
        board = self.folder / "board.json"
        profile = json.loads(self.db.asset("uno-r3", "model")[1])
        board.write_text(
            json.dumps(dict(profile, revision="team bench")), encoding="utf-8"
        )
        self.db.attach("uno-r3", "model", board)
        board.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.db.attach("uno-r3", "model", board)
        self.assertIn(b"team bench", self.db.asset("uno-r3", "model")[1])
        sensor = self.folder / "custom.xml"
        sensor.write_text(
            '<mujoco><sensor><rangefinder name="wrist" site="mount"/></sensor></mujoco>'
        )
        self.db.attach("hc-sr04", "model", sensor)
        self.assertEqual(self.db.asset("hc-sr04", "model")[0], "custom.xml")

    @unittest.skipUnless(
        importlib.util.find_spec("mujoco"), "optional MuJoCo dependency"
    )
    def test_physics_boundary(self):
        class ProbeRuntime:
            def advance(self, seconds, echo_width_us):
                self.last = seconds, echo_width_us
                return 0.5

        self.prepare()
        self.db.export(self.bundle)
        bridge = RobotBridge(ROOT / "examples" / "bench.xml", *read_bundle(self.bundle))
        self.assertAlmostEqual(bridge.distance(), 0.47)
        firmware = ProbeRuntime()
        bridge.step(firmware)
        self.assertAlmostEqual(firmware.last[1], 47 * 58)
        self.assertAlmostEqual(bridge.data.ctrl[0], 0.05)
        self.assertAlmostEqual(bridge.data.time, bridge.model.opt.timestep)
        for _ in range(20):
            bridge.step(firmware)
        self.assertGreater(bridge.data.qpos[0], 0)


class DesktopTests(unittest.TestCase):
    def test_shared_catalogue_returns_to_the_local_component(self):
        import tkinter as tk

        from app import Library

        with tempfile.TemporaryDirectory() as folder:
            store = Workspace(Path(folder) / "library.sqlite")
            root = tk.Tk()
            try:
                ui = Library(root, store)
                ui.search.set("uno")
                # The catalogue opens as a tab; no server needed for this test.
                with patch("catalogue_window.CatalogueClient.parts", return_value=[]):
                    ui.open_catalogue()
                    panel = ui.catalogue
                    self.assertEqual(ui.tabs.select(), str(panel))
                    self.assertIn("hc-sr04", panel.local_ids)
                    self.assertNotIn("tt-motor", panel.local_ids)
                    panel.open_local("hc-sr04")
                    ui.open_catalogue()  # opening again reuses the same tab
                    self.assertEqual(ui.tabs.select(), str(panel))
                    self.assertEqual(sum(ui.tabs.tab(t, "text") == "Shared catalogue" for t in ui.tabs.tabs()), 1)
                ui.show_library()
                self.assertEqual(ui.tabs.select(), str(ui.library))
                self.assertEqual(ui.part_id, "hc-sr04")
                self.assertEqual(ui.search.get(), "")
                self.assertEqual(store.picks(), {})
            finally:
                root.destroy()
                store.db.close()

    def test_assembly_actions_and_simulation_list_stay_in_sync(self):
        import tkinter as tk
        from tkinter import ttk
        from app import Library

        def buttons(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button):
                    yield child
                yield from buttons(child)

        with tempfile.TemporaryDirectory() as folder:
            store = Workspace(Path(folder) / "assembly.sqlite")
            root = tk.Tk()
            try:
                ui = Library(root, store)
                for part in ("uno-r3", "hc-sr04"):
                    ui.show_library(part)
                    next(b for b in buttons(ui.detail) if b["text"] == "Add to cart").invoke()
                    self.assertEqual(ui.tabs.select(), str(ui.library))
                self.assertEqual(store.picks(), {})
                self.assertEqual(set(store.cart()), {"uno-r3", "hc-sr04"})
                ui.tabs.select(ui.simulation)
                for part in ("uno-r3", "hc-sr04"):
                    next(b for b in buttons(ui.simulation.cart_items) if b["text"] == "Add to simulation").invoke()
                    self.assertIn(part, store.picks().values())
                rows = ui.simulation.summary.get().splitlines()
                self.assertEqual(len(rows), 2)
                self.assertTrue(any("Arduino Uno R3" in row for row in rows))
                ui.show_library("hc-sr04")
                configure = next(b for b in buttons(ui.detail) if b["text"] == "Configure in simulation")
                self.assertEqual([b["text"] for b in configure.master.pack_slaves()],
                                 ["Remove from cart", "Configure in simulation", "Remove from assembly"])
                next(b for b in configure.master.pack_slaves() if b["text"] == "Remove from assembly").invoke()
                self.assertNotIn("HC-SR04", ui.simulation.summary.get())
                self.assertIn("Arduino Uno R3", ui.simulation.summary.get())
                self.assertIn("Remove from cart", [b["text"] for b in buttons(ui.detail)])
            finally:
                root.destroy()
                store.db.close()

    def test_normal_upload_export_flow(self):
        import tkinter as tk

        from app import Library

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            store = Workspace(path / "db")
            root = tk.Tk()
            try:
                ui = Library(root, store)
                root.update()
                ui.export()
                ui.toggle_selection()
                ui.inspect("hc-sr04")
                ui.toggle_selection()
                ui.export()
                self.assertEqual(ui.tabs.select(), str(ui.library))
                self.assertEqual(ui.part_id, "uno-r3")
                firmware = path / "upload.hex"
                firmware.write_bytes(FIXTURE)
                with patch(
                    "app.filedialog.askopenfilename", return_value=str(firmware)
                ):
                    ui.attach("firmware")
                ui.binding_fields["actuator"].set("probe_target")
                bundle = path / "demo.zip"
                with patch(
                    "app.filedialog.asksaveasfilename", return_value=str(bundle)
                ):
                    ui.export()
                self.assertEqual(read_bundle(bundle)[1]["board", "firmware"], FIXTURE)
            finally:
                root.destroy()
                store.db.close()


if __name__ == "__main__":
    unittest.main()
