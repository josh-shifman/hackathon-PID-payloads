"""Check that an uploaded model actually works in MuJoCo, and build inspector scenes.

A part's model can be:
- a full MJCF model (bodies, geoms, sensors...)        → must compile, and mount on a moving robot
- a sensor/actuator fragment that names robot sites     → compiled on a test robot with those sites
  (e.g. the desktop app's HC-SR04: <mujoco><sensor><rangefinder site="..."/></sensor></mujoco>)
- a board profile (.json), e.g. the Arduino Uno         → must be valid JSON describing the board
"""

import json
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

# A small moving robot with one mount point. Real users attach parts to their own robot
# the same way (mujoco.MjSpec.attach), so a part that mounts here will mount there.
TEST_ROBOT = """
<mujoco model="test-robot">
  <compiler angle="radian"/>
  <worldbody>
    <geom name="floor" type="plane" size="2 2 0.05" rgba="0.92 0.93 0.9 1"/>
    <geom name="test_wall" type="box" pos="0.6 0 0.15" size="0.01 0.6 0.15" rgba="0.75 0.8 0.78 0.6"/>
    <body name="robot" pos="0 0 0.08">
      <freejoint name="robot_free"/>
      <geom name="robot_base" type="box" size="0.06 0.05 0.015" mass="0.3" rgba="0.75 0.78 0.8 1"/>
      <site name="mount" pos="0.06 0 0.02"/>
    </body>
  </worldbody>
</mujoco>
"""


class ModelError(ValueError):
    pass


