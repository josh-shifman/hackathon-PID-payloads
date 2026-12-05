"""Projects, KiCad style: each project is a folder with a project file and its own data.

    My robot/
    ├── My robot.pidproj      project file (name, dates) – double-click target / "Open project"
    ├── workspace.sqlite3     the robot, parts, wiring and firmware for this project
    └── sketches/<board>/     the firmware sketch edited in the VS Code tab

The app remembers recently opened projects in its data folder.
"""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

FORMAT = "pid-project/1"
SUFFIX = ".pidproj"
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PID Payloads"
LEGACY_WORKSPACE = DATA_DIR / "library.sqlite3"  # the single workspace used before projects existed
MAX_RECENT = 12


def default_folder() -> Path:
    documents = Path.home() / "Documents"
    return (documents if documents.is_dir() else Path.home()) / "PID Payloads projects"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Project:
    """An open project: its folder, file and where its data lives."""

    def __init__(self, file: Path):
        self.file = Path(file).resolve()
        self.folder = self.file.parent
        data = json.loads(self.file.read_text("utf-8"))
        if data.get("format") != FORMAT:
            raise ValueError(f"{self.file.name} isn't a PID Payloads project file.")
        self.name = data.get("name") or self.file.stem
        self.data = data

    @property
    def workspace(self) -> Path:
        return self.folder / "workspace.sqlite3"

    def sketch_folder(self, board: str) -> Path:
        return self.folder / "sketches" / board

    def touch(self) -> None:
        self.data["opened"] = _now()
        self.file.write_text(json.dumps(self.data, indent=2), "utf-8")


def safe_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip().strip(".")
    if not cleaned:
        raise ValueError("Give the project a name.")
    return cleaned[:80]


def create_project(parent: Path, name: str) -> Project:
    """Make a new project folder <parent>/<name>/ with its project file."""
    name = safe_name(name)
    folder = Path(parent) / name
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"A folder called “{name}” already exists in {parent}. Choose another name.")
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{name}{SUFFIX}"
    file.write_text(json.dumps({"format": FORMAT, "name": name, "created": _now(), "opened": _now()}, indent=2), "utf-8")
    return Project(file)


def unique_name(parent: Path, base: str) -> str:
    name, n = base, 2
    while (Path(parent) / name).exists():
        name, n = f"{base} {n}", n + 1
    return name


def open_project(path: Path) -> Project:
    """Open a project from its .pidproj file or its folder."""
    path = Path(path)
    if path.is_dir():
        files = sorted(path.glob(f"*{SUFFIX}"))
        if not files:
            raise ValueError(f"No {SUFFIX} project file in {path}.")
        path = files[0]
    return Project(path)


# ---------- recent projects ----------

def _recent_file() -> Path:
    return DATA_DIR / "recent_projects.json"


def recent_projects() -> list[dict]:
    """Recently opened projects that still exist, newest first."""
    try:
        entries = json.loads(_recent_file().read_text("utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in entries if isinstance(e, dict) and Path(e.get("file", "")).is_file()]


def remember(project: Project) -> None:
    entries = [e for e in recent_projects() if Path(e["file"]) != project.file]
    entries.insert(0, {"file": str(project.file), "name": project.name, "opened": _now()})
    _recent_file().parent.mkdir(parents=True, exist_ok=True)
    _recent_file().write_text(json.dumps(entries[:MAX_RECENT], indent=2), "utf-8")


def forget(file: str) -> None:
    entries = [e for e in recent_projects() if e["file"] != file]
    _recent_file().parent.mkdir(parents=True, exist_ok=True)
    _recent_file().write_text(json.dumps(entries, indent=2), "utf-8")


def import_legacy_workspace(parent: Path) -> Project | None:
    """Turn the pre-projects workspace (one shared library.sqlite3) into a project, once."""
    if not LEGACY_WORKSPACE.is_file():
        return None
    project = create_project(parent, unique_name(parent, "My previous workspace"))
    project.workspace.write_bytes(LEGACY_WORKSPACE.read_bytes())
    return project
