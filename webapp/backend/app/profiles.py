"""Sensor profiles: the numbers that make a simulated part behave like the real one.

A profile is a set of named numbers (range, noise, delay, update rate, dropouts, bias for
sensors; torque, speed... for motors). Every part gets a default profile generated from
its `behavior` values; people can tune it with sliders and save their own versions.
"""

# key: (label, unit, min, max, step) for the standard sensor settings
SENSOR_FIELDS = {
    "range_min_m": ("Minimum range", "m", 0.0, 0.5, 0.005),
    "range_max_m": ("Maximum range", "m", 0.01, 6.0, 0.01),
    "noise_std": ("Noise (standard deviation)", "m", 0.0, 0.05, 0.0005),
    "bias": ("Bias (constant offset)", "m", -0.05, 0.05, 0.0005),
    "latency_ms": ("Delay", "ms", 0.0, 200.0, 1.0),
    "update_hz": ("Update rate", "Hz", 1.0, 100.0, 1.0),
    "dropout_rate": ("Dropped readings", "fraction", 0.0, 0.5, 0.01),
}
SENSOR_DEFAULTS = {"range_min_m": 0.02, "range_max_m": 2.0, "noise_std": 0.003, "bias": 0.0,
                   "latency_ms": 10.0, "update_hz": 20.0, "dropout_rate": 0.0}
# Behaviour names used by existing parts, mapped onto the standard settings.
ALIASES = {"min_m": "range_min_m", "max_m": "range_max_m", "noise_std_m": "noise_std"}


UNITS = {"m": "m", "mm": "mm", "s": "s", "ms": "ms", "us": "µs", "hz": "Hz", "v": "V", "a": "A", "nm": "N·m",
         "rpm": "rpm", "deg": "°", "kg": "kg", "gauss": "gauss", "mps2": "m/s²", "kg_m3": "kg/m³"}


def unit_of(key: str) -> str:
    """Unit from the end of a value's name, e.g. noise_std_m → m. Rates like
    echo_us_per_cm become µs/cm."""
    parts = key.lower().split("_")
    if "per" in parts:
        i = parts.index("per")
        if 0 < i < len(parts) - 1:
            return f"{UNITS.get(parts[i - 1], parts[i - 1])}/{UNITS.get(parts[i + 1], parts[i + 1])}"
    if key.lower().endswith("_rad_s"):
        return "rad/s"
    if key.lower().endswith("_kg_m3"):
        return "kg/m³"
    return UNITS.get(parts[-1], "") if len(parts) > 1 else ""


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def default_profile(kind: str, behavior: dict) -> dict[str, float]:
    """A starting profile for any part, built from its behaviour values."""
    params = dict(SENSOR_DEFAULTS) if kind == "sensor" else {}
    for key, value in behavior.items():
        if _number(value):
            params[ALIASES.get(key, key)] = float(value)
    if kind == "sensor" and params["range_max_m"] <= params["range_min_m"]:
        params["range_max_m"] = params["range_min_m"] + 0.1
    return params


def sliders(params: dict[str, float]) -> dict[str, dict]:
    """Slider settings for each value: label, unit, min, max, step."""
    result = {}
    for key, value in params.items():
        if key in SENSOR_FIELDS:
            label, unit, lo, hi, step = SENSOR_FIELDS[key]
            hi = max(hi, value * 1.5)
        else:
            label, unit = key.replace("_", " ").capitalize(), unit_of(key)
            lo = min(0.0, value * 2)
            hi = max(1.0, abs(value) * 3)
            step = hi / 200
        result[key] = {"label": label, "unit": unit, "min": lo, "max": round(hi, 6), "step": step}
    return result
