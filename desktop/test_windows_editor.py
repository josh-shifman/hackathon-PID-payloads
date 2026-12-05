"""Regression coverage for the embedded Windows editor's trust/reload flow."""

import os
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import Mock, patch

from editor_pane import EditorPane, reserve_code_profile


@unittest.skipUnless(os.name == "nt", "Windows embedded VS Code host")
class WindowsEditorTests(unittest.TestCase):
    def test_trust_profile_survives_reopen_and_separates_concurrent_sessions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
            sketch = Path(tmp) / "Robot.ino"
            profile, lease = reserve_code_profile(sketch)
            with lease:
                second, simultaneous = reserve_code_profile(sketch)
                with simultaneous:
                    self.assertNotEqual(second, profile)
            reopened, lease = reserve_code_profile(sketch)
            with lease:
                self.assertEqual(reopened, profile)

    def test_return_to_sketch_selects_file_in_same_instance(self):
        pane = Mock()
        pane.sketch = Path("Robot.ino")
        pane.code_profile = Path("profile")
        pane.process.args = ["Code.exe"]
        with patch("editor_pane.start_code") as launch, patch("editor_pane.focus_code") as focus:
            EditorPane.open_sketch(pane)
        launch.assert_called_once_with("Code.exe", pane.code_profile, "--reuse-window", str(pane.sketch))
        focus.assert_called_once_with(pane.hwnd, pane.host)
        pane.close.assert_not_called()

    def test_workbench_replacement_reconnects_without_closing_the_editor(self):
        pane = Mock()
        pane.events = Queue()
        pane.process.poll.return_value = None
        pane.deadline = None
        with (
            patch("editor_pane.is_docked", return_value=False),
            patch("editor_pane.embed_window", side_effect=[None, 27]) as dock,
            patch("editor_pane.focus_code") as focus,
        ):
            EditorPane.poll(pane)
            self.assertIsNone(pane.hwnd)
            EditorPane.poll(pane)
        self.assertEqual(pane.hwnd, 27)
        self.assertEqual(dock.call_count, 2)
        focus.assert_called_once_with(27, pane.host)
        pane.close.assert_not_called()
