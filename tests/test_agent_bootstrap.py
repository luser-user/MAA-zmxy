import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import bootstrap
import main as agent_main


class AgentRuntimeModeTests(unittest.TestCase):
    def test_development_layout_uses_project_venv_on_all_platforms(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "system-python" / "python.exe"

            for platform_name in ("win32", "linux"):
                with self.subTest(platform_name=platform_name):
                    self.assertTrue(
                        bootstrap.should_use_project_venv(
                            root,
                            platform_name=platform_name,
                            executable=executable,
                        )
                    )

    def test_packaged_windows_skips_venv_for_resolved_bundled_python(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text("{}", encoding="utf-8")
            executable = root / "python" / ".." / "python" / "python.exe"

            self.assertFalse(
                bootstrap.should_use_project_venv(
                    root,
                    platform_name="win32",
                    executable=executable,
                )
            )

    def test_packaged_windows_rejects_non_bundled_python_with_both_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text("{}", encoding="utf-8")
            bundled_python = (root / "python" / "python.exe").resolve()
            executable = (root / "system-python" / "python.exe").resolve()

            with self.assertRaises(RuntimeError) as context:
                bootstrap.should_use_project_venv(
                    root,
                    platform_name="win32",
                    executable=executable,
                )

            message = str(context.exception)
            self.assertIn("bundled Python", message)
            self.assertIn(str(bundled_python), message)
            self.assertIn(str(executable), message)

    def test_packaged_windows_preserves_diagnostic_when_root_resolve_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text("{}", encoding="utf-8")
            bundled_python = root / "python" / "python.exe"
            executable = root / "system-python" / "python.exe"
            original_resolve = Path.resolve

            for error_type in (OSError, RuntimeError):
                with self.subTest(error_type=error_type.__name__):

                    def resolve_with_root_failure(path, *args, **kwargs):
                        if path == root:
                            raise error_type("project root resolve failed")
                        return original_resolve(path, *args, **kwargs)

                    with mock.patch.object(
                        Path,
                        "resolve",
                        autospec=True,
                        side_effect=resolve_with_root_failure,
                    ):
                        with self.assertRaises(RuntimeError) as context:
                            bootstrap.should_use_project_venv(
                                root,
                                platform_name="win32",
                                executable=executable,
                            )

                    message = str(context.exception)
                    self.assertIn("bundled Python", message)
                    self.assertIn(str(bundled_python), message)
                    self.assertIn(str(executable), message)

    def test_packaged_windows_preserves_diagnostic_when_path_resolves_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text("{}", encoding="utf-8")
            bundled_python = root / "python" / "python.exe"
            executable = root / "system-python" / "python.exe"
            original_resolve = Path.resolve

            def resolve_with_interpreter_failures(path, *args, **kwargs):
                if path == bundled_python:
                    raise OSError("bundled Python resolve failed")
                if path == executable:
                    raise RuntimeError("current executable resolve failed")
                return original_resolve(path, *args, **kwargs)

            with mock.patch.object(
                Path,
                "resolve",
                autospec=True,
                side_effect=resolve_with_interpreter_failures,
            ):
                with self.assertRaises(RuntimeError) as context:
                    bootstrap.should_use_project_venv(
                        root,
                        platform_name="win32",
                        executable=executable,
                    )

            message = str(context.exception)
            self.assertIn("bundled Python", message)
            self.assertIn(str(bundled_python), message)
            self.assertIn(str(executable), message)

    def test_packaged_linux_uses_project_venv(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text("{}", encoding="utf-8")

            self.assertTrue(
                bootstrap.should_use_project_venv(
                    root,
                    platform_name="linux",
                    executable=Path("/usr/bin/python3"),
                )
            )


class AgentMainBootstrapTests(unittest.TestCase):
    def test_main_uses_project_venv_when_runtime_mode_requires_it(self):
        current_file = AGENT_DIR / "main.py"

        with mock.patch.object(agent_main, "_configure_stdio"), mock.patch.object(
            agent_main,
            "_configure_project_root",
            return_value=(current_file, ROOT),
        ), mock.patch.object(
            agent_main,
            "should_use_project_venv",
            return_value=True,
        ) as should_use, mock.patch.object(
            agent_main,
            "ensure_venv_and_relaunch_if_needed",
            side_effect=RuntimeError("venv bootstrap reached"),
        ) as ensure_venv, mock.patch.object(
            sys,
            "argv",
            ["main.py", "socket-id"],
        ):
            with self.assertRaisesRegex(RuntimeError, "venv bootstrap reached"):
                agent_main.main()

        should_use.assert_called_once_with(ROOT)
        ensure_venv.assert_called_once_with(ROOT, current_file)

    def test_main_skips_project_venv_before_importing_maa(self):
        current_file = AGENT_DIR / "main.py"
        original_import = __import__

        def stop_at_maa_import(name, *args, **kwargs):
            if name.startswith("maa"):
                raise RuntimeError("Maa import reached")
            return original_import(name, *args, **kwargs)

        with mock.patch.object(agent_main, "_configure_stdio"), mock.patch.object(
            agent_main,
            "_configure_project_root",
            return_value=(current_file, ROOT),
        ), mock.patch.object(
            agent_main,
            "should_use_project_venv",
            return_value=False,
        ) as should_use, mock.patch.object(
            agent_main,
            "ensure_venv_and_relaunch_if_needed",
        ) as ensure_venv, mock.patch.object(
            sys,
            "argv",
            ["main.py", "socket-id"],
        ), mock.patch(
            "builtins.__import__",
            side_effect=stop_at_maa_import,
        ):
            with self.assertRaisesRegex(RuntimeError, "Maa import reached"):
                agent_main.main()

        should_use.assert_called_once_with(ROOT)
        ensure_venv.assert_not_called()


if __name__ == "__main__":
    unittest.main()
