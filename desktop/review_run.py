"""Select benchmarks from an assembled MuJoCo model and measure an isolated run."""

import hashlib
import json
import math
import os
import tempfile
import time
import uuid
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from bridge import RobotBridge
from core import CATALOG, ROOT, checked_bindings, sensor_template
from runtime.run_sim import UnoRuntime, move_target


@dataclass(frozen=True)
class Check:
    label: str
    unit: str
    direction: str
    default: float
    purpose: str
    signals: tuple[str, ...]


CHECKS = {
    "warnings": Check("Physics warnings", "count", "≤", 0, "Count accumulated MuJoCo physics warnings.", ("warnings",)),
    "travel": Check("Peak body displacement", "m", "≤", 0.5,
                    "Measure the largest displacement of a moving robot body from its starting position.", ("travel_m",)),
    "finite": Check("Finite sensor readings", "%", "≥", 100,
                    "Measure the share of finite sensor components, averaged over all time steps.", ("finite_pct",)),
    "returns": Check("Range rays with a return", "%", "≥", 90,
                     "Measure the share of scalar range rays with a finite, nonnegative distance, averaged over the run.", ("return_pct",)),
    "error": Check("Peak target range error", "cm", "≤", 2,
                   "Compare the mounted rangefinder with the commanded target distance at every step. A missing return fails the check.",
                   ("target_cm", "range_cm")),
    "contrast": Check("Lowest camera frame contrast", "%", "≥", 5,
                      "Measure the brightness span of each camera's final frame and take the lowest contrast.", ("camera_contrast_pct",)),
    "latency": Check("Near-step response", "ms", "≤", 30,
                     "Time the controller from the near target step until the first of three consecutive PWM readings at or below the near-duty limit. PWM must start above that limit.",
                     ("target_cm", "pwm_pct")),
    "near": Check("Near mean PWM duty", "%", "≤", 5,
                  "Average the controller's PWM duty over the final 100 ms of the near phase.", ("target_cm", "pwm_pct")),
    "far_min": Check("Lower far-phase mean duty", "%", "≥", 59,
                     "Take the lower of the two far-phase PWM averages, using the final 100 ms of each phase.", ("target_cm", "pwm_pct")),
    "far_max": Check("Higher far-phase mean duty", "%", "≤", 67,
                     "Take the higher of the two far-phase PWM averages, using the final 100 ms of each phase.", ("target_cm", "pwm_pct")),
}

# Channels with no commanded reference are checked for finite values in their native units.
SENSOR_OUTPUTS = {
    "accelerometer": ("m/s²", "local acceleration along three axes"),
    "gyro": ("rad/s", "local angular velocity about three axes"),
    "velocimeter": ("m/s", "local linear velocity along three axes"),
    "force": ("N", "the three components of force at the sensor site"),
    "torque": ("N·m", "the three components of torque at the sensor site"),
    "jointpos": ("model joint units", "the position of the measured joint"),
    "jointvel": ("model joint units/s", "the velocity of the measured joint"),
    "clock": ("s", "simulation time"),
}


def test_plan(limits):
    return {key: {"label": spec.label, "purpose": spec.purpose, "signals": list(spec.signals),
                  "op": spec.direction, "limit": limits[key], "unit": spec.unit}
            for key, spec in CHECKS.items() if key in limits}


