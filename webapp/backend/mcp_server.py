"""MCP server: lets an AI agent (Claude Code, etc.) use the parts catalogue.

Tools: search parts, read a part, get everything needed to simulate it (model + behaviour
+ profile), list its sensor profiles, and inspect it in MuJoCo.

Run (the catalogue server must be running):
    cd webapp/backend && uv run python mcp_server.py
Register with Claude Code from the repository root:
    claude mcp add pid-catalogue -- uv run --directory webapp/backend python mcp_server.py
Set CATALOGUE_URL to use a catalogue other than http://localhost:8000.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from mcp.server.mcpserver import MCPServer

BASE = os.environ.get("CATALOGUE_URL", "http://localhost:8000").rstrip("/")

server = MCPServer(
    name="pid-catalogue",
    instructions=(
        "PID Payloads parts catalogue: simulation-ready robot parts for MuJoCo. Use search_parts to find "
        "sensors, boards, motors and other parts; get_part_bundle returns a part's MuJoCo model plus the "
        "behaviour numbers (noise, range, torque) to use instead of guessing. Attach models to a robot with "
        "mujoco.MjSpec.attach at a mount site. Parts marked 'Example data' have placeholder numbers."
    ),
)


def call(path: str):
    try:
        with urllib.request.urlopen(BASE + path, timeout=20) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as err:
        detail = json.loads(err.read() or b"{}").get("detail", err.reason)
        raise ValueError(f"Catalogue error: {detail}") from err
    except urllib.error.URLError as err:
        raise ValueError(f"Can't reach the catalogue at {BASE}. Is the server running?") from err


def summary(part: dict) -> dict:
    return {
        "id": part["id"], "name": part["name"], "kind": part["kind"], "subtitle": part["subtitle"],
        "has_mujoco_model": bool(part.get("model_url")), "price_ranges": part.get("price_ranges", []),
        "rating": part.get("rating"), "example_data": (part.get("provenance") or "").startswith("Dummy"),
    }


@server.tool()
def search_parts(query: str = "", kind: str = "") -> list[dict]:
    """Find parts in the catalogue. `query` searches names (e.g. "ultrasonic", "servo");
    `kind` filters by type: sensor, board, motor, actuator, wheel, driver, material, hardware, computer."""
    params = {k: v for k, v in {"q": query, "kind": kind}.items() if v}
    return [summary(p) for p in call("/api/parts" + ("?" + urllib.parse.urlencode(params) if params else ""))]


@server.tool()
def get_part(part_id: str) -> dict:
    """Full details of one part: specs, simulation behaviour, vendors with prices, ratings,
    and the result of its MuJoCo model check."""
    part = call(f"/api/parts/{urllib.parse.quote(part_id)}")
    return {k: part[k] for k in ("id", "name", "kind", "subtitle", "description", "specs", "behavior", "vendors",
                                 "price_ranges", "rating", "review_count", "model_file", "model_check", "provenance")}


@server.tool()
def get_part_bundle(part_id: str) -> dict:
    """Everything needed to simulate a part: its MuJoCo model (model_content, MJCF XML or a
    board profile JSON), behaviour numbers and its newest sensor profile."""
    return call(f"/api/parts/{urllib.parse.quote(part_id)}/bundle")


@server.tool()
def list_profiles(part_id: str) -> list[dict]:
    """Sensor profiles for a part: the default one from the part data, then tuned versions
    people saved (noise, range, delay, update rate, dropouts, bias...)."""
    return [{k: p[k] for k in ("id", "name", "author", "params")} for p in call(f"/api/parts/{urllib.parse.quote(part_id)}/profiles")]


@server.tool()
def inspect_part(part_id: str) -> dict:
    """Mount the part on a test robot in MuJoCo and report its sensors (with their readings
    and directions), joints and actuators. Useful to check a part before using it."""
    scene = call(f"/api/parts/{urllib.parse.quote(part_id)}/inspect")
    return {
        "sensors": [{k: s.get(k) for k in ("name", "type", "reading", "site", "dir", "cone_deg")} for s in scene["sensors"]],
        "joints": [{k: j[k] for k in ("name", "type", "axis", "range", "limited")} for j in scene["joints"]],
        "actuators": scene["actuators"],
        "mujoco_version": scene["mujoco_version"],
    }


if __name__ == "__main__":
    server.run("stdio")
