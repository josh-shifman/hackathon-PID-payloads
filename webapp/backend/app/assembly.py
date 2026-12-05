"""Example robots assembled from catalogue parts, for the 3D inspector.

The robot car is built only from parts' own MuJoCo models (mujoco.MjSpec.attach), the
same way users and agents will assemble robots from the catalogue.
"""

import mujoco
from sqlmodel import Session

from app.models import Part

COLORS = {
    "chassis": [0.16, 0.36, 0.75, 1], "motor": [0.98, 0.78, 0.12, 1], "tyre": [0.12, 0.12, 0.13, 1],
    "board": [0.0, 0.52, 0.56, 1], "sensor": [0.15, 0.42, 0.8, 1], "ir": [0.18, 0.2, 0.22, 1],
    "metal": [0.82, 0.84, 0.86, 1],
}

ROBOT_CAR_PARTS = ["tt-motor", "wheel-65mm", "tcrt5000", "hc-sr04", "uno-r3"]

BASE = """
<mujoco model="robot-car">
  <compiler angle="radian"/>
  <worldbody>
    <geom name="floor" type="plane" size="2 2 0.05" rgba="0.92 0.93 0.9 1"/>
    <geom name="line" type="box" pos="0.25 0.02 0.0005" size="0.3 0.008 0.0005" rgba="0.05 0.05 0.05 1"/>
    <geom name="wall" type="box" pos="0.55 0 0.1" size="0.01 0.4 0.1" rgba="0.75 0.8 0.78 0.6"/>
  </worldbody>
</mujoco>
"""


def _part_spec(session: Session, part_id: str, rgba) -> mujoco.MjSpec:
    part = session.get(Part, part_id)
    if not part or not part.model_content:
        raise ValueError(f"The robot car needs the '{part_id}' part with a MuJoCo model.")
    spec = mujoco.MjSpec.from_string(part.model_content)
    for geom in spec.geoms:
        geom.rgba = rgba
    return spec


def robot_car(session: Session) -> tuple[mujoco.MjSpec, dict]:
    """Two TT motors with wheels, two IR line sensors, an ultrasonic sensor and an Uno.
    Returns the spec and the beam info for the inspector."""
    spec = mujoco.MjSpec.from_string(BASE)
    car = spec.worldbody.add_body(name="car", pos=[0, 0, 0.0325])
    car.add_freejoint(name="car_free")
    car.add_geom(name="chassis", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.09, 0.055, 0.003], pos=[0.02, 0, 0.012],
                 rgba=COLORS["chassis"], mass=0.15)
    car.add_geom(name="caster", type=mujoco.mjtGeom.mjGEOM_SPHERE, size=[0.012], pos=[0.09, 0, -0.0205],
                 rgba=COLORS["metal"], mass=0.01)
    mounts = {
        "left_motor": ([0, 0.034, 0], [0, 0, 0]), "right_motor": ([0, -0.034, 0], [0, 0, 3.14159265]),
        "ir_left": ([0.1, 0.02, -0.008], [0, 0, 0]), "ir_right": ([0.1, -0.02, -0.008], [0, 0, 0]),
    }
    for name, (pos, euler) in mounts.items():
        car.add_site(name=f"{name}_mount", pos=pos, euler=euler)
    for side in ("left_motor", "right_motor"):
        spec.attach(_part_spec(session, "tt-motor", COLORS["motor"]), site=f"{side}_mount", prefix=f"{side}/")
        spec.body(f"{side}/shaft").add_site(name=f"{side}_wheel_mount", pos=[0, 0.017, 0])
        spec.attach(_part_spec(session, "wheel-65mm", COLORS["tyre"]), site=f"{side}_wheel_mount", prefix=f"{side}_wheel/")
    for side in ("ir_left", "ir_right"):
        spec.attach(_part_spec(session, "tcrt5000", COLORS["ir"]), site=f"{side}_mount", prefix=f"{side}/")

    # Arduino Uno: board profile only, so a board-sized block marks where it sits.
    uno = car.add_body(name="uno", pos=[0.02, 0, 0.0225])
    uno.add_geom(name="uno_board", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.0343, 0.0267, 0.0065],
                 rgba=COLORS["board"], mass=0.025)
    # HC-SR04: the desktop app's model is a sensor fragment that needs a site called
    # library_range_site, so the car provides that site on a sensor-shaped body.
    sonar = car.add_body(name="hc_sr04", pos=[0.105, 0, 0.03])
    sonar.add_geom(name="hc_sr04_board", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.004, 0.0225, 0.01],
                   rgba=COLORS["sensor"], mass=0.0085)
    for y in (-0.013, 0.013):
        sonar.add_geom(type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[0.008, 0.006], pos=[0.008, y, 0],
                       zaxis=[1, 0, 0], rgba=COLORS["metal"], mass=0.0005)
    sonar.add_site(name="library_range_site", pos=[0.014, 0, 0], zaxis=[1, 0, 0])
    hc = session.get(Part, "hc-sr04")
    if hc and hc.model_content:
        fragment = mujoco.MjSpec.from_string(hc.model_content)
        for sensor in fragment.sensors:
            # Copy the sensor across, including MuJoCo's per-sensor settings (intprm).
            spec.add_sensor(name=f"hc_sr04/{sensor.name}", type=sensor.type, objtype=sensor.objtype,
                            objname=sensor.objname, intprm=sensor.intprm, cutoff=sensor.cutoff)

    beams = {"hc_sr04/library_range": {"cone_deg": 15, "range_max_m": 4.0}}
    for side in ("ir_left", "ir_right"):
        beams[f"{side}/floor_distance"] = {"cone_deg": 6, "range_max_m": 0.015}
    return spec, beams
