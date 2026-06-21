import subprocess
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


class AgentRuntimeHealthProbeTests(unittest.TestCase):
    def test_runtime_probe_rejects_partial_install_with_only_top_level_maa(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            maa_dir = root / "maa"
            maa_dir.mkdir()
            (maa_dir / "__init__.py").write_text("", encoding="utf-8")

            plain_import = subprocess.run(
                [sys.executable, "-c", "import maa"],
                cwd=root,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )

            self.assertEqual(plain_import.returncode, 0)
            self.assertFalse(
                bootstrap._agent_runtime_is_healthy(Path(sys.executable), root)
            )

    def test_runtime_probe_loads_exact_agent_runtime_quietly(self):
        python_executable = Path(sys.executable)

        with mock.patch.object(
            bootstrap.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0),
        ) as run:
            self.assertTrue(
                bootstrap._agent_runtime_is_healthy(python_executable, ROOT)
            )

        run.assert_called_once()
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:2], [str(python_executable), "-c"])
        probe = cmd[2]
        self.assertIn("from maa.agent.agent_server import AgentServer", probe)
        self.assertIn("from maa.tasker import Tasker", probe)
        self.assertIn("from maa.toolkit import Toolkit", probe)
        self.assertIn("from maa.library import Library", probe)
        self.assertIn("Library.agent_server()", probe)
        self.assertEqual(run.call_args.kwargs["cwd"], ROOT)
        self.assertIs(run.call_args.kwargs["stdout"], subprocess.DEVNULL)
        self.assertIs(run.call_args.kwargs["stderr"], subprocess.DEVNULL)
        self.assertFalse(run.call_args.kwargs["check"])


