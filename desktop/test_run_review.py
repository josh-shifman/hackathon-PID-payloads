"""Integration checks for recording the selected assembly, persistence and the MCP boundary."""

import asyncio
import importlib.util
import json
import shutil
import tempfile
import threading
import time
import tkinter as tk
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import alloy_mcp
from app import Library
from core import Workspace
from review_pane import RunReviewPane
from review_run import CHECKS, assembly, export_mcap, limits_for, measure
from robot_document import SAMPLE
from theme import setup


class ReviewTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("mujoco") and shutil.which("node") and importlib.util.find_spec("mcap"),
                         "requires MuJoCo, Node and MCAP")
    def test_bundled_bench_without_viewport(self):
        import mujoco
        from mcap.reader import make_reader
        with ExitStack() as stack:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="Sensor bench ")))
            store = Workspace(folder/"workspace.sqlite3")
            stack.callback(store.db.close)
            store.load_example("bench")
            store.export(folder/"bench.zip", include_runner=False)
            with zipfile.ZipFile(folder/"bench.zip") as archive:
                archive.extractall(folder)
            model = mujoco.MjModel.from_xml_path(str(folder/"scene.xml"))
            sim = SimpleNamespace(model=model, doc=None, title=SimpleNamespace(get=lambda: "bench"), scene=None)
            config, manifest, assets, _ = assembly(sim, store)
            snapshot = folder/"bench.mjb"
            mujoco.mj_saveModel(model, str(snapshot))
            run = measure(snapshot, config, manifest, assets, limits_for(config["checks"], {}), threading.Event(), lambda _: None)
            self.assertEqual(run["checks"]["latency"]["value"], 44)
            self.assertEqual(alloy_mcp.evidence(run)["selected_sensor"]["name"], "HC-SR04")
            export_mcap(run, folder/"bench.mcap")
            with (folder/"bench.mcap").open("rb") as recording:
                self.assertEqual(sum(1 for _ in make_reader(recording).iter_messages(topics=["/pid/samples"])), 600)

    def test_measurements_layout_at_windows_display_scales(self):
        config = {"robot": "TurtleBot3 Burger", "sensors": [], "cameras": [], "firmware_sha256": None,
                  "checks": ["warnings", "travel"], "target": False, "bound": None}
        results = {key: {"label": CHECKS[key].label, "op": CHECKS[key].direction, "unit": CHECKS[key].unit,
                         "limit": CHECKS[key].default, "value": value, "passed": True}
                   for key, value in zip(config["checks"], (0, .00010066))}
        run = {"id": "layout", "assembly": config, "events": [], "checks": results,
               "samples": [{"time_s": .002, "travel_m": .00010066}, {"time_s": .004, "travel_m": .00009}]}
        for dpi in (96, 144, 192):
            with self.subTest(dpi=dpi), ExitStack() as stack:
                root = tk.Tk()
                stack.callback(root.destroy)
                root.tk.call("tk", "scaling", dpi / 72)
                setup(root)
                store = Workspace(Path(":memory:"))
                stack.callback(store.db.close)
                pane = RunReviewPane(root, SimpleNamespace(store=store, simulation=None))
                pane.pack(fill="both", expand=True)
                with patch("review_pane.assembly", return_value=(config, {}, {}, "layout")):
                    pane.activate()
                store.db.execute("INSERT INTO review_runs VALUES (?,?,?,?)", ("layout", config["robot"], 0, json.dumps(run)))
                pane.reload_history("layout")
                for geometry in ("970x440", "1440x760"):
                    root.geometry(geometry)
                    root.update()
                    for parent in (pane.setup, pane.requirements):
                        for widget in parent.winfo_children():
                            if isinstance(widget, tk.Label):
                                self.assertLessEqual(widget.winfo_reqwidth(), widget.winfo_width())
                                self.assertLessEqual(widget.winfo_reqheight(), widget.winfo_height())
                    self.assertGreaterEqual(pane.run_button.winfo_width(), pane.run_button.winfo_reqwidth())
                    for item in pane.scores.get_children():
                        self.assertGreater(pane.scores.bbox(item)[3], pane.table_font.metrics("linespace"))
                        for col, value in zip(pane.scores["columns"], pane.scores.item(item, "values")):
                            self.assertGreater(pane.scores.column(col, "width"), pane.table_font.measure(value))
                    self.assertTrue(pane.plot.find_all())
                    for item in pane.plot.find_all():
                        if pane.plot.type(item) == "text":
                            x, y, right, bottom = pane.plot.bbox(item)
                            self.assertGreaterEqual(min(x, y), 0)
                            self.assertLessEqual(right, pane.plot.winfo_width())
                            self.assertLessEqual(bottom, pane.plot.winfo_height())
                    view = pane.export_button.master.master
                    view.yview_moveto(1)
                    root.update()
                    self.assertLessEqual(pane.export_button.winfo_rooty() + pane.export_button.winfo_height(),
                                         view.winfo_rooty() + view.winfo_height())

    @unittest.skipUnless(importlib.util.find_spec("mujoco"), "requires MuJoCo")
    def test_imported_sensor_and_camera_without_firmware(self):
        import mujoco
        with ExitStack() as stack:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            store = Workspace(folder/"db")
            stack.callback(store.db.close)
            model = mujoco.MjModel.from_xml_string("""<mujoco><worldbody>
              <camera name="inspection" pos="0 0 1"/><site name="ray"/>
              <body name="target" mocap="true" pos="0 0 .5"><geom type="sphere" size=".04"/></body></worldbody>
              <sensor><rangefinder name="distance" site="ray"/><accelerometer name="imu" site="ray"/></sensor></mujoco>""")
            sim = SimpleNamespace(model=model, doc=None, title=SimpleNamespace(get=lambda:"probe"), scene="probe.xml")
            config, manifest, assets, _ = assembly(sim, store)
            self.assertEqual(set(config["checks"]), {"warnings", "finite", "returns", "contrast"})
            snapshot = folder/"probe.mjb"
            mujoco.mj_saveModel(model, str(snapshot))
            cancelled = threading.Event()
            limits = limits_for(config["checks"], {})
            run = measure(snapshot, config, manifest, assets, limits, cancelled, lambda _: None)
            self.assertEqual(run["checks"]["returns"]["value"], 100)
            self.assertAlmostEqual(run["samples"][0]["range_cm"], 46)
            self.assertIn("camera_contrast_pct", run["samples"][-1])
            evidence = alloy_mcp.evidence(run)
            self.assertIsNone(evidence["selected_sensor"])
            distance, imu, camera = evidence["sensor_channels"]
            self.assertEqual((distance["name"], distance["unit"]), ("distance", "cm"))
            self.assertAlmostEqual(distance["readings"][0]["value"], 46)
            self.assertNotIn("target_cm", distance["readings"][0])
            self.assertEqual((imu["name"], imu["type"], imu["unit"]), ("imu", "accelerometer", "m/s²"))
            self.assertEqual(len(imu["readings"][0]["value"]), 3)
            self.assertEqual(camera["readings"], [{"time_s": run["samples"][-1]["time_s"],
                                                   "value": run["samples"][-1]["camera_contrast_pct"]}])
            partial = measure(snapshot, config, manifest, assets, limits, cancelled, lambda _: cancelled.set())
            self.assertEqual(partial["status"], "cancelled")
            self.assertEqual(partial["checks"], {})
            self.assertGreater(len(partial["samples"]), 0)
            pending = alloy_mcp.evidence(partial)
            self.assertEqual(set(pending["checks"]), set(limits))
            self.assertNotIn("passed", pending["checks"]["contrast"])
            self.assertEqual(pending["sensor_channels"][-1]["readings"], [])

            # Older runs saved ray and camera aggregates, but no raw IMU components.
            del run["sensor_channels"], run["test_plan"], config["sensor_types"]
            archived = alloy_mcp.evidence(run)
            self.assertAlmostEqual(archived["sensor_channels"][0]["readings"][0]["value"], 46)
            self.assertEqual(archived["sensor_channels"][1]["readings"], [])
            self.assertEqual(archived["sensor_channels"][2]["readings"], camera["readings"])
            self.assertEqual(archived["checks"], evidence["checks"])

    @unittest.skipUnless(importlib.util.find_spec("mujoco"), "requires MuJoCo")
    def test_multiple_rays_preserve_individual_hits_and_misses(self):
        import mujoco
        with ExitStack() as stack:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            store = Workspace(folder/"db")
            stack.callback(store.db.close)
            store.select("hc-sr04")
            model = mujoco.MjModel.from_xml_string("""<mujoco><worldbody>
              <site name="a"/><site name="b" pos="1 0 0"/>
              <body mocap="true" pos="0 0 .5"><geom type="sphere" size=".04"/></body></worldbody>
              <sensor><rangefinder name="front" site="a"/><rangefinder name="side" site="b"/></sensor></mujoco>""")
            sim = SimpleNamespace(model=model, doc=None, title=SimpleNamespace(get=lambda: "two rays"), scene="probe.xml")
            config, manifest, assets, _ = assembly(sim, store)
            snapshot = folder/"probe.mjb"
            mujoco.mj_saveModel(model, str(snapshot))
            limits = limits_for(config["checks"], {"returns": 60})
            run = measure(snapshot, config, manifest, assets, limits, threading.Event(), lambda _: None)
            evidence = alloy_mcp.evidence(run)
            self.assertIsNone(evidence["selected_sensor"]["model_sensor"])
            self.assertEqual(evidence["checks"]["returns"]["value"], 50)
            self.assertFalse(evidence["checks"]["returns"]["passed"])
            front, side = evidence["sensor_channels"]
            self.assertAlmostEqual(front["readings"][0]["value"], 46)
            self.assertTrue(side["readings"])
            self.assertTrue(all(r["value"] is None for r in side["readings"]))

    def test_thresholds_and_endpoint(self):
        for value in ("NaN", "-1", "inf", "unknown", "101"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                limits_for(["near"], {"near": value})
        with self.assertRaises(ValueError):
            limits_for(["far_min", "far_max"], {"far_min": 80, "far_max": 30})
        self.assertEqual(alloy_mcp.endpoint("https://aus.usealloy.ai/"), alloy_mcp.DEFAULT_ENDPOINT)
        for address in ("http://example.org", "https://a:b@example.org", "https://example.org/mcp?token=x"):
            with self.assertRaises(ValueError):
                alloy_mcp.endpoint(address)

    @unittest.skipUnless(importlib.util.find_spec("mujoco") and shutil.which("node"), "requires MuJoCo and Node")
    def test_bench_run_survives_switch_and_reopen(self):
        with ExitStack() as stack:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            store = Workspace(folder / "workspace.sqlite")
            stack.callback(store.db.close)
            store.load_example("bench")
            root = tk.Tk()
            stack.callback(root.destroy)
            ui = Library(root, store)
            root.update()
            ui.simulation.run_preset()
            review = ui.run_review
            ui.tabs.select(review)
            root.update()
            self.assertEqual(ui.tabs.index(review), ui.tabs.index(ui.editor)+1)
            self.assertIn("latency", review.fields)
            review.fields["latency"].set("50")
            review.fields["error"].set("1.25")
            review.start()
            self.assertTrue(review.running, review.notice.get())
            # Replacing the robot during a run must leave the original snapshot and labels intact.
            self.assertTrue(ui.simulation.import_robot(SAMPLE))
            review.activate()
            self.assertNotIn("latency", review.fields)
            self.assertNotIn("returns", review.fields)
            deadline = time.monotonic()+25
            while review.running and time.monotonic() < deadline:
                root.update()
                time.sleep(.01)
            run = review.selected_run
            self.assertIsNotNone(run, review.notice.get())
            self.assertEqual(len(run["samples"]), 600)
            self.assertEqual(run["checks"]["latency"]["value"], 44)
            self.assertTrue(run["checks"]["latency"]["passed"])
            self.assertEqual(run["checks"]["latency"]["limit"], 50)
            self.assertAlmostEqual(run["checks"]["far_min"]["value"], 62.76, places=2)
            self.assertEqual([event["target_cm"] for event in run["events"]], [47,10,47])
            self.assertAlmostEqual(run["samples"][200]["range_cm"], 10)
            tool = SimpleNamespace(name="alloy_request", inputSchema={"properties":{"prompt":{"type":"string"}},
                                                                        "required":["prompt"]})
            request = alloy_mcp.arguments(tool, run, "")
            excerpt = json.loads(request["prompt"].split("\n", 1)[1])
            self.assertEqual(excerpt["run_id"], run["id"])
            self.assertIn(run["samples"][221], excerpt["sample_excerpt"])
            self.assertEqual(excerpt["robot"], run["assembly"]["robot"])
            self.assertEqual(excerpt["selected_sensor"]["name"], "HC-SR04")
            channel = next(s for s in excerpt["sensor_channels"] if s["name"] == excerpt["selected_sensor"]["model_sensor"])
            self.assertIn("1.25 cm", channel["expected"])
            for reading in channel["readings"]:
                self.assertAlmostEqual(reading["target_cm"], reading["value"])
            self.assertEqual({r["target_cm"] for r in channel["readings"]}, {10, 47})
            self.assertEqual(excerpt["checks"]["latency"]["signals"], ["target_cm", "pwm_pct"])
            self.assertTrue(all(check["purpose"] for check in excerpt["checks"].values()))
            review.preview_toggle.invoke()
            preview = review.preview.get("1.0", "end")
            self.assertIn("HC-SR04", preview)
            self.assertIn("Expected ≤ 50 ms", preview)
            self.assertIn("target 10 cm", preview)

            if importlib.util.find_spec("mcap"):
                from mcap.reader import make_reader
                recording = folder / "bench.mcap"
                export_mcap(run, recording)
                with recording.open("rb") as stream:
                    reader = make_reader(stream)
                    data = [json.loads(msg.data) for _,_,msg in reader.iter_messages(topics=["/pid/samples"])]
                    self.assertEqual(data, run["samples"])
                    metadata = next(reader.iter_metadata()).metadata
                    self.assertEqual(metadata["run_id"], run["id"])
                    self.assertEqual(json.loads(metadata["selected_sensor"]), excerpt["selected_sensor"])
                    samples = [json.loads(msg.data) for _,_,msg in reader.iter_messages(topics=["/pid/sensor_readings"])]
                    self.assertTrue(any(s.get("target_cm") == 10 and abs(s["components"][0] - 10) < 1e-6 for s in samples))
            second = tk.Toplevel(root)
            reopened = Library(second, store)
            self.assertEqual(reopened.run_review.selected_run["id"], run["id"])
            ui.simulation.forget_document()
            store.load_example("bench")
            for key, value in store.bindings().items():
                ui.binding_fields[key].set(value)
            ui.simulation.run_preset()
            review.activate()
            self.assertEqual(float(review.fields["latency"].get()), 50)

    @unittest.skipUnless(importlib.util.find_spec("mcp") and importlib.util.find_spec("keyring"),
                         "requires desktop Alloy dependencies")
    def test_http_discovery_and_run_scoped_tool_call(self):
        import socket
        import uvicorn
        from mcp.server.fastmcp import FastMCP

        server = FastMCP("run review fixture", stateless_http=True, json_response=True)
        received = []

        @server.tool()
        def alloy_request(prompt: str) -> str:
            received.append(prompt)
            return "Fixture feedback for the selected run"

        run = {"id": "bench-abc", "assembly":{"robot":"bench","firmware_sha256":None},
               "scene_sha256":"scene", "timestep_s":.002, "checks":{}, "events":[], "samples":[{"time_s":.002}]}
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
            host = uvicorn.Server(uvicorn.Config(server.streamable_http_app(), log_level="error"))
            thread = threading.Thread(target=host.run, kwargs={"sockets":[sock]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic()+8
                while not host.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue(host.started)
                with patch("keyring.get_password", return_value=None):
                    capabilities = asyncio.run(alloy_mcp.connect(url))
                    self.assertIn("alloy_request", capabilities["tools"])
                    reply = asyncio.run(alloy_mcp.request_feedback(url, "alloy_request", run, ""))
                self.assertIn("Fixture feedback", reply)
                self.assertEqual(json.loads(received[0].split("\n", 1)[1])["run_id"], "bench-abc")
            finally:
                host.should_exit = True
                thread.join(10)

    @unittest.skipUnless(importlib.util.find_spec("mcp") and importlib.util.find_spec("keyring"),
                         "requires desktop Alloy dependencies")
    def test_browser_callback_and_oauth_token_reuse(self):
        import httpx
        import socket
        origin = "https://alloy.example"
        endpoint = origin + "/mcp"
        credentials = {}
        logins = []
        def respond(request):
            path = request.url.path
            if path.startswith("/.well-known/oauth-protected-resource"):
                result = {"resource":endpoint, "authorization_servers":[origin]}
            elif path.startswith("/.well-known/"):
                result = {"issuer":origin, "authorization_endpoint":origin+"/authorize", "token_endpoint":origin+"/token",
                          "registration_endpoint":origin+"/register", "response_types_supported":["code"],
                          "code_challenge_methods_supported":["S256"]}
            elif path == "/register":
                result = dict(json.loads(request.content), client_id="test-client")
                return httpx.Response(201, json=result)
            elif path == "/token":
                form = parse_qs(request.content.decode())
                self.assertEqual(form["code"], ["fixture-code"])
                self.assertIn("code_verifier", form)
                result = {"access_token":"fixture-token", "token_type":"Bearer", "expires_in":3600}
            elif request.headers.get("authorization") != "Bearer fixture-token":
                return httpx.Response(401, headers={"WWW-Authenticate":
                    'Bearer resource_metadata="https://alloy.example/.well-known/oauth-protected-resource/mcp"'})
            else:
                message = json.loads(request.content)
                if message["method"] == "notifications/initialized":
                    return httpx.Response(202)
                if message["method"] == "initialize":
                    response = {"protocolVersion":message["params"]["protocolVersion"], "capabilities":{"tools":{}},
                                "serverInfo":{"name":"test-alloy", "version":"1"}}
                else:
                    response = {"tools":[]}
                result = {"jsonrpc":"2.0", "id":message["id"], "result":response}
            return httpx.Response(200, json=result)

        def browser(url):
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["code_challenge_method"], ["S256"])
            logins.append(True)
            callback = query["redirect_uri"][0] + "?" + urlencode({"state":query["state"][0], "code":"fixture-code"})
            with urlopen(callback, timeout=3) as response:
                return response.status == 200

        async_client = httpx.AsyncClient
        def client_factory(**options):
            return async_client(transport=httpx.MockTransport(respond), **options)
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            callback_url = f"http://127.0.0.1:{available.getsockname()[1]}/callback"
        with (patch("httpx.AsyncClient", side_effect=client_factory),
              patch("alloy_mcp.CALLBACK", callback_url),
              patch("webbrowser.open", side_effect=browser),
              patch("keyring.get_password", side_effect=lambda svc, key: credentials.get((svc,key))),
              patch("keyring.set_password", side_effect=lambda svc, key, val: credentials.update({(svc,key):val}))):
            self.assertEqual(asyncio.run(alloy_mcp.connect(endpoint))["total"], 0)
            self.assertEqual(asyncio.run(alloy_mcp.connect(endpoint))["total"], 0)
        self.assertEqual(len(logins), 1)
