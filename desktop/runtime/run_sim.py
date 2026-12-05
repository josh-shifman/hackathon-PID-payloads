"""Run a component project against MuJoCo, using real AVR instructions and GPIO."""

import argparse
import json
import math
import shutil
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path

from bridge import RobotBridge, read_project


class UnoRuntime:
    def __init__(self, project, manifest, assets):
        embedded = Path(getattr(sys, "_MEIPASS", project)) / "node.exe"
        node = str(embedded) if embedded.is_file() else shutil.which("node")
        if not node:
            raise RuntimeError(
                "Install Node.js LTS or use the packaged Windows runner."
            )
        self.worker = subprocess.Popen(
            [node, str(project / "runtime" / "mcu.cjs")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            self.request(
                {
                    "board": json.loads(assets["board", "model"]),
                    "bindings": manifest["bindings"],
                    "behavior": manifest["sensor_behavior"],
                    "hex": assets["board", "firmware"].decode("ascii"),
                }
            )
        except BaseException:
            self.close()
            raise

    def request(self, payload):
        self.worker.stdin.write(json.dumps(payload) + "\n")
        self.worker.stdin.flush()
        line = self.worker.stdout.readline()
        if not line:
            raise RuntimeError("The Uno emulator stopped. See its diagnostic above.")
        return json.loads(line)

    def advance(self, seconds, distance):
        self.last = self.request({"seconds": seconds, "distance": distance})
        return self.last["duty"]

    def close(self):
        self.worker.stdin.close()
        try:
            self.worker.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.worker.kill()
            self.worker.wait()
        self.worker.stdout.close()


def run(project, scene, seconds, headless):
    import mujoco.viewer

    manifest, assets = read_project(project)
    bridge = RobotBridge(scene, manifest, assets)
    runtime = UnoRuntime(project, manifest, assets)
    flags = []
    try:

        def keypress(key):
            if key in (ord("N"), ord("F")):
                flags.append(key)

        viewer = (
            nullcontext(None)
            if headless
            else mujoco.viewer.launch_passive(
                bridge.model, bridge.data, key_callback=keypress
            )
        )
        with viewer as window:
            start = time.monotonic()
            last_draw = 0.0
            while (seconds is None or bridge.data.time < seconds - 1e-10) and (
                window is None or window.is_running()
            ):
                if flags:
                    near = flags[-1] == ord("N")
                    flags.clear()
                    move_target(bridge, 0.10 if near else 0.47)
                bridge.physics_tick(runtime.advance)
                if window and time.monotonic() - last_draw >= 1 / 60:
                    window.sync()
                    last_draw = time.monotonic()
                if window:
                    delay = start + bridge.data.time - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
            print(
                json.dumps(
                    {
                        "time_s": float(bridge.data.time),
                        "range_m": bridge.distance(),
                        "actuator_control": float(bridge.data.ctrl[bridge.actuator]),
                        **runtime.last,
                    }
                )
            )
    finally:
        runtime.close()


def move_target(bridge, distance):
    # Each exported scene has a movable spherical target with 0.04 m radius.
    try:
        body_id = bridge.model.body("pid_echo_target").id
    except KeyError:
        return
    mocap = bridge.model.body_mocapid[body_id]
    if mocap < 0:
        return
    site = bridge.model.sensor_objid[bridge.range_id]
    axis = bridge.data.site_xmat[site].reshape(3, 3)[:, 2]
    bridge.data.mocap_pos[mocap] = bridge.data.site_xpos[site] + axis * (
        0.04 + distance
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent)
    parser.add_argument(
        "--scene",
        type=Path,
        help="Optional team scene with the configured site and actuator",
    )
    parser.add_argument("--headless", action="store_true")
    parser.add_argument(
        "--seconds", type=float, help="Stop after this many simulated seconds"
    )
    args = parser.parse_args()
    duration = (
        args.seconds if args.seconds is not None else (1.0 if args.headless else None)
    )
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        parser.error("--seconds must be positive and finite")
    project = args.project.resolve()
    run(project, args.scene or project / "scene.xml", duration, args.headless)


if __name__ == "__main__":
    main()