def sensor_channels(config, limits):
    """Describe only the sensors and cameras in the recorded model."""
    channels = []
    types = config.get("sensor_types", [])
    for i, name in enumerate(config.get("sensors", [])):
        kind = types[i] if i < len(types) else "unspecified"
        unit, quantity = SENSOR_OUTPUTS.get(kind, ("model units", "the model's sensor signal"))
        checks = ["finite"]
        expected = f"Report {quantity} as finite values. This test sets no reference value for this signal."
        if i in config.get("rays", []):
            kind, unit = "rangefinder", "cm"
            checks.append("returns")
            expected = "Return a distance to the first surface along the ray. A missing return is recorded as null."
            if i == config.get("bound") and "error" in limits:
                checks.append("error")
                expected = (f"Follow the commanded target distance within {limits['error']:g} cm at each step. "
                            "Each reading includes the target distance for that moment.")
        channels.append({"name": name, "type": kind, "unit": unit, "expected": expected,
                         "checks": checks, "readings": []})
    for name in config.get("cameras", []):
        channels.append({"name": name, "type": "camera", "unit": "% brightness span",
                         "expected": f"The final frame should have at least {limits['contrast']:g}% brightness contrast.",
                         "checks": ["contrast"], "readings": []})
    return channels


def review_context(run):
    config = run["assembly"]
    limits = run.get("limits", {})
    plan = run.get("test_plan")
    if plan is None:
        plan = test_plan(limits)
    checks = dict(plan)
    for key, result in run["checks"].items():
        checks[key] = {**plan.get(key, {}), **result}
    channels = run.get("sensor_channels")
    if channels is None:
        # Earlier recordings retained individual values only for one logged ray and a single camera.
        channels = sensor_channels(config, limits)
        rays = config.get("rays", [])
        ray = config.get("bound")
        if ray is None and len(rays) == 1:
            ray = rays[0]
        if ray is not None:
            rows = run["samples"]
            indices = set(range(0, len(rows), max(1, len(rows)//16)))
            indices.add(len(rows)-1)
            for i in sorted(indices):
                row = rows[i]
                if "range_cm" in row:
                    reading = {"time_s": row["time_s"], "value": row["range_cm"]}
                    if "target_cm" in row:
                        reading["target_cm"] = row["target_cm"]
                    channels[ray]["readings"].append(reading)
        if len(config.get("cameras", [])) == 1 and "camera_contrast_pct" in run["samples"][-1]:
            row = run["samples"][-1]
            channels[-1]["readings"] = [{"time_s": row["time_s"], "value": row["camera_contrast_pct"]}]
    part = config.get("picks", {}).get("sensor")
    bound = config.get("bound")
    return {"robot": config["robot"], "selected_sensor": None if not part else {
                "id": part, "name": CATALOG.get(part, {}).get("name", part),
                "model_sensor": config["sensors"][bound] if bound is not None else None},
            "sensor_channels": channels, "checks": checks}


def assembly(sim, store):
    """Read the compiled assembly and saved wiring, independently of the highlighted part."""
    import mujoco
    model = sim.model
    if model is None:
        raise ValueError("Open a robot in Simulation first.")
    picks = store.picks()
    bindings = store.bindings()
    robot = sim.doc.title if sim.doc else sim.title.get()
    if not sim.doc:
        robot = {"bench": "Sensor bench", "so101": "SO-101"}.get(robot, robot)
    source = str(sim.doc.source) if sim.doc else str(sim.scene or store.scene_target())
    checks = ["warnings"]
    if model.nv:
        checks.append("travel")
    if model.nsensordata:
        checks.append("finite")
    rays = [i for i in range(model.nsensor)
            if model.sensor_type[i] == mujoco.mjtSensor.mjSENS_RANGEFINDER and model.sensor_dim[i] == 1]
    if rays:
        checks.append("returns")
    if model.ncam:
        checks.append("contrast")
    sensor_xml = store.asset("hc-sr04", "model")[1]
    name = sensor_template(sensor_xml).find("sensor/rangefinder").get("name")
    bound = next((i for i in rays if model.sensor(i).name == name
                  and model.sensor_objtype[i] == mujoco.mjtObj.mjOBJ_SITE
                  and model.site(model.sensor_objid[i]).name == bindings["site"]), None)
    target = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "pid_echo_target")
    has_target = bool(bound is not None and target >= 0 and model.body_mocapid[target] >= 0)
    if has_target:
        checks.append("error")
    firmware = store.asset("uno-r3", "firmware")
    actuator = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, bindings["actuator"])
    wired = (picks.get("board") == "uno-r3" and picks.get("sensor") == "hc-sr04"
             and bound is not None and firmware and actuator >= 0 and model.actuator_ctrllimited[actuator])
    assets = {}
    manifest = {}
    if wired:
        assets = {("board", "firmware"): firmware[1], ("board", "model"): store.asset("uno-r3", "model")[1],
                  ("sensor", "model"): sensor_xml}
        manifest = {"bindings": checked_bindings(bindings), "sensor_behavior": CATALOG["hc-sr04"]["behavior"]}
        if has_target:
            checks.extend(["latency", "near", "far_min", "far_max"])
    config = {
        "robot": robot, "checks": checks, "rays": rays, "bound": bound, "target": has_target,
        "picks": picks, "bindings": bindings, "firmware_sha256": hashlib.sha256(firmware[1]).hexdigest() if wired else None,
        "sensors": [model.sensor(i).name or f"Sensor {i}" for i in range(model.nsensor)],
        "sensor_types": [mujoco.mjtSensor(t).name.removeprefix("mjSENS_").lower() for t in model.sensor_type],
        "cameras": [model.camera(i).name or f"Camera {i}" for i in range(model.ncam)],
    }
    profile = json.dumps([source, picks, config["sensors"], config["cameras"], bindings["actuator"]], sort_keys=True)
    return config, manifest, assets, hashlib.sha256(profile.encode()).hexdigest()


def limits_for(keys, inputs):
    limits = {}
    for key in keys:
        spec = CHECKS[key]
        try:
            value = float(inputs.get(key, spec.default))
        except (ValueError, TypeError):
            raise ValueError(f"Enter a number for {spec.label}.") from None
        if not math.isfinite(value) or value < 0 or (spec.unit == "%" and value > 100):
            raise ValueError(f"Enter a finite, nonnegative {spec.unit} threshold for {spec.label}."
                             + (" Percentages must be at most 100." if spec.unit == "%" else ""))
        limits[key] = value
    if limits.get("far_min", 0) > limits.get("far_max", 100):
        raise ValueError("The minimum far duty must be at or below the maximum.")
    return limits


def measure(snapshot, config, manifest, assets, limits, cancelled, progress):
    import mujoco
    import numpy as np

    epoch = time.time_ns()
    rows, events = [], []
    values = {}
    channels = sensor_channels(config, limits)
    plan = test_plan(limits)
    def recording(status, checks):
        return {"id": uuid.uuid4().hex, "status": status, "start_ns": epoch, "assembly": config,
                "timestep_s": dt, "scene_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                "mujoco": mujoco.__version__, "limits": limits, "checks": checks, "events": events, "samples": rows,
                "test_plan": plan, "sensor_channels": channels}

    with ExitStack() as resources:
        if manifest:
            bridge = RobotBridge(snapshot, manifest, assets)
            model, data = bridge.model, bridge.data
            runtime = UnoRuntime(ROOT, manifest, assets)
            resources.callback(runtime.close)
        else:
            model = mujoco.MjModel.from_binary_path(str(snapshot))
            data = mujoco.MjData(model)
            bridge = SimpleNamespace(model=model, data=data, range_id=config["bound"])
            runtime = None
        dt = float(model.opt.timestep)
        if not math.isfinite(dt) or dt <= 0 or 1.2 / dt > 60000:
            raise ValueError("The review needs a positive timestep and at most 60,000 steps per run.")
        ticks = max(1, round(0.4 / dt))
        mujoco.mj_forward(model, data)
        # Omit static bodies and the moving target from the robot displacement check.
        bodies = np.flatnonzero((model.body_weldid != 0) & (model.body_mocapid < 0))
        origin = data.xpos[bodies].copy()
        ray_addresses = model.sensor_adr[config["rays"]]
        bound = config["bound"]
        logged_ray = bound if bound is not None else (config["rays"][0] if len(config["rays"]) == 1 else None)
        scalar_rays = set(config["rays"])
        # Preserve comparable readings before and after each target change without copying every model channel every tick.
        observation_ticks = {round(i * (ticks - 1) / 4) for i in range(5)}
        for phase, target in enumerate([0.47, 0.10, 0.47]):
            if config["target"]:
                move_target(bridge, target)
                events.append({"time_s": float(data.time), "target_cm": target * 100})
            for tick in range(ticks):
                if cancelled.is_set():
                    if rows:
                        return recording("cancelled", {})
                    raise InterruptedError("Test cancelled before the first sample.")
                if runtime:
                    bridge.physics_tick(runtime.advance)
                else:
                    mujoco.mj_step(model, data)
                if not np.isfinite(data.qpos).all() or not np.isfinite(data.qvel).all():
                    raise ValueError("The simulation produced a non-finite robot state.")
                row = {"time_s": float(data.time), "warnings": int(sum(w.number for w in data.warning))}
                if len(bodies):
                    row["travel_m"] = float(np.linalg.norm(data.xpos[bodies] - origin, axis=1).max())
                if model.nsensordata:
                    row["finite_pct"] = float(np.isfinite(data.sensordata).mean() * 100)
                if len(ray_addresses):
                    ray = data.sensordata[ray_addresses]
                    row["return_pct"] = float((np.isfinite(ray) & (ray >= 0)).mean() * 100)
                if logged_ray is not None:
                    distance = float(data.sensordata[model.sensor_adr[logged_ray]])
                    row["range_cm"] = distance * 100 if math.isfinite(distance) and distance >= 0 else None
                if config["target"]:
                    row["target_cm"] = target * 100
                if tick in observation_ticks:
                    for sensor in range(model.nsensor):
                        address = model.sensor_adr[sensor]
                        raw = data.sensordata[address:address + model.sensor_dim[sensor]]
                        components = [float(v) if math.isfinite(v) else None for v in raw]
                        value = components[0] if len(components) == 1 else components
                        reading = {"time_s": row["time_s"], "value": value}
                        if sensor in scalar_rays:
                            reading["value"] = value * 100 if value is not None and value >= 0 else None
                        if sensor == bound and config["target"]:
                            reading["target_cm"] = row["target_cm"]
                        channels[sensor]["readings"].append(reading)
                if runtime:
                    row.update(pwm_pct=runtime.last["duty"] * 100, triggers=runtime.last["triggers"],
                               echoes=runtime.last["echoes"], control=float(data.ctrl[bridge.actuator]))
                rows.append(row)
            progress(f"Measured {float(data.time):.3f} s of simulation")
        if "contrast" in limits:
            with mujoco.Renderer(model, height=min(64, model.vis.global_.offheight),
                                 width=min(64, model.vis.global_.offwidth)) as renderer:
                contrasts = []
                for camera in range(model.ncam):
                    renderer.update_scene(data, camera=camera)
                    brightness = renderer.render().mean(axis=2)
                    contrast = float(np.ptp(brightness) / 255 * 100)
                    contrasts.append(contrast)
                    channels[model.nsensor + camera]["readings"].append({"time_s": rows[-1]["time_s"], "value": contrast})
                values["contrast"] = min(contrasts)
                rows[-1]["camera_contrast_pct"] = values["contrast"]
    values["warnings"] = max(r["warnings"] for r in rows)
    if "travel" in limits:
        values["travel"] = max(r.get("travel_m", 0) for r in rows)
    if "finite" in limits:
        values["finite"] = sum(r["finite_pct"] for r in rows) / len(rows)
    if "returns" in limits:
        values["returns"] = sum(r["return_pct"] for r in rows) / len(rows)
    if "error" in limits:
        values["error"] = (max(abs(r["range_cm"] - r["target_cm"]) for r in rows)
                           if all(r["range_cm"] is not None for r in rows) else None)
    if "latency" in limits:
        near_time = events[1]["time_s"]
        near = rows[ticks:2*ticks]
        first = next((near[i] for i in range(ticks-2)
                      if all(r["pwm_pct"] <= limits["near"] for r in near[i:i+3])), None)
        values["latency"] = ((first["time_s"] - near_time) * 1000 if first
                             and rows[ticks-1]["pwm_pct"] > limits["near"] else None)
        means = []
        for phase in range(3):
            tail = rows[(phase+1)*ticks - min(ticks, max(1, round(.1/dt))):(phase+1)*ticks]
            means.append(sum(r["pwm_pct"] for r in tail) / len(tail))
        values.update(near=means[1], far_min=min(means[0], means[2]), far_max=max(means[0], means[2]))
    checks = {}
    for key, limit in limits.items():
        value = values[key]
        spec = CHECKS[key]
        # Compare at sensor precision so binary float error cannot flip a boundary verdict.
        value = None if value is None else round(value, 8)
        passed = value is not None and (value <= limit if spec.direction == "≤" else value >= limit)
        checks[key] = {"label": spec.label, "unit": spec.unit, "op": spec.direction,
                       "value": value, "limit": limit, "passed": passed}
    return recording("complete", checks)


def export_mcap(run, path):
    from mcap.writer import Writer
    # Atomic replacement keeps an existing recording usable if the write fails.
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temporary = Path(temp.name)
    try:
        with temporary.open("wb") as stream:
            writer = Writer(stream)
            writer.start()
            context = review_context(run)
            channels = [{k: v for k, v in channel.items() if k != "readings"} for channel in context["sensor_channels"]]
            writer.add_metadata("pid.run", {"run_id": run["id"], "robot": run["assembly"]["robot"],
                                            "status": run["status"], "scene_sha256": run["scene_sha256"],
                                            "firmware_sha256": run["assembly"]["firmware_sha256"] or "",
                                            "limits": json.dumps(run["limits"]), "timestep_s": str(run["timestep_s"]),
                                            "bindings": json.dumps(run["assembly"]["bindings"]),
                                            "selected_sensor": json.dumps(context["selected_sensor"]),
                                            "sensor_channels": json.dumps(channels),
                                            "test_plan": json.dumps(run.get("test_plan", test_plan(run["limits"])))})
            scorecard = [{"time_s": run["samples"][-1]["time_s"], "check": key, **check}
                         for key, check in run["checks"].items()]
            sensor_rows = []
            for index, channel in enumerate(context["sensor_channels"]):
                for reading in channel["readings"]:
                    value = reading["value"]
                    sensor_rows.append({"channel_index": index, "sensor": channel["name"], "unit": channel["unit"],
                                        **{k: v for k, v in reading.items() if k != "value"},
                                        "components": value if isinstance(value, list) else [value]})
            for topic, records in [("samples", run["samples"]), ("events", run["events"]),
                                   ("checks", scorecard), ("sensor_readings", sensor_rows)]:
                if not records:
                    continue
                properties = {}
                for row in records:
                    for key, value in row.items():
                        if isinstance(value, str):
                            properties[key] = {"type": "string"}
                        elif isinstance(value, bool):
                            properties[key] = {"type": "boolean"}
                        elif isinstance(value, list):
                            properties[key] = {"type": "array", "items": {"type": ["number", "null"]}}
                        else:
                            properties[key] = {"type": ["number", "null"]}
                schema = writer.register_schema("pid." + topic, "jsonschema", json.dumps(
                    {"type": "object", "properties": properties}).encode())
                channel = writer.register_channel("/pid/" + topic, "json", schema)
                for row in records:
                    stamp = run["start_ns"] + round(row["time_s"] * 1e9)
                    writer.add_message(channel, stamp, json.dumps(row, allow_nan=False).encode(), stamp)
            writer.finish()
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
