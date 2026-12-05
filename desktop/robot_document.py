"""Editable project copy of an imported MJCF, URDF or triangle mesh."""

import math
import shutil
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SAMPLE = (
    Path(__file__).resolve().parent
    / "examples"
    / "TurtleBot3"
    / "scene_turtlebot3_burger.xml"
)
SAMPLE_KEY = "builtin:TurtleBot3"


def numbers(values):
    return " ".join(f"{v:.9g}" for v in values)


class RobotScene:
    def __init__(self, source, folder):
        self.source = source
        self.folder = folder
        self.path = folder / "scene.xml"

    def add_to_zip(self, archive):
        archive.write(self.path, "scene.xml")
        for file in sorted((self.folder / "assets").glob("*")):
            archive.write(file, file.relative_to(self.folder).as_posix())
        license_file = self.source.parent / "LICENSE"
        if license_file.is_file():
            archive.write(license_file, "licenses/robot/LICENSE")


class RobotDocument(RobotScene):
    def __init__(self, source):
        import mujoco

        self.temp = tempfile.TemporaryDirectory(prefix="pid-robot-")
        super().__init__(Path(source).resolve(), Path(self.temp.name))
        self.title = (
            "TurtleBot3 Burger"
            if self.source.name == SAMPLE.name
            else self.source.stem.replace("_", " ")
        )
        try:
            suffix = self.source.suffix.lower()
            if suffix in (".obj", ".stl"):
                root = ET.fromstring(
                    '<mujoco model="Mesh"><worldbody><light pos="1 -1 3"/><body name="chassis"><geom type="mesh" mesh="shape"/></body></worldbody><asset/></mujoco>'
                )
                name = self.copy_asset(self.source, 0)
                ET.SubElement(root.find("asset"), "mesh", name="shape", file=name)
            else:
                spec = mujoco.MjSpec.from_file(str(self.source))
                # Keep fixed URDF links addressable as mounting points in the editor.
                spec.compiler.fusestatic = False
                root = ET.fromstring(spec.to_xml())
                paths = [
                    Path(p).resolve()
                    for p in mujoco.mju_getXMLDependencies(str(self.source))
                ]
                compiler = root.find("compiler")
                dirs = dict(compiler.attrib) if compiler is not None else {}
                copied = {}
                for element in root.findall("asset/*"):
                    for attr, filename in list(element.attrib.items()):
                        if not attr.startswith("file"):
                            continue
                        directory = dirs.get(
                            "texturedir" if element.tag == "texture" else "meshdir",
                            dirs.get("assetdir", ""),
                        )
                        original = (self.source.parent / directory / filename).resolve()
                        if not original.is_file():
                            matches = [
                                p for p in paths if p.name == Path(filename).name
                            ]
                            if len(matches) != 1:
                                raise ValueError(
                                    f"Cannot resolve asset {filename} relative to the imported robot."
                                )
                            original = matches[0]
                        if original not in copied:
                            copied[original] = self.copy_asset(original, len(copied))
                        element.set(attr, copied[original])
                if compiler is not None:
                    for key in ("meshdir", "texturedir", "assetdir", "strippath"):
                        compiler.attrib.pop(key, None)
            names = {b.get("name") for b in root.iter("body")}
            for i, body in enumerate(root.iter("body")):
                if not body.get("name"):
                    name = f"link_{i}"
                    while name in names:
                        name += "_"
                    names.add(name)
                    body.set("name", name)
            self.base = ET.tostring(root, encoding="utf-8")
            self.bodies = [b.get("name") for b in root.iter("body")]
            self.mounts = {}
            self.write({}, "front_range", None)
        except BaseException:
            self.temp.cleanup()
            raise

    def copy_asset(self, path, index):
        target = self.folder / "assets" / f"{index}_{path.name}"
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(path, target)
        return target.relative_to(self.folder).as_posix()

    def write(self, mounts, site_name, sensor_xml):
        import mujoco

        root = ET.fromstring(self.base)
        bodies = {b.get("name"): b for b in root.iter("body")}
        for kind, pose in mounts.items():
            if kind == "target":
                target = ET.SubElement(
                    root.find("worldbody"),
                    "body",
                    name="pid_echo_target",
                    mocap="true",
                    pos=numbers(pose["world"]),
                )
                ET.SubElement(
                    target,
                    "geom",
                    type="sphere",
                    size=".04",
                    rgba=".96 .49 .18 1",
                    contype="0",
                    conaffinity="0",
                )
                continue
            parent = bodies.get(pose["body"])
            if parent is None:
                raise ValueError("Choose a robot body for the mount.")
            xyz = [float(x) for x in pose["xyz"]]
            yaw, pitch = map(math.radians, pose["angles"])
            if not all(map(math.isfinite, [*xyz, yaw, pitch])):
                raise ValueError("Enter finite mount coordinates and angles.")
            forward = [
                math.cos(pitch) * math.cos(yaw),
                math.cos(pitch) * math.sin(yaw),
                math.sin(pitch),
            ]
            if kind == "camera":
                # MuJoCo cameras look down local -Z. X is the horizontal image axis.
                right = [math.sin(yaw), -math.cos(yaw), 0]
                up = [
                    -math.sin(pitch) * math.cos(yaw),
                    -math.sin(pitch) * math.sin(yaw),
                    math.cos(pitch),
                ]
                ET.SubElement(
                    parent,
                    "camera",
                    name="pid_inspection",
                    pos=numbers(xyz),
                    xyaxes=numbers(right + up),
                    fovy="55",
                )
            elif kind == "sensor":
                if sensor_xml is None:
                    continue
                frame = ET.SubElement(
                    parent, "frame", pos=numbers(xyz), zaxis=numbers(forward)
                )
                ET.SubElement(
                    frame,
                    "site",
                    name=site_name,
                    type="sphere",
                    size="0.003",
                    rgba="0.47 1 0.69 1",
                )
                ET.SubElement(
                    frame,
                    "site",
                    type="capsule",
                    fromto="0 0 0 0 0 .045",
                    size=".001",
                    rgba=".60 .93 .42 .8",
                )
                for x in (-0.011, 0.011):
                    ET.SubElement(
                        frame,
                        "geom",
                        type="cylinder",
                        pos=numbers([x, 0, -0.004]),
                        size="0.008 0.004",
                        mass="0",
                        contype="0",
                        conaffinity="0",
                        rgba="0.55 0.73 0.67 1",
                    )
                sensors = ET.fromstring(sensor_xml).find("sensor")
                sensors.find("rangefinder").set("site", site_name)
                root.append(sensors)
        tmp = self.folder / "draft.xml"
        tree = ET.ElementTree(root)
        ET.indent(tree)
        tree.write(tmp, encoding="utf-8")
        mujoco.MjModel.from_xml_path(str(tmp))  # Verify before committing a mount edit.
        tmp.replace(self.path)
        self.mounts = dict(mounts)

    def snapshot(self, folder):
        """Keep the assembled scene available while a firmware test runs."""
        return RobotScene(self.source, shutil.copytree(self.folder, folder))

    def save_scene(self, destination):
        from os import replace

        with tempfile.NamedTemporaryFile(
            dir=Path(destination).parent, delete=False
        ) as file:
            tmp = Path(file.name)
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
                self.add_to_zip(archive)
            replace(tmp, destination)
        finally:
            tmp.unlink(missing_ok=True)

    def close(self):
        self.temp.cleanup()
