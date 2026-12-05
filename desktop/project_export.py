"""Build a normal MJCF scene and add the executable peripheral models."""

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent


def sensor_mount(parent, name, pos, quat):
    frame = ET.SubElement(parent, "frame", pos=pos, quat=quat)
    # Visual-only transducers. The site is at the forward face of the board.
    ET.SubElement(frame, "site", name=name, size="0.002", rgba="0.2 0.9 0.7 1")
    for x in ("-0.012", "0.012"):
        ET.SubElement(
            frame,
            "geom",
            type="cylinder",
            size="0.008 0.005",
            pos=f"{x} 0 -0.005",
            mass="0",
            contype="0",
            conaffinity="0",
            rgba="0.73 0.8 0.8 1",
        )
    ET.SubElement(
        frame,
        "geom",
        type="box",
        size="0.0225 0.01 0.001",
        pos="0 0 -0.011",
        mass="0",
        contype="0",
        conaffinity="0",
        rgba="0.03 0.35 0.4 1",
    )


def add_project(bundle, manifest, fragment, target, *, include_runner=True, robot=None):
    if robot is not None:
        robot.add_to_zip(bundle)
    else:
        bindings = manifest["bindings"]
        if target == "so101":
            robot = ROOT / "robots" / "so101"
            scene = ET.parse(robot / "so101.xml").getroot()
            if bindings["actuator"] not in {
                a.get("name") for a in scene.find("actuator")
            }:
                raise ValueError(
                    "Choose an SO-101 actuator such as gripper, shoulder_pan or wrist_roll."
                )
            if scene.find(f".//site[@name='{bindings['site']}']") is not None:
                raise ValueError(
                    "Choose a new name for the HC-SR04 site on the gripper."
                )
            environment = ET.parse(robot / "scene.xml").getroot()
            for section in ("visual", "asset", "worldbody"):
                scene.find(section).extend(list(environment.find(section)))
            sensor_mount(
                scene.find(".//body[@name='gripper']"),
                bindings["site"],
                "0.015 0 -0.115",
                "0 1 0 0",
            )
            target_pos = "0.9182345 -0.000908 0.249352"
            for mesh in sorted((robot / "assets").glob("*.stl")):
                bundle.write(mesh, f"assets/{mesh.name}")
            for file in ("README.md", "LICENSE"):
                bundle.write(robot / file, f"licenses/so101/{file}")
        else:
            scene = ET.parse(ROOT / "examples/bench.xml").getroot()
            scene.remove(scene.find("include"))
            world = scene.find("worldbody")
            world.remove(world.find("geom"))
            probe = world.find("body")
            probe.remove(probe.find("site"))
            sensor_mount(probe, bindings["site"], "0 0 0.03", "1 0 0 0")
            scene.find("actuator/position").set("name", bindings["actuator"])
            target_pos = "0 0 0.54"
        scene.set(
            "model",
            "PID Payloads | SO-101"
            if target == "so101"
            else "PID Payloads | Sensor bench",
        )
        target_body = ET.SubElement(
            scene.find("worldbody"),
            "body",
            name="pid_echo_target",
            mocap="true",
            pos=target_pos,
        )
        ET.SubElement(
            target_body,
            "geom",
            type="sphere" if target == "so101" else "box",
            size="0.04" if target == "so101" else "0.15 0.15 0.04",
            rgba="0.95 0.35 0.1 1",
            contype="0",
            conaffinity="0",
        )
        scene.append(ET.fromstring(fragment).find("sensor"))
        ET.indent(scene)
        bundle.writestr("scene.xml", ET.tostring(scene, encoding="utf-8"))
    bundle.writestr("pid_range.xml", fragment)
    bundle.write(ROOT / "bridge.py", "bridge.py")
    for path in sorted((ROOT / "runtime").rglob("*")):
        if (
            not path.is_file()
            or "__pycache__" in path.parts
            or path.suffix in {".ts", ".pyc"}
        ):
            continue
        if path.name in ("run_sim.py", "Run simulation.cmd", "START HERE.md"):
            member = path.name
        else:
            member = path.relative_to(ROOT).as_posix()
        bundle.write(path, member)
    packaged = ROOT / "bin" / "MuJoCo Runner.exe"
    if include_runner and packaged.is_file():
        bundle.write(packaged, "MuJoCo Runner.exe", compress_type=zipfile.ZIP_STORED)
