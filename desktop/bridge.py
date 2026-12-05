"""Optional physics side of the bundle contract. The desktop app does not import MuJoCo."""

import argparse
import hashlib
import json
import math
import zipfile
from pathlib import Path
from typing import Protocol
from xml.etree import ElementTree as ET


class FirmwareRuntime(Protocol):
    """An MCU host, already loaded with the bundle's firmware."""

    def advance(self, seconds: float, echo_width_us: float | None) -> float:
        """Advance virtual time. On valid TRIG, schedule ECHO of supplied width.
        None means no echo. Return measured PWM duty in [0,1], held across steps.
        Preserve CPU cycles, pending pin edges and PWM timer state between calls.
        """


def read_bundle(path):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["schema_version"] != 1:
            raise ValueError("Unsupported bundle schema.")
        assets = {}
        for kind, component in manifest["components"].items():
            for role, entry in component["assets"].items():
                body = archive.read(entry["path"])
                if hashlib.sha256(body).hexdigest() != entry["sha256"]:
                    raise ValueError(f"{kind} {role} checksum mismatch.")
                assets[kind, role] = body
    return manifest, assets


def read_project(root):
    root = root.resolve()
    manifest = json.loads((root / "manifest.json").read_text("utf-8"))
    if manifest["schema_version"] != 1:
        raise ValueError("Unsupported project schema.")
    assets = {}
    for kind, component in manifest["components"].items():
        for role, entry in component["assets"].items():
            path = (root / entry["path"]).resolve()
            path.relative_to(root)
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() != entry["sha256"]:
                raise ValueError(f"{kind} {role} checksum mismatch.")
            assets[kind, role] = body
    return manifest, assets


class RobotBridge:
    def __init__(self, scene, manifest, assets):
        import mujoco

        self.mj = mujoco
        fragment = assets["sensor", "model"]
        name = ET.fromstring(fragment).find("sensor/rangefinder").attrib["name"]
        if Path(scene).suffix == ".mjb":
            self.model = mujoco.MjModel.from_binary_path(str(scene))
        else:
            self.model = mujoco.MjModel.from_xml_path(
                str(scene), assets={"pid_range.xml": fragment}
            )
        self.data = mujoco.MjData(self.model)
        self.range_id = self.model.sensor(name).id
        bindings = manifest["bindings"]
        site = self.model.site(bindings["site"])
        if (
            self.model.sensor_type[self.range_id] != mujoco.mjtSensor.mjSENS_RANGEFINDER
            or self.model.sensor_objid[self.range_id] != site.id
            or self.model.sensor_dim[self.range_id] != 1
        ):
            raise ValueError("Expected a scalar rangefinder on the configured site.")
        self.actuator = self.model.actuator(bindings["actuator"]).id
        if not self.model.actuator_ctrllimited[self.actuator]:
            raise ValueError(
                "Set a finite ctrlrange on the target actuator for PWM mapping."
            )
        self.behavior = manifest["sensor_behavior"]
        self.mj.mj_forward(self.model, self.data)

    def distance(self):
        return float(self.data.sensordata[self.model.sensor_adr[self.range_id]])

    def step(self, firmware: FirmwareRuntime):
        def pulse_control(seconds, distance):
            behavior = self.behavior
            width = None
            if behavior["min_m"] <= distance <= behavior["max_m"]:
                width = distance * 100 * behavior["echo_us_per_cm"]
            return firmware.advance(seconds, width)

        self.physics_tick(pulse_control)

    def physics_tick(self, control):
        self.mj.mj_forward(self.model, self.data)
        duty = control(float(self.model.opt.timestep), self.distance())
        if not math.isfinite(duty) or not 0 <= duty <= 1:
            raise ValueError("Firmware adapter returned an invalid PWM duty.")
        low, high = self.model.actuator_ctrlrange[self.actuator]
        self.data.ctrl[self.actuator] = low + duty * (high - low)
        self.mj.mj_step(self.model, self.data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Check a bundle against a robot MJCF scene."
    )
    parser.add_argument("bundle", type=Path)
    parser.add_argument("scene", type=Path)
    args = parser.parse_args()
    config, files = read_bundle(args.bundle)
    bridge = RobotBridge(args.scene, config, files)
    print(f"Scene compiled. Initial sensor reading: {bridge.distance():.4f} m")
    print(
        "Firmware image verified by checksum. Run the exported project to execute the firmware."
    )
