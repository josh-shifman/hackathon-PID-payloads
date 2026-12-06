"""Projects (KiCad-style Home screen) and the IDE tab's Run in MuJoCo flow."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import projects

ROOT = Path(__file__).resolve().parent
FIXTURE = (ROOT / "examples" / "RangeControl" / "RangeControl.ino.hex").read_bytes()


class ProjectFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data = patch.object(projects, "DATA_DIR", self.tmp / "data")
        self.data.start()
        self.addCleanup(self.data.stop)

    def test_create_open_and_recent(self):
        project = projects.create_project(self.tmp, "Line follower")
        self.assertEqual(project.file, (self.tmp / "Line follower" / "Line follower.pidproj").resolve())
        self.assertEqual(json.loads(project.file.read_text())["format"], "pid-project/1")
        self.assertEqual(projects.open_project(project.folder).name, "Line follower")
        self.assertEqual(project.sketch_folder("uno-r3"), project.folder / "sketches" / "uno-r3")

        other = projects.create_project(self.tmp, "Arm")
        projects.remember(project)
        projects.remember(other)
        self.assertEqual([e["name"] for e in projects.recent_projects()], ["Arm", "Line follower"])
        projects.remember(project)  # reopening moves it to the top
        self.assertEqual([e["name"] for e in projects.recent_projects()], ["Line follower", "Arm"])
        projects.forget(str(other.file))
        self.assertEqual([e["name"] for e in projects.recent_projects()], ["Line follower"])

    def test_bad_names_and_existing_folders(self):
        with self.assertRaises(ValueError):
            projects.create_project(self.tmp, "  ")
        self.assertEqual(projects.safe_name("my/robot:v2"), "myrobotv2")
        projects.create_project(self.tmp, "Taken")
        with self.assertRaises(ValueError):
            projects.create_project(self.tmp, "Taken")
        self.assertEqual(projects.unique_name(self.tmp, "Taken"), "Taken 2")

    def test_not_a_project(self):
        (self.tmp / "empty").mkdir()
        with self.assertRaises(ValueError):
            projects.open_project(self.tmp / "empty")
        bad = self.tmp / "bad.pidproj"
        bad.write_text(json.dumps({"format": "something-else"}))
        with self.assertRaises(ValueError):
            projects.open_project(bad)

    def test_missing_projects_drop_out_of_recent(self):
        project = projects.create_project(self.tmp, "Gone")
        projects.remember(project)
        project.file.unlink()
        self.assertEqual(projects.recent_projects(), [])


class ShellTests(unittest.TestCase):
    """Home screen → project with its own workspace → back to Home."""

    def test_open_project_close_and_reopen(self):
        import tkinter as tk

        import app

        tmp = Path(tempfile.mkdtemp())
        with patch.object(projects, "DATA_DIR", tmp / "data"):
            root = tk.Tk()
            try:
                shell = app.Shell(root)
                shell.show_home()
                self.assertEqual(root.title(), "Actuate  /  Projects")

                first = projects.create_project(tmp, "First")
                shell.open_project(first)
                root.update()
                lib = shell.library
                self.assertEqual(root.title(), "Actuate  /  First")
                self.assertEqual(
                    [lib.tabs.tab(t, "text") for t in lib.tabs.tabs()],
                    ["Workflow", "Component library", "Simulation", "IDE", "Alloy Run Review"],
                )
                self.assertEqual(lib.tabs.select(), str(lib.workflow))
                from types import SimpleNamespace

                robot = tmp / "Robot with spaces.xml"
                robot.write_text(
                    '<mujoco><worldbody><geom type="sphere" size="0.1"/></worldbody></mujoco>',
                    encoding="utf-8",
                )
                self.assertEqual(
                    lib.workflow.drop_file(SimpleNamespace(data="{unsupported.step}")),
                    "refuse_drop",
                )
                self.assertEqual(lib.tabs.select(), str(lib.workflow))
                self.assertEqual(
                    lib.workflow.drop_file(SimpleNamespace(data="{" + str(robot) + "}")),
                    "copy",
                )
                self.assertEqual(lib.simulation.doc.source, robot.resolve())
                self.assertEqual(lib.tabs.select(), str(lib.simulation))
                workflow_button = next(
                    widget
                    for container in root.winfo_children()
                    for widget in container.winfo_children()
                    if widget.winfo_class() == "TButton"
                    and widget.cget("text") == "Back to Workflow"
                )
                workflow_button.invoke()
                self.assertEqual(lib.tabs.select(), str(lib.workflow))
                lib.store.select("uno-r3")
                self.assertTrue(first.workspace.is_file())

                lib.close_project()
                root.update()
                self.assertIsNone(shell.library)
                self.assertEqual(root.title(), "Actuate  /  Projects")
                self.assertEqual([e["name"] for e in projects.recent_projects()], ["First"])

                # A second project has its own, separate workspace.
                second = projects.create_project(tmp, "Second")
                shell.open_project(second)
                root.update()
                self.assertEqual(shell.library.store.picks(), {})
                shell.library.close_project()

                shell.open_path(first.file)
                root.update()
                self.assertEqual(shell.library.store.picks(), {"board": "uno-r3"})
                self.assertEqual(shell.library.tabs.select(), str(shell.library.workflow))
                self.assertEqual(shell.library.simulation.doc.source, robot.resolve())
            finally:
                if shell.library:
                    shell.library.close_project()
                root.destroy()


class RunInMujocoTests(unittest.TestCase):
    """The IDE tab compiles the sketch, attaches it to the project and runs it in Simulation."""

    def test_compiled_firmware_is_attached_and_run(self):
        import tkinter as tk

        import app

        tmp = Path(tempfile.mkdtemp())
        with patch.object(projects, "DATA_DIR", tmp / "data"):
            root = tk.Tk()
            project = projects.create_project(tmp, "Runs")
            lib = app.Library(root, app.Workspace(project.workspace), project=project)
            try:
                lib.store.select("uno-r3")
                lib.store.select("hc-sr04")
                lib.refresh()
                self.assertEqual(str(lib.editor.run.cget("state")), "normal")  # no embedded VS Code needed

                with patch("shutil.which", return_value=None):
                    lib.editor.test()
                self.assertIn("arduino-cli", lib.editor.note.get())

                sketch = lib.editor.prepare_sketch()
                self.assertEqual(sketch.parent, project.folder / "sketches" / "uno-r3")
                if lib.editor.buffer is not None:
                    lib.tabs.select(lib.editor)
                    root.update()
                    lib.tabs.select(lib.workflow)
                    root.update()
                    other = project.sketch_folder("second-controller") / "Pins.h"
                    other.parent.mkdir()
                    other.write_text("const int pin = 7; // trigger", encoding="utf-8")
                    lib.tabs.select(lib.editor)
                    root.update()
                    editor = lib.editor
                    item = next(item for item, path in editor.file_paths.items() if path == other)
                    editor.files.selection_set(item)
                    root.update()
                    self.assertEqual(editor.open_file, other)
                    self.assertTrue(editor.buffer.tag_ranges("comment"))
                    self.assertTrue(editor.buffer.tag_ranges("keyword"))
                    editor.buffer.replace("1.0", "end-1c", "const int pin = 8;")
                    editor.files.focus_force()
                    root.update()
                    editor.files.event_generate("<Command-s>")
                    self.assertEqual(other.read_text(encoding="utf-8"), "const int pin = 8;")
                    size = editor.font_size
                    editor.files.event_generate("<Command-equal>")
                    self.assertEqual(editor.font_size, size + 1)
                    editor.files.event_generate("<Command-minus>")
                    self.assertEqual(editor.font_size, size)
                    editor.files.selection_set(next(
                        item for item, path in editor.file_paths.items() if path == sketch
                    ))
                    root.update()
                    self.assertEqual(other.read_text(encoding="utf-8"), "const int pin = 8;")
                    self.assertEqual(editor.open_file, sketch)
                assembly = lib.editor.build_assembly()
                original_site = lib.binding_fields["site"].get()
                with patch.object(lib.simulation, "run_on_robot") as run:
                    lib.binding_fields["site"].set("new_site")
                    lib.editor.run_compiled(sketch.read_bytes(), FIXTURE, assembly)
                    run.assert_not_called()
                    self.assertIsNone(lib.store.asset("uno-r3", "firmware"))
                    self.assertIn("changed during the build", lib.editor.note.get())
                    lib.binding_fields["site"].set(original_site)
                    lib.editor.run_compiled(sketch.read_bytes(), FIXTURE, assembly)
                run.assert_called_once()
                self.assertEqual(lib.store.asset("uno-r3", "firmware")[1], FIXTURE)
                self.assertEqual(lib.tabs.select(), str(lib.simulation))
            finally:
                lib.editor.close()
                root.destroy()
                lib.store.db.close()


if __name__ == "__main__":
    unittest.main()
