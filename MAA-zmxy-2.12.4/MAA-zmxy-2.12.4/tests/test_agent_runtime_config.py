import tempfile
import unittest
from pathlib import Path

from tools.agent_runtime_config import (
    configure_packaged_agent,
    validate_packaged_agent_layout,
)


class ConfigurePackagedAgentTests(unittest.TestCase):
    def _interface(self):
        return {
            "version": "DEBUG",
            "agent": {
                "child_exec": "python",
                "child_args": ["-u", "./../agent/main.py"],
            },
        }

    def test_windows_uses_bundled_python(self):
        interface = configure_packaged_agent(self._interface(), "win")

        self.assertEqual(interface["agent"]["child_exec"], "./python/python.exe")
        self.assertEqual(
            interface["agent"]["child_args"],
            ["-u", "./agent/main.py"],
        )

    def test_linux_uses_python3(self):
        interface = configure_packaged_agent(self._interface(), "linux")

        self.assertEqual(interface["agent"]["child_exec"], "python3")
        self.assertEqual(
            interface["agent"]["child_args"],
            ["-u", "./agent/main.py"],
        )

    def test_unscoped_platform_keeps_existing_executable(self):
        interface = configure_packaged_agent(self._interface(), "macos")

        self.assertEqual(interface["agent"]["child_exec"], "python")
        self.assertEqual(
            interface["agent"]["child_args"],
            ["-u", "./agent/main.py"],
        )


class ValidatePackagedAgentLayoutTests(unittest.TestCase):
    def _write_common_layout(self, root):
        (root / "agent").mkdir()
        (root / "agent" / "main.py").write_text("", encoding="utf-8")
        (root / "requirements.txt").write_text(
            "maafw==v5.10.4\n",
            encoding="utf-8",
        )

    def test_windows_accepts_complete_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_common_layout(root)
            (root / "python").mkdir()
            (root / "python" / "python.exe").write_bytes(b"")
            (root / "deps").mkdir()
            (root / "deps" / "maafw.whl").write_bytes(b"")

            validate_packaged_agent_layout(root, "win")

    def test_linux_accepts_complete_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_common_layout(root)
            (root / "deps").mkdir()
            (root / "deps" / "maafw.whl").write_bytes(b"")

            validate_packaged_agent_layout(root, "linux")

    def test_missing_common_files_are_reported_as_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            with self.assertRaises(FileNotFoundError) as context:
                validate_packaged_agent_layout(root, "macos")

            message = str(context.exception)
            self.assertIn("agent/main.py", message)
            self.assertIn("requirements.txt", message)
            self.assertNotIn(str(root), message)

    def test_windows_requires_python_and_wheels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_common_layout(root)

            with self.assertRaises(FileNotFoundError) as context:
                validate_packaged_agent_layout(root, "win")

            message = str(context.exception)
            self.assertIn("python/python.exe", message)
            self.assertIn("deps", message)

    def test_linux_requires_at_least_one_wheel(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_common_layout(root)
            (root / "deps").mkdir()

            with self.assertRaisesRegex(FileNotFoundError, "deps"):
                validate_packaged_agent_layout(root, "linux")

    def test_wheel_named_directory_does_not_satisfy_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_common_layout(root)
            (root / "deps" / "fake.whl").mkdir(parents=True)

            with self.assertRaisesRegex(FileNotFoundError, "deps"):
                validate_packaged_agent_layout(root, "linux")

    def test_packaged_layout_rejects_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_common_layout(root)
            (root / ".venv").mkdir()

            with self.assertRaisesRegex(RuntimeError, r"\.venv"):
                validate_packaged_agent_layout(root, "macos")


if __name__ == "__main__":
    unittest.main()
