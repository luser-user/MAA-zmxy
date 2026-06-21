import json
import tempfile
import unittest
from pathlib import Path

from tools.ci.download_deps import build_download_command
from tools.ci.validate_agent_artifact import (
    validate_interface,
    validate_wheel_set,
)


class DownloadDependencyTests(unittest.TestCase):
    def test_windows_x64_download_tags(self):
        command = build_download_command(
            python_executable=Path("python.exe"),
            requirements=Path("requirements.txt"),
            destination=Path("install/deps"),
            target_os="win",
            arch="x86_64",
        )

        self.assertIn("win_amd64", command)
        self.assertIn("cp312", command)
        self.assertIn("--only-binary=:all:", command)

    def test_windows_arm64_download_tags(self):
        command = build_download_command(
            python_executable=Path("python.exe"),
            requirements=Path("requirements.txt"),
            destination=Path("install/deps"),
            target_os="win",
            arch="aarch64",
        )

        self.assertIn("win_arm64", command)

    def test_linux_arm64_download_tags(self):
        command = build_download_command(
            python_executable=Path("python3"),
            requirements=Path("requirements.txt"),
            destination=Path("install/deps"),
            target_os="linux",
            arch="aarch64",
        )

        self.assertIn("manylinux_2_31_aarch64", command)
        self.assertIn("manylinux2014_aarch64", command)

    def test_unsupported_download_target_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported dependency target"):
            build_download_command(
                python_executable=Path("python3"),
                requirements=Path("requirements.txt"),
                destination=Path("install/deps"),
                target_os="macos",
                arch="x86_64",
            )

    def test_wheel_validation_requires_full_maa_dependency_set(self):
        with tempfile.TemporaryDirectory() as directory:
            deps = Path(directory)
            (deps / "maafw-5.10.4-py3-none-any.whl").write_bytes(b"")

            with self.assertRaisesRegex(RuntimeError, "maaagentbinary"):
                validate_wheel_set(deps, "win", "x86_64")

    def test_wheel_validation_rejects_wrong_platform(self):
        with tempfile.TemporaryDirectory() as directory:
            deps = Path(directory)
            for wheel in (
                "maafw-5.10.4-py3-none-any.whl",
                "maaagentbinary-1.0.0-cp312-cp312-win_arm64.whl",
                "numpy-2.3.0-cp312-cp312-win_amd64.whl",
                "strenum-0.4.15-py3-none-any.whl",
            ):
                (deps / wheel).write_bytes(b"")

            with self.assertRaisesRegex(RuntimeError, "win/x86_64"):
                validate_wheel_set(deps, "win", "x86_64")

    def test_wheel_validation_accepts_complete_target_set(self):
        with tempfile.TemporaryDirectory() as directory:
            deps = Path(directory)
            for wheel in (
                "maafw-5.10.4-py3-none-any.whl",
                "maaagentbinary-1.0.0-cp312-cp312-win_amd64.whl",
                "numpy-2.3.0-cp312-cp312-win_amd64.whl",
                "strenum-0.4.15-py3-none-any.whl",
            ):
                (deps / wheel).write_bytes(b"")

            validate_wheel_set(deps, "win", "x86_64")

    def test_windows_interface_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text(
                json.dumps(
                    {
                        "agent": {
                            "child_exec": "./python/python.exe",
                            "child_args": ["-u", "./agent/main.py"],
                        }
                    }
                ),
                encoding="utf-8",
            )

            validate_interface(root, "win")

    def test_interface_validation_rejects_wrong_exec(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text(
                json.dumps(
                    {
                        "agent": {
                            "child_exec": "python",
                            "child_args": ["-u", "./agent/main.py"],
                        }
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(RuntimeError, "Unexpected child_exec"):
                validate_interface(root, "linux")


if __name__ == "__main__":
    unittest.main()
