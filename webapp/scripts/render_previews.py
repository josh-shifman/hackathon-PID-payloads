"""Render the website's preview images with MuJoCo.

Run from webapp/backend:  uv run python ../scripts/render_previews.py
Writes PNGs to webapp/frontend/img/. The robot car is assembled from the catalogue's
own part models with MjSpec.attach, the same way users will import parts.
"""

import sys
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

WEBAPP = Path(__file__).resolve().parents[1]
REPO = WEBAPP.parent
OUT = WEBAPP / "frontend" / "img"
sys.path.insert(0, str(WEBAPP / "backend"))
from app.dummy_parts import DUMMY_PARTS  # noqa: E402

MODELS = {p["id"]: p["model_content"] for p in DUMMY_PARTS if p.get("model_content")}
W, H = 800, 560

# Bright studio: pale backdrop, soft reflective floor, two lights.
STUDIO = """
<mujoco>
  <visual>
    <headlight diffuse="0.45 0.45 0.45" ambient="0.35 0.35 0.38" specular="0.1 0.1 0.1"/>
    <quality shadowsize="4096"/>
    <global offwidth="800" offheight="560"/>
    <rgba haze="1 1 1 1"/>
    <map haze="0.6"/>
  </visual>
  <asset>
    <texture name="sky" type="skybox" builtin="flat" rgb1="1 1 1" rgb2="1 1 1" width="512" height="3072"/>
    <material name="floor" rgba="0.95 0.96 0.98 1" reflectance="0.2"/>
  </asset>
  <worldbody>
    <light directional="true" pos="0.6 -0.8 1.6" dir="-0.3 0.5 -1" diffuse="0.55 0.55 0.55" castshadow="true"/>
    <light directional="true" pos="-0.8 0.6 1.2" dir="0.5 -0.4 -1" diffuse="0.25 0.25 0.3" castshadow="false"/>
    <geom name="studio_floor" type="plane" size="20 20 0.05" material="floor"/>
  </worldbody>
</mujoco>
"""

COLORS = {
    "chassis": [0.16, 0.36, 0.75, 1],
    "motor": [0.98, 0.78, 0.12, 1],
    "tyre": [0.12, 0.12, 0.13, 1],
    "board": [0.0, 0.52, 0.56, 1],
    "sensor": [0.15, 0.42, 0.8, 1],
    "ir": [0.18, 0.2, 0.22, 1],
    "metal": [0.82, 0.84, 0.86, 1],
}


def studio() -> mujoco.MjSpec:
    return mujoco.MjSpec.from_string(STUDIO)


def part(part_id: str, rgba) -> mujoco.MjSpec:
    """Load a catalogue part model and colour it for the render."""
    spec = mujoco.MjSpec.from_string(MODELS[part_id])
    for geom in spec.geoms:
        geom.rgba = rgba
    return spec


def render(spec: mujoco.MjSpec, name: str, azimuth=135, elevation=-22, zoom=2.2, lookat_z=None) -> None:
    model = spec.compile()
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    cam = mujoco.MjvCamera()
    # Frame everything except the floor.
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for g in range(model.ngeom):
        if model.geom_type[g] == mujoco.mjtGeom.mjGEOM_PLANE:
            continue
        r = model.geom_rbound[g] or 0.01
        lo = np.minimum(lo, data.geom_xpos[g] - r)
        hi = np.maximum(hi, data.geom_xpos[g] + r)
    center = (lo + hi) / 2
    if lookat_z is not None:
        center[2] = lookat_z
    cam.lookat[:] = center
    cam.distance = float(np.linalg.norm(hi - lo)) * zoom / 2
    cam.azimuth, cam.elevation = azimuth, elevation
    opt = mujoco.MjvOption()
    opt.flags[mujoco.mjtVisFlag.mjVIS_RANGEFINDER] = 0
    with mujoco.Renderer(model, H, W) as renderer:
        renderer.update_scene(data, cam, scene_option=opt)
        Image.fromarray(renderer.render()).save(OUT / f"{name}.png", optimize=True)
    print("wrote", name)


def box_part(name, size, rgba, z):
    spec = studio()
    body = spec.worldbody.add_body(name=name, pos=[0, 0, z])
    body.add_geom(type=mujoco.mjtGeom.mjGEOM_BOX, size=size, rgba=rgba)
    return spec


