import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tools.ci import setup_embed_python
from tools.ci.setup_embed_python import (
    PYTHON_VERSION,
    build_archive_url,
    embedded_python_executable,
    find_pth_file,
    install_pip,
    setup_embedded_python,
    update_pth_file,
)


class SetupEmbedPythonTests(unittest.TestCase):
    def test_python_version_is_pinned(self):
        self.assertEqual(PYTHON_VERSION, "3.12.10")

    def test_x86_64_archive_url(self):
        self.assertEqual(
            build_archive_url("x86_64"),
            "https://www.python.org/ftp/python/3.12.10/"
            "python-3.12.10-embed-amd64.zip",
        )

    def test_aarch64_archive_url(self):
        self.assertEqual(
            build_archive_url("aarch64"),
            "https://www.python.org/ftp/python/3.12.10/"
            "python-3.12.10-embed-arm64.zip",
        )

    def test_unknown_architecture_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported Windows architecture"):
            build_archive_url("riscv64")

    def test_python_executable_is_inside_destination(self):
        self.assertEqual(
            embedded_python_executable(Path("install/python")),
            Path("install/python/python.exe"),
        )

    def test_pth_enables_site_and_deduplicates_runtime_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            pth = Path(directory) / "python312._pth"
            pth.write_text(
                "python312.zip\n"
                ".\n"
                " . \n"
                "Lib\n"
                "Lib\n"
                "Lib\\site-packages\n"
                "Lib\\site-packages\n"
                "DLLs\n"
                "DLLs\n"
                "#import site\n"
                "# import site\n",
                encoding="utf-8",
            )

            update_pth_file(pth)

            lines = pth.read_text(encoding="utf-8").splitlines()
            for required in (".", "Lib", r"Lib\site-packages", "DLLs"):
                self.assertEqual(lines.count(required), 1)
            self.assertEqual(lines.count("import site"), 1)

    def test_pth_update_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            pth = Path(directory) / "python312._pth"
            pth.write_text(
                "python312.zip\n# Uncomment to run site.main()\n# import site\n",
                encoding="utf-8",
            )

            update_pth_file(pth)
            first_update = pth.read_text(encoding="utf-8")
            update_pth_file(pth)

            self.assertEqual(pth.read_text(encoding="utf-8"), first_update)

    def test_find_pth_prefers_python312(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            fallback = destination / "python311._pth"
            preferred = destination / "python312._pth"
            fallback.write_text("", encoding="utf-8")
            preferred.write_text("", encoding="utf-8")

            self.assertEqual(find_pth_file(destination), preferred)

    def test_find_pth_uses_sorted_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            later = destination / "python399._pth"
            earlier = destination / "python313._pth"
            later.write_text("", encoding="utf-8")
            earlier.write_text("", encoding="utf-8")

            self.assertEqual(find_pth_file(destination), earlier)

    def test_find_pth_rejects_archive_without_pth_file(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(FileNotFoundError, r"python\*\._pth"):
                find_pth_file(Path(directory))

    def test_install_pip_deletes_bootstrap_script_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory)
            python_executable = destination / "python.exe"

            def download_get_pip(_url, filename):
                Path(filename).write_text("raise SystemExit(1)\n", encoding="utf-8")

            with mock.patch.object(
                setup_embed_python.urllib.request,
                "urlretrieve",
                side_effect=download_get_pip,
            ), mock.patch.object(
                setup_embed_python.subprocess,
                "run",
                side_effect=subprocess.CalledProcessError(
                    1,
                    [str(python_executable), str(destination / "get-pip.py")],
                ),
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    install_pip(python_executable, destination)

            self.assertFalse((destination / "get-pip.py").exists())

    def test_setup_replaces_destination_and_bootstraps_pip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "install" / "python"
            destination.mkdir(parents=True)
            (destination / "stale.txt").write_text("stale", encoding="utf-8")

            archive = root / "embedded-python.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("python.exe", b"embedded python")
                package.writestr(
                    "python312._pth",
                    "python312.zip\n.\n#import site\n",
                )

            def download(url, filename):
                if url.endswith(".zip"):
                    shutil.copyfile(archive, filename)
                else:
                    Path(filename).write_text("# get-pip\n", encoding="utf-8")

            with mock.patch.object(
                setup_embed_python.urllib.request,
                "urlretrieve",
                side_effect=download,
            ) as urlretrieve, mock.patch.object(
                setup_embed_python.subprocess,
                "run",
            ) as run:
                setup_embedded_python(destination, "x86_64")

            resolved_destination = destination.resolve()
            python_executable = resolved_destination / "python.exe"
            get_pip = resolved_destination / "get-pip.py"
            self.assertFalse((resolved_destination / "stale.txt").exists())
            self.assertTrue(python_executable.is_file())
            self.assertTrue(
                (resolved_destination / "Lib" / "site-packages").is_dir()
            )
            self.assertTrue((resolved_destination / "DLLs").is_dir())
            self.assertFalse(get_pip.exists())
            pth_lines = (
                resolved_destination / "python312._pth"
            ).read_text(encoding="utf-8").splitlines()
            for required in (".", "Lib", r"Lib\site-packages", "DLLs"):
                self.assertEqual(pth_lines.count(required), 1)
            self.assertIn("import site", pth_lines)
            self.assertEqual(urlretrieve.call_count, 2)
            self.assertEqual(
                run.call_args_list,
                [
                    mock.call(
                        [str(python_executable), str(get_pip)],
                        check=True,
                    ),
                    mock.call(
                        [str(python_executable), "-m", "pip", "--version"],
                        check=True,
                    ),
                ],
            )

    def test_cli_uses_default_destination(self):
        with mock.patch.object(
            sys,
            "argv",
            ["setup_embed_python.py", "--arch", "aarch64"],
        ), mock.patch.object(
            setup_embed_python,
            "setup_embedded_python",
        ) as setup:
            setup_embed_python.main()

        setup.assert_called_once_with(Path("install/python"), "aarch64")

    def test_cli_requires_supported_architecture(self):
        with mock.patch.object(
            sys,
            "argv",
            ["setup_embed_python.py", "--arch", "riscv64"],
        ), mock.patch.object(
            setup_embed_python,
            "setup_embedded_python",
        ) as setup, mock.patch(
            "sys.stderr",
        ):
            with self.assertRaises(SystemExit) as context:
                setup_embed_python.main()

        self.assertEqual(context.exception.code, 2)
        setup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