class AgentDependencyInstallTests(unittest.TestCase):
    def test_install_requirements_prefers_real_wheels_with_no_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            deps_dir = root / "deps"
            deps_dir.mkdir()
            (deps_dir / "maafw-5.10.4-py3-none-any.whl").write_bytes(b"wheel")
            requirements_path = root / "requirements.txt"
            requirements_path.write_text("maafw==v5.10.4\n", encoding="utf-8")
            python_executable = root / "python"

            with mock.patch.object(bootstrap, "_ensure_pip"), mock.patch.object(
                bootstrap,
                "_run",
            ) as run:
                bootstrap._install_requirements(
                    python_executable,
                    root,
                    requirements_path,
                )

            run.assert_called_once_with(
                [
                    str(python_executable),
                    "-m",
                    "pip",
                    "install",
                    "-r",
                    str(requirements_path),
                    "--find-links",
                    str(deps_dir),
                    "--no-index",
                ],
                root,
                "install Python requirements from packaged wheels",
            )

    def test_install_requirements_falls_back_online_on_linux(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            deps_dir = root / "deps"
            deps_dir.mkdir()
            (deps_dir / "maafw.whl").write_bytes(b"wheel")
            requirements_path = root / "requirements.txt"
            requirements_path.write_text("maafw\n", encoding="utf-8")
            python_executable = Path("/usr/bin/python3")

            with mock.patch.object(
                bootstrap.sys,
                "platform",
                "linux",
            ), mock.patch.object(bootstrap, "_ensure_pip"), mock.patch.object(
                bootstrap,
                "_run",
                side_effect=[SystemExit(2), None],
            ) as run:
                bootstrap._install_requirements(
                    python_executable,
                    root,
                    requirements_path,
                )

            self.assertEqual(run.call_count, 2)
            self.assertEqual(
                run.call_args_list[0],
                mock.call(
                    [
                        str(python_executable),
                        "-m",
                        "pip",
                        "install",
                        "-r",
                        str(requirements_path),
                        "--find-links",
                        str(deps_dir),
                        "--no-index",
                    ],
                    root,
                    "install Python requirements from packaged wheels",
                ),
            )
            self.assertEqual(
                run.call_args_list[1],
                mock.call(
                    [
                        str(python_executable),
                        "-m",
                        "pip",
                        "install",
                        "-r",
                        str(requirements_path),
                    ],
                    root,
                    "install Python requirements",
                ),
            )

    def test_install_requirements_does_not_fallback_online_on_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            deps_dir = root / "deps"
            deps_dir.mkdir()
            (deps_dir / "maafw.whl").write_bytes(b"wheel")
            requirements_path = root / "requirements.txt"
            requirements_path.write_text("maafw\n", encoding="utf-8")
            python_executable = root / "python" / "python.exe"

            with mock.patch.object(
                bootstrap.sys,
                "platform",
                "win32",
            ), mock.patch.object(bootstrap, "_ensure_pip"), mock.patch.object(
                bootstrap,
                "_run",
                side_effect=SystemExit(3),
            ) as run:
                with self.assertRaises(SystemExit) as context:
                    bootstrap._install_requirements(
                        python_executable,
                        root,
                        requirements_path,
                        allow_online_fallback=False,
                    )

            self.assertEqual(context.exception.code, 3)
            self.assertEqual(run.call_count, 1)

    def test_install_requirements_ignores_wheel_named_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            deps_dir = root / "deps"
            deps_dir.mkdir()
            (deps_dir / "not-a-wheel.whl").mkdir()
            requirements_path = root / "requirements.txt"
            requirements_path.write_text("maafw\n", encoding="utf-8")
            python_executable = root / "python"

            with mock.patch.object(bootstrap, "_ensure_pip"), mock.patch.object(
                bootstrap,
                "_run",
            ) as run:
                bootstrap._install_requirements(
                    python_executable,
                    root,
                    requirements_path,
                )

            run.assert_called_once_with(
                [
                    str(python_executable),
                    "-m",
                    "pip",
                    "install",
                    "-r",
                    str(requirements_path),
                ],
                root,
                "install Python requirements",
            )

    def test_install_requirements_force_reinstalls_packaged_wheels_when_requested(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            deps_dir = root / "deps"
            deps_dir.mkdir()
            (deps_dir / "maafw.whl").write_bytes(b"wheel")
            requirements_path = root / "requirements.txt"
            requirements_path.write_text("maafw\n", encoding="utf-8")
            python_executable = root / "python" / "python.exe"

            with mock.patch.object(bootstrap, "_ensure_pip"), mock.patch.object(
                bootstrap,
                "_run",
            ) as run:
                bootstrap._install_requirements(
                    python_executable,
                    root,
                    requirements_path,
                    allow_online_fallback=False,
                    force_reinstall=True,
                )

            run.assert_called_once_with(
                [
                    str(python_executable),
                    "-m",
                    "pip",
                    "install",
                    "--force-reinstall",
                    "-r",
                    str(requirements_path),
                    "--find-links",
                    str(deps_dir),
                    "--no-index",
                ],
                root,
                "install Python requirements from packaged wheels",
            )


class EmbeddedDependencyTests(unittest.TestCase):
    def test_embedded_dependencies_skip_install_when_agent_runtime_is_healthy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            with mock.patch.object(
                bootstrap,
                "_agent_runtime_is_healthy",
                return_value=True,
            ) as runtime_is_healthy, mock.patch.object(
                bootstrap,
                "_install_requirements",
            ) as install:
                bootstrap.ensure_embedded_dependencies(root)

            runtime_is_healthy.assert_called_once_with(Path(sys.executable), root)
            install.assert_not_called()

    def test_embedded_dependencies_force_repair_offline_and_recheck_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            requirements_path = root / "requirements.txt"
            requirements_path.write_text("maafw\n", encoding="utf-8")

            with mock.patch.object(
                bootstrap,
                "_agent_runtime_is_healthy",
                side_effect=[False, True],
            ) as runtime_is_healthy, mock.patch.object(
                bootstrap,
                "_install_requirements",
            ) as install:
                bootstrap.ensure_embedded_dependencies(root)

            install.assert_called_once_with(
                Path(sys.executable),
                root,
                requirements_path,
                allow_online_fallback=False,
                force_reinstall=True,
            )
            self.assertEqual(runtime_is_healthy.call_count, 2)
            runtime_is_healthy.assert_has_calls(
                [
                    mock.call(Path(sys.executable), root),
                    mock.call(Path(sys.executable), root),
                ]
            )

    def test_embedded_dependencies_require_requirements_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            with mock.patch.object(
                bootstrap,
                "_agent_runtime_is_healthy",
                return_value=False,
            ), mock.patch.object(
                bootstrap,
                "_install_requirements",
            ) as install:
                with self.assertRaises(SystemExit) as context:
                    bootstrap.ensure_embedded_dependencies(root)

            self.assertEqual(context.exception.code, 1)
            install.assert_not_called()

    def test_embedded_dependencies_exit_when_repaired_runtime_is_still_unhealthy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            requirements_path = root / "requirements.txt"
            requirements_path.write_text("maafw\n", encoding="utf-8")

            with mock.patch.object(
                bootstrap,
                "_agent_runtime_is_healthy",
                side_effect=[False, False],
            ) as runtime_is_healthy, mock.patch.object(
                bootstrap,
                "_install_requirements",
            ) as install, mock.patch.object(
                bootstrap.logger,
                "error",
            ) as log_error:
                with self.assertRaises(SystemExit) as context:
                    bootstrap.ensure_embedded_dependencies(root)

            self.assertEqual(context.exception.code, 1)
            install.assert_called_once_with(
                Path(sys.executable),
                root,
                requirements_path,
                allow_online_fallback=False,
                force_reinstall=True,
            )
            self.assertEqual(runtime_is_healthy.call_count, 2)
            log_text = " ".join(
                " ".join(str(value) for value in call.args)
                for call in log_error.call_args_list
            )
            self.assertIn(
                "Offline Agent dependency repair validation failed",
                log_text,
            )


class VenvCreationTests(unittest.TestCase):
    def test_linux_venv_failure_logs_python_312_and_python3_venv_guidance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            venv_dir = root / ".venv"
            error = subprocess.CalledProcessError(1, ["python", "-m", "venv"])

            with mock.patch.object(
                bootstrap.sys,
                "platform",
                "linux",
            ), mock.patch.object(
                bootstrap.subprocess,
                "run",
                side_effect=error,
            ), mock.patch.object(
                bootstrap.logger,
                "error",
            ) as log_error:
                with self.assertRaises(SystemExit) as context:
                    bootstrap._create_venv(venv_dir, root)

            self.assertEqual(context.exception.code, 1)
            log_text = " ".join(
                " ".join(str(value) for value in call.args)
                for call in log_error.call_args_list
            )
            self.assertIn("Python 3.12", log_text)
            self.assertIn("python3-venv", log_text)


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

    def test_main_ensures_embedded_dependencies_before_importing_maa(self):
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
            agent_main,
            "ensure_embedded_dependencies",
            side_effect=RuntimeError("embedded dependency gate reached"),
        ) as ensure_embedded, mock.patch.object(
            sys,
            "argv",
            ["main.py", "socket-id"],
        ), mock.patch(
            "builtins.__import__",
            side_effect=stop_at_maa_import,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "embedded dependency gate reached",
            ):
                agent_main.main()

        should_use.assert_called_once_with(ROOT)
        ensure_venv.assert_not_called()
        ensure_embedded.assert_called_once_with(ROOT)


if __name__ == "__main__":
    unittest.main()