def robot_car() -> mujoco.MjSpec:
    """A small two-wheel car built only from catalogue parts plus a chassis plate."""
    spec = studio()
    car = spec.worldbody.add_body(name="car", pos=[0, 0, 0.0325])
    car.add_geom(name="chassis", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.09, 0.055, 0.003],
                 pos=[0.02, 0, 0.012], rgba=COLORS["chassis"])
    car.add_geom(name="caster", type=mujoco.mjtGeom.mjGEOM_SPHERE, size=[0.012], pos=[0.09, 0, -0.02],
                 rgba=COLORS["metal"])
    mounts = {
        "left_motor": ([0, 0.034, 0], [0, 0, 0]),
        "right_motor": ([0, -0.034, 0], [0, 0, np.pi]),
        "uno": ([0.02, 0, 0.0225], [0, 0, 0]),
        "ir_left": ([0.1, 0.02, 0.006], [0, 0, 0]),
        "ir_right": ([0.1, -0.02, 0.006], [0, 0, 0]),
        "sonar": ([0.103, 0, 0.026], [0, 0, 0]),
    }
    for name, (pos, euler) in mounts.items():
        car.add_site(name=f"{name}_mount", pos=pos, euler=euler)

    for side in ("left_motor", "right_motor"):
        spec.attach(part("tt-motor", COLORS["motor"]), site=f"{side}_mount", prefix=f"{side}/")
        shaft = spec.body(f"{side}/shaft")
        shaft.add_site(name=f"{side}_wheel_mount", pos=[0, 0.017, 0])
        spec.attach(part("wheel-65mm", COLORS["tyre"]), site=f"{side}_wheel_mount", prefix=f"{side}_wheel/")
    for side in ("ir_left", "ir_right"):
        spec.attach(part("tcrt5000", COLORS["ir"]), site=f"{side}_mount", prefix=f"{side}/")

    uno = spec.body("car").add_body(name="uno", pos=[0.02, 0, 0.0225])
    uno.add_geom(name="uno_board", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.0343, 0.0267, 0.0065], rgba=COLORS["board"])
    sonar = spec.body("car").add_body(name="sonar", pos=[0.105, 0, 0.03])
    sonar.add_geom(name="sonar_board", type=mujoco.mjtGeom.mjGEOM_BOX, size=[0.004, 0.0225, 0.01], rgba=COLORS["sensor"])
    for y in (-0.013, 0.013):
        sonar.add_geom(name=f"sonar_eye{y}", type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[0.008, 0.006],
                       pos=[0.008, y, 0], zaxis=[1, 0, 0], rgba=COLORS["metal"])

    return spec


def so101() -> mujoco.MjSpec:
    spec = studio()
    arm = mujoco.MjSpec.from_file(str(REPO / "desktop" / "robots" / "so101" / "so101.xml"))
    frame = spec.worldbody.add_frame(pos=[0, 0, 0])
    spec.attach(arm, frame=frame, prefix="so101/")
    return spec


def single(part_id: str, rgba, z: float) -> mujoco.MjSpec:
    spec = studio()
    spec.worldbody.add_site(name="mount", pos=[0, 0, z])
    spec.attach(part(part_id, rgba), site="mount", prefix="p/")
    return spec


def motor_with_wheel() -> mujoco.MjSpec:
    spec = single("tt-motor", COLORS["motor"], 0.0325)
    spec.body("p/shaft").add_site(name="wheel_mount", pos=[0, 0.017, 0])
    spec.attach(part("wheel-65mm", COLORS["tyre"]), site="wheel_mount", prefix="w/")
    return spec


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    render(robot_car(), "robot-car", azimuth=215, elevation=-26, zoom=1.8)
    render(so101(), "so101", azimuth=150, elevation=-18, zoom=1.7)
    render(single("wheel-65mm", COLORS["tyre"], 0.0325), "wheel", azimuth=120, elevation=-15, zoom=3.0)
    render(motor_with_wheel(), "motor", azimuth=40, elevation=-20, zoom=2.2)
    render(box_part("uno", [0.0343, 0.0267, 0.0065], COLORS["board"], 0.0065), "board", elevation=-35, zoom=2.6)
    sensor = box_part("sonar", [0.0075, 0.0225, 0.01], COLORS["sensor"], 0.01)
    for y in (-0.013, 0.013):
        sensor.body("sonar").add_geom(type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[0.008, 0.006], pos=[0.011, y, 0],
                                      zaxis=[1, 0, 0], rgba=COLORS["metal"])
    render(sensor, "sensor", azimuth=150, elevation=-15, zoom=2.8)


if __name__ == "__main__":
    main()
