"""Local workspace and portable, versioned simulation bundle contract."""

import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from project_export import add_project

ROOT = Path(__file__).resolve().parent
CATALOG = {c["id"]: c for c in json.loads((ROOT / "catalog.json").read_text("utf-8"))}
DEFAULT_BINDINGS = {
    "site": "library_range_site",
    "actuator": "",
    "trigger_pin": 7,
    "echo_pin": 8,
    "pwm_pin": 9,
}
MAX_FILE = 2 * 1024 * 1024


def check_hex(data):
    """Check Intel HEX record structure, EOF, checksum and Uno flash bounds."""
    base = 0
    addresses = set()
    ended = False
    for line in data.decode("ascii").splitlines():
        if not line.strip():
            continue
        if ended or not re.fullmatch(r":[0-9A-Fa-f]+", line):
            raise ValueError("Invalid Intel HEX record or data after EOF.")
        record = bytes.fromhex(line[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) % 256:
            raise ValueError("Intel HEX length or checksum mismatch.")
        size, offset, kind = record[0], int.from_bytes(record[1:3], "big"), record[3]
        if kind == 0:
            start = base + offset
            span = range(start, start + size)
            if start + size > 32256 or addresses.intersection(span):
                raise ValueError(
                    "Overlapping records or firmware enters the Uno bootloader area. Export the application-only HEX."
                )
            addresses.update(span)
        elif kind == 1 and size == offset == 0:
            ended = True
        elif kind in (2, 4) and size == 2 and offset == 0:
            base = int.from_bytes(record[4:6], "big") << (4 if kind == 2 else 16)
        elif kind in (3, 5) and size == 4 and offset == 0:
            continue
        else:
            raise ValueError("Unsupported or malformed HEX record.")
    if not ended or 0 not in addresses:
        raise ValueError(
            "Expected an application image at address zero and an EOF record."
        )


def checked_bindings(values):
    values = dict(values)
    for key in ("site", "actuator"):
        if not re.fullmatch(r"[A-Za-z_][\w.-]*", values[key]):
            raise ValueError(
                f"Enter a robot {key} name, e.g. {'tool_range' if key == 'site' else 'shoulder_pan'}."
            )
    pins = [int(values[k]) for k in ("trigger_pin", "echo_pin", "pwm_pin")]
    if len(set(pins)) != 3 or any(p not in range(14) for p in pins):
        raise ValueError("Choose three different Uno digital pins (0–13).")
    if pins[-1] not in (3, 5, 6, 9, 10, 11):
        raise ValueError("Choose a PWM-capable output pin (3, 5, 6, 9, 10 or 11).")
    values.update(zip(("trigger_pin", "echo_pin", "pwm_pin"), pins))
    return values


def validate_asset(part, role, path):
    if path.stat().st_size > MAX_FILE:
        raise ValueError("Choose a file smaller than 2 MiB.")
    data = path.read_bytes()
    if not data:
        raise ValueError("This file is empty.")
    if role == "firmware" and part["kind"] == "board" and path.suffix.lower() == ".hex":
        check_hex(data)
    elif role == "source" and part["kind"] == "board" and path.suffix.lower() == ".ino":
        data.decode("utf-8-sig")
    elif role == "model" and part["kind"] == "board" and path.suffix.lower() == ".json":
        profile = json.loads(data)
        expected = json.loads((ROOT / part["model"]).read_bytes())
        if not isinstance(profile, dict) or any(
            profile.get(k) != v for k, v in expected.items()
        ):
            raise ValueError(
                "Choose a compatible board profile. See the bundled JSON for required fields."
            )
    elif role == "model" and part["kind"] == "sensor" and path.suffix.lower() == ".xml":
        sensor_template(data)
    else:
        raise ValueError("This file type is incompatible with the selected component.")
    return data


def sensor_template(data):
    root = ET.fromstring(data)
    sensor = root.find("sensor/rangefinder")
    if (
        root.tag != "mujoco"
        or [n.tag for n in root] != ["sensor"]
        or len(root[0]) != 1
        or sensor is None
        or len(sensor)
        or not sensor.get("site")
        or not sensor.get("name")
    ):
        raise ValueError(
            "Expected a <mujoco><sensor> fragment with one named, site-mounted rangefinder."
        )
    return root


class Workspace:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS picks(kind TEXT PRIMARY KEY, part TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS files(part TEXT, role TEXT, name TEXT, body BLOB,
                                                 PRIMARY KEY(part, role));
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS shopping_cart(
                    part_id TEXT PRIMARY KEY, from_catalogue INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS catalogue_parts(
                    id TEXT PRIMARY KEY, catalogue_url TEXT NOT NULL, bundle TEXT NOT NULL
                );
            """)

    def cart(self):
        return {
            row["part_id"]: bool(row["from_catalogue"])
            for row in self.db.execute("SELECT * FROM shopping_cart ORDER BY rowid")
        }

    def save_cart_part(self, part_id, from_catalogue=False):
        with self.db:
            self.db.execute(
                """INSERT INTO shopping_cart (part_id, from_catalogue) VALUES (?, ?)
                   ON CONFLICT(part_id) DO UPDATE SET from_catalogue = excluded.from_catalogue""",
                (part_id, from_catalogue),
            )

    def remove_cart_part(self, part_id):
        with self.db:
            self.db.execute("DELETE FROM shopping_cart WHERE part_id = ?", (part_id,))

    def save_catalogue_part(self, part_id, catalogue_url, bundle):
        if (
            not isinstance(bundle, dict)
            or bundle.get("format") != "pid-part/1"
            or bundle.get("id") != part_id
            or any(not isinstance(bundle.get(key), str) or not bundle[key]
                   for key in ("name", "kind", "version"))
        ):
            raise ValueError("The catalogue returned an invalid part bundle.")
        with self.db:
            self.db.execute(
                """INSERT INTO catalogue_parts (id, catalogue_url, bundle) VALUES (?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                   catalogue_url = excluded.catalogue_url, bundle = excluded.bundle""",
                (part_id, catalogue_url, json.dumps(bundle)),
            )

    def catalogue_parts(self):
        return {
            row["id"]: (row["catalogue_url"], json.loads(row["bundle"]))
            for row in self.db.execute("SELECT * FROM catalogue_parts ORDER BY id")
        }

    def picks(self):
        return dict(self.db.execute("SELECT kind, part FROM picks"))

    def select(self, part_id):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO picks VALUES (?,?)",
                (CATALOG[part_id]["kind"], part_id),
            )

    def remove(self, kind):
        with self.db:
            self.db.execute("DELETE FROM picks WHERE kind=?", (kind,))

    def bindings(self):
        row = self.db.execute(
            "SELECT value FROM settings WHERE key='bindings'"
        ).fetchone()
        return dict(DEFAULT_BINDINGS) if row is None else json.loads(row[0])

    def scene_target(self):
        row = self.db.execute(
            "SELECT value FROM settings WHERE key='target'"
        ).fetchone()
        return row[0] if row else "bench"

    def save_bindings(self, values, target=None):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO settings VALUES ('bindings',?)",
                (json.dumps(checked_bindings(values)),),
            )

            if target is not None:
                self.db.execute(
                    "INSERT OR REPLACE INTO settings VALUES ('target',?)", (target,)
                )

    def asset(self, part_id, role):
        row = self.db.execute(
            "SELECT name, body FROM files WHERE part=? AND role=?", (part_id, role)
        ).fetchone()
        if row:
            return tuple(row)
        if role == "model":
            path = ROOT / CATALOG[part_id]["model"]
            return path.name, path.read_bytes()
        return None

    def attach(self, part_id, role, path):
        data = validate_asset(CATALOG[part_id], role, path)
        with self.db:
            if role == "source" and self.asset(part_id, "source") != (path.name, data):
                self.db.execute(
                    "DELETE FROM files WHERE part=? AND role='firmware'", (part_id,)
                )
            self.db.execute(
                "INSERT OR REPLACE INTO files VALUES (?,?,?,?)",
                (part_id, role, path.name, data),
            )

    def attach_build(self, part_id, source, firmware):
        part = CATALOG[part_id]
        files = [
            (part_id, role, path.name, validate_asset(part, role, path))
            for role, path in (("source", source), ("firmware", firmware))
        ]
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", files)

    def load_example(self, target="bench"):
        folder = ROOT / "examples" / "RangeControl"
        files = []
        for role, name in (
            ("source", "RangeControl.ino"),
            ("firmware", "RangeControl.ino.hex"),
        ):
            body = validate_asset(CATALOG["uno-r3"], role, folder / name)
            files.append(("uno-r3", role, name, body))
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO picks VALUES (?,?)",
                [("board", "uno-r3"), ("sensor", "hc-sr04")],
            )
            self.db.execute(
                "DELETE FROM files WHERE part IN ('uno-r3','hc-sr04') AND role='model'"
            )
            self.db.executemany("INSERT OR REPLACE INTO files VALUES (?,?,?,?)", files)
            self.db.execute(
                "INSERT OR REPLACE INTO settings VALUES ('target',?)", (target,)
            )
            values = dict(
                DEFAULT_BINDINGS,
                actuator="gripper" if target == "so101" else "probe_target",
            )
            self.db.execute(
                "INSERT OR REPLACE INTO settings VALUES ('bindings',?)",
                (json.dumps(values),),
            )

    def export(self, destination, target=None, *, include_runner=True, robot=None):
        target = target or self.scene_target()
        if target not in {"bench", "so101"}:
            raise ValueError("Unknown export scene.")
        # A transaction keeps configuration and assets consistent across multiple app windows.
        with self.db:
            self.db.execute("BEGIN")
            picks = self.picks()
            if set(picks) != {"board", "sensor"}:
                raise ValueError(
                    "Add a microcontroller and a sensor to the assembly first."
                )
            bindings = checked_bindings(self.bindings())
            if not self.asset(picks["board"], "firmware"):
                raise ValueError(
                    "Attach the compiled .hex file to the selected microcontroller."
                )
            manifest = {
                "schema_version": 1,
                "scene": robot.source.stem if robot else target,
                "engine": {
                    "cpu": "avr8js@0.21.1",
                    "sensor": "PICSimLab HC-SR04 @ cbc638a5",
                },
                "bindings": bindings,
                "components": {},
                "pwm_mapping": "linear_duty_to_actuator_ctrlrange",
                "sensor_behavior": CATALOG[picks["sensor"]]["behavior"],
            }
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
                for kind, part_id in picks.items():
                    part = CATALOG[part_id]
                    entry = {
                        "id": part_id,
                        "version": part["version"],
                        "source": part["source"],
                        "assets": {},
                    }
                    manifest["components"][kind] = entry
                    for role in ("model", "firmware", "source"):
                        asset = self.asset(part_id, role)
                        if not asset:
                            continue
                        name, body = asset
                        if kind == "sensor" and role == "model":
                            root = sensor_template(body)
                            root.find("sensor/rangefinder").set(
                                "site", bindings["site"]
                            )
                            body = ET.tostring(root, encoding="utf-8")
                            fragment = body
                        member = f"{kind}/{role}/{name}"
                        bundle.writestr(member, body)
                        entry["assets"][role] = {
                            "path": member,
                            "sha256": hashlib.sha256(body).hexdigest(),
                        }
                add_project(
                    bundle,
                    manifest,
                    fragment,
                    target,
                    include_runner=include_runner,
                    robot=robot,
                )
                bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
            temp = Path(tmp.name)
        try:
            temp.write_bytes(buffer.getvalue())
            os.replace(temp, destination)
        finally:
            temp.unlink(missing_ok=True)