def _fragment_sites(xml: str) -> list[str] | None:
    """If the XML is a sensor/actuator fragment (no worldbody), the robot sites it needs."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ModelError(f"Not valid XML: {exc}") from exc
    if root.tag != "mujoco":
        raise ModelError("A MuJoCo model must start with <mujoco>.")
    if root.find("worldbody") is not None:
        return None
    sites = sorted({el.get("site") for el in root.iter() if el.get("site")})
    return sites if sites else None


def _robot_with_part(xml: str) -> mujoco.MjSpec:
    """The test robot with the part mounted (or the fragment's sites added)."""
    robot = mujoco.MjSpec.from_string(TEST_ROBOT)
    sites = _fragment_sites(xml)
    if sites is not None:
        # Fragment: give the robot the sites it refers to, pointing forward (+Z along +X).
        body = robot.body("robot")
        for name in sites:
            body.add_site(name=name, pos=[0.06, 0, 0.02], zaxis=[1, 0, 0])
        root = ET.fromstring(xml)
        combined = ET.fromstring(robot.to_xml())
        for section in root:
            combined.append(section)
        return mujoco.MjSpec.from_string(ET.tostring(combined, encoding="unicode"))
    part = mujoco.MjSpec.from_string(xml)
    robot.attach(part, site="mount", prefix="part/")
    return robot


def _summary(model: mujoco.MjModel, part_prefix: str = "") -> dict:
    sensors = []
    for i in range(model.nsensor):
        name = model.sensor(i).name
        if part_prefix and not name.startswith(part_prefix) and model.nsensor > 0:
            pass
        sensors.append({"name": name, "type": mujoco.mjtSensor(model.sensor_type[i]).name.removeprefix("mjSENS_").lower()})
    return {
        "bodies": int(model.nbody - 1),
        "geoms": int(model.ngeom),
        "joints": int(model.njnt),
        "actuators": int(model.nu),
        "sensors": sensors,
        "mass_kg": round(float(mujoco.mj_getTotalmass(model)), 4),
    }


def check_model(filename: str | None, content: str | None) -> dict:
    """Result shown to reviewers. `ok` must be true before a part can be approved."""
    if not content:
        return {"ok": True, "kind": "none", "message": "No model file. The part can still be listed."}
    name = (filename or "").lower()
    if name.endswith(".json"):
        try:
            data = json.loads(content)
        except ValueError as exc:
            return {"ok": False, "kind": "board-profile", "message": f"Not valid JSON: {exc}"}
        if not isinstance(data, dict) or not data:
            return {"ok": False, "kind": "board-profile", "message": "A board profile must be a JSON object."}
        return {"ok": True, "kind": "board-profile", "message": f"Board profile with {len(data)} fields.", "fields": sorted(data)}
    try:
        fragment = _fragment_sites(content) is not None
        if not fragment:
            standalone = mujoco.MjModel.from_xml_string(content)
        mounted = _robot_with_part(content).compile()
    except (ModelError, ValueError) as exc:
        return {"ok": False, "kind": "mjcf", "message": f"MuJoCo couldn't load it: {str(exc).strip().splitlines()[0]}"}
    info = _summary(mounted if fragment else standalone)
    kind = "fragment" if fragment else "mjcf"
    message = ("Sensor/actuator fragment: compiles on a test robot that provides its sites."
               if fragment else "Compiles in MuJoCo and mounts on a moving test robot.")
    return {"ok": True, "kind": kind, "message": message, "mujoco_version": mujoco.__version__, **info}


# ---------- Inspector scenes ----------

# MuJoCo stores types as plain integers, so compare with int(...) of the enum values.
GEOM_TYPES = {
    int(mujoco.mjtGeom.mjGEOM_PLANE): "plane", int(mujoco.mjtGeom.mjGEOM_SPHERE): "sphere",
    int(mujoco.mjtGeom.mjGEOM_CAPSULE): "capsule", int(mujoco.mjtGeom.mjGEOM_ELLIPSOID): "ellipsoid",
    int(mujoco.mjtGeom.mjGEOM_CYLINDER): "cylinder", int(mujoco.mjtGeom.mjGEOM_BOX): "box",
    int(mujoco.mjtGeom.mjGEOM_MESH): "mesh",
}
MOVABLE = (int(mujoco.mjtJoint.mjJNT_HINGE), int(mujoco.mjtJoint.mjJNT_SLIDE))


def _round(values, digits=5):
    return [round(float(v), digits) for v in np.asarray(values).ravel()]


def scene_from_spec(spec: mujoco.MjSpec, qpos: dict[str, float] | None = None, beams: dict[str, dict] | None = None) -> dict:
    """Everything the 3D inspector draws, computed by MuJoCo: geoms at their current pose,
    sensors with where their reading comes from, joints with axes, and actuators."""
    model = spec.compile()
    data = mujoco.MjData(model)
    for name, value in (qpos or {}).items():
        jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
        if jid >= 0 and int(model.jnt_type[jid]) in MOVABLE:
            data.qpos[model.jnt_qposadr[jid]] = value
    mujoco.mj_forward(model, data)

    geoms = []
    for g in range(model.ngeom):
        gtype = GEOM_TYPES.get(int(model.geom_type[g]), "box")
        size = model.geom_size[g]
        if gtype == "mesh":  # draw meshes as their bounding box
            gtype, size = "box", model.geom_aabb[g][3:]
        geoms.append({
            "name": model.geom(g).name, "type": gtype, "size": _round(size),
            "pos": _round(data.geom_xpos[g]), "mat": _round(data.geom_xmat[g]),
            "rgba": _round(model.geom_rgba[g], 3), "body": model.body(model.geom_bodyid[g]).name,
        })

    sensors = []
    for i in range(model.nsensor):
        stype = mujoco.mjtSensor(model.sensor_type[i]).name.removeprefix("mjSENS_").lower()
        entry = {"name": model.sensor(i).name, "type": stype,
                 "reading": _round(data.sensordata[model.sensor_adr[i]: model.sensor_adr[i] + model.sensor_dim[i]], 4)}
        if int(model.sensor_objtype[i]) == int(mujoco.mjtObj.mjOBJ_SITE):
            site = model.sensor_objid[i]
            entry.update(site=model.site(site).name, pos=_round(data.site_xpos[site]),
                         dir=_round(data.site_xmat[site].reshape(3, 3)[:, 2]),
                         mat=_round(data.site_xmat[site]))
            beam = (beams or {}).get(entry["name"]) or (beams or {}).get("*") or {}
            entry["cone_deg"] = beam.get("cone_deg", 15 if stype == "rangefinder" else 0)
            entry["range_max_m"] = beam.get("range_max_m", 1.0)
        elif int(model.sensor_objtype[i]) == int(mujoco.mjtObj.mjOBJ_JOINT):
            joint = model.sensor_objid[i]
            entry.update(joint=model.joint(joint).name, pos=_round(data.xanchor[joint]))
        sensors.append(entry)

    joints = []
    for j in range(model.njnt):
        jtype = mujoco.mjtJoint(model.jnt_type[j]).name.removeprefix("mjJNT_").lower()
        if jtype == "free":
            continue
        joints.append({
            "name": model.joint(j).name, "type": jtype, "axis": _round(data.xaxis[j]), "anchor": _round(data.xanchor[j]),
            "limited": bool(model.jnt_limited[j]), "range": _round(model.jnt_range[j]),
            "value": round(float(data.qpos[model.jnt_qposadr[j]]), 4),
        })

    actuators = []
    for a in range(model.nu):
        target = model.actuator_trnid[a][0]
        actuators.append({
            "name": model.actuator(a).name,
            "joint": model.joint(target).name if int(model.actuator_trntype[a]) == int(mujoco.mjtTrn.mjTRN_JOINT) else None,
            "ctrlrange": _round(model.actuator_ctrlrange[a]),
        })

    return {"geoms": geoms, "sensors": sensors, "joints": joints, "actuators": actuators,
            "mujoco_version": mujoco.__version__}


def part_scene(filename: str | None, content: str, behavior: dict, qpos=None) -> dict:
    """A single part mounted on the test robot, in front of a test wall."""
    if (filename or "").lower().endswith(".json"):
        raise ModelError("Board profiles have no 3D model to inspect.")
    beam = {}
    for key in ("beam_angle_deg", "fov_deg", "field_of_view_deg"):
        if key in behavior:
            beam["cone_deg"] = float(behavior[key])
    for key in ("max_m", "range_max_m"):
        if key in behavior:
            beam["range_max_m"] = float(behavior[key])
    try:
        return scene_from_spec(_robot_with_part(content), qpos, {"*": beam})
    except ValueError as exc:
        raise ModelError(str(exc)) from exc
