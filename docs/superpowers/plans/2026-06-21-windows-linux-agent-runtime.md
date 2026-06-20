# Windows/Linux Agent Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Windows releases run the Agent with bundled Python and make Linux releases create a private `.venv` from `python3`, with platform-matched offline wheels in both release types.

**Architecture:** Keep `assets/interface.json` as the development entry point and rewrite only the packaged `interface.json`. Windows packages contain Python 3.12 plus installed dependencies and never use PATH Python; Linux packages invoke `python3`, create `.venv`, install from packaged wheels first, and only then fall back online. Small pure helper modules own packaging decisions so they can be unit tested without downloading runtimes or importing Maa native libraries.

**Tech Stack:** Python 3.12, `unittest`, MaaFramework 5.10.4, `pip download`, Python.org Windows embeddable ZIP, GitHub Actions, MFAAvalonia.

**Target Artifacts:** Windows x86_64, Windows aarch64, Linux x86_64, and Linux aarch64. macOS and Android remain outside the runtime-fix scope.

---

## File map

Create:

- `tools/agent_runtime_config.py` — rewrites packaged Agent configuration and validates the release layout.
- `tools/ci/setup_embed_python.py` — downloads and prepares the official Windows Python 3.12 embeddable ZIP for the target architecture.
- `tools/ci/download_deps.py` — downloads the complete wheel dependency set for a target OS/architecture.
- `tools/ci/validate_agent_artifact.py` — validates packaged paths, wheel presence, and target wheel tags.
- `tests/test_agent_runtime_config.py` — packaging configuration tests.
- `tests/test_agent_bootstrap.py` — runtime-mode and offline-install tests.
- `tests/test_setup_embed_python.py` — portable-Python URL and layout tests.
- `tests/test_download_deps.py` — cross-platform pip command and wheel validation tests.

Modify:

- `tools/install.py` — use the packaging helper and fail on incomplete Windows/Linux artifacts.
- `tools/requirements.txt` — add `packaging` for wheel metadata validation.
- `agent/bootstrap.py` — distinguish development, packaged Windows, and packaged Linux; prefer offline wheels.
- `agent/main.py` — skip `.venv` only for packaged Windows portable Python.
- `.github/workflows/install.yml` — use native Windows jobs and separate Linux cross-architecture packaging.
- `docs/zh_cn/develop/faq.md` — document Windows portability and Linux Python requirements.

Do not modify:

- `assets/interface.json` — it remains the development configuration.
- macOS and Android runtime behavior.

### Task 1: Make packaged Agent configuration deterministic

**Files:**

- Create: `tools/agent_runtime_config.py`
- Create: `tests/test_agent_runtime_config.py`
- Modify: `tools/install.py`

- [ ] **Step 1: Write failing configuration tests**

Create `tests/test_agent_runtime_config.py`:

```python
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

    def test_windows_layout_requires_python_and_wheels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "agent").mkdir()
            (root / "agent" / "main.py").write_text("", encoding="utf-8")
            (root / "requirements.txt").write_text(
                "maafw==v5.10.4\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                FileNotFoundError,
                "python/python.exe",
            ):
                validate_packaged_agent_layout(root, "win")

    def test_linux_layout_rejects_missing_wheels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "agent").mkdir()
            (root / "agent" / "main.py").write_text("", encoding="utf-8")
            (root / "requirements.txt").write_text(
                "maafw==v5.10.4\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(FileNotFoundError, "deps"):
                validate_packaged_agent_layout(root, "linux")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the tests and verify the module is missing**

Run:

```powershell
python -m unittest tests.test_agent_runtime_config -v
```

Expected: `ERROR` with `ModuleNotFoundError: No module named 'tools.agent_runtime_config'`.

- [ ] **Step 3: Implement the packaging helper**

Create `tools/agent_runtime_config.py`:

```python
from pathlib import Path
from typing import Any


PACKAGED_AGENT_ARGS = ["-u", "./agent/main.py"]


def configure_packaged_agent(
    interface: dict[str, Any],
    target_os: str,
) -> dict[str, Any]:
    agent = dict(interface["agent"])
    agent["child_args"] = list(PACKAGED_AGENT_ARGS)

    if target_os == "win":
        agent["child_exec"] = "./python/python.exe"
    elif target_os == "linux":
        agent["child_exec"] = "python3"

    interface["agent"] = agent
    return interface


def validate_packaged_agent_layout(root: Path, target_os: str) -> None:
    required_files = [
        root / "agent" / "main.py",
        root / "requirements.txt",
    ]
    missing = [path for path in required_files if not path.is_file()]

    if target_os == "win" and not (root / "python" / "python.exe").is_file():
        missing.append(root / "python" / "python.exe")

    if target_os in {"win", "linux"}:
        deps_dir = root / "deps"
        if not deps_dir.is_dir() or not any(deps_dir.glob("*.whl")):
            missing.append(deps_dir)

    if (root / ".venv").exists():
        raise RuntimeError("Packaged artifact must not contain .venv")

    if missing:
        relative = ", ".join(
            str(path.relative_to(root)).replace("\\", "/")
            for path in missing
        )
        raise FileNotFoundError(f"Incomplete Agent artifact: {relative}")
```

- [ ] **Step 4: Wire the helper into `tools/install.py`**

Add this import:

```python
from agent_runtime_config import (
    configure_packaged_agent,
    validate_packaged_agent_layout,
)
```

Replace the current hard-coded Agent argument rewrite with:

```python
    interface["version"] = version
    configure_packaged_agent(interface, os_name)
```

After `install_agent()` in the `__main__` block, add:

```python
    validate_packaged_agent_layout(install_path, os_name)
```

Keep the existing copies of `agent/` and `requirements.txt`.

- [ ] **Step 5: Run the focused tests**

Run:

```powershell
python -m unittest tests.test_agent_runtime_config -v
```

Expected: 5 tests pass.

- [ ] **Step 6: Run formatting and syntax checks**

Run:

```powershell
python -X utf8 -m compileall -q tools tests
git diff --check
```

Expected: both commands exit with code 0.

- [ ] **Step 7: Commit the packaging configuration change**

```powershell
git add tools/agent_runtime_config.py tools/install.py tests/test_agent_runtime_config.py
git commit -m "fix: generate platform-specific Agent launch config"
```

### Task 2: Separate development, Windows package, and Linux package runtime modes

**Files:**

- Create: `tests/test_agent_bootstrap.py`
- Modify: `agent/bootstrap.py`
- Modify: `agent/main.py`

- [ ] **Step 1: Write failing runtime-mode tests**

Create `tests/test_agent_bootstrap.py`:

```python
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import bootstrap


class AgentRuntimeModeTests(unittest.TestCase):
    def test_development_layout_uses_project_venv_on_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "system-python" / "python.exe"

            self.assertTrue(
                bootstrap.should_use_project_venv(
                    root,
                    platform_name="win32",
                    executable=executable,
                )
            )

    def test_packaged_windows_skips_venv_for_bundled_python(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text("{}", encoding="utf-8")
            executable = root / "python" / "python.exe"

            self.assertFalse(
                bootstrap.should_use_project_venv(
                    root,
                    platform_name="win32",
                    executable=executable,
                )
            )

    def test_packaged_windows_rejects_non_bundled_python(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "interface.json").write_text("{}", encoding="utf-8")

            with self.assertRaisesRegex(
                RuntimeError,
                "bundled Python",
            ):
                bootstrap.should_use_project_venv(
                    root,
                    platform_name="win32",
                    executable=Path("C:/Python312/python.exe"),
                )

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


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the tests and verify the function is missing**

Run:

```powershell
python -m unittest tests.test_agent_bootstrap.AgentRuntimeModeTests -v
```

Expected: 4 errors naming the missing `should_use_project_venv`.

- [ ] **Step 3: Implement runtime-mode detection**

Add to `agent/bootstrap.py`:

```python
def _same_path(left: Path, right: Path) -> bool:
    try:
        return left.resolve() == right.resolve()
    except OSError:
        return False


def should_use_project_venv(
    project_root: str | Path,
    *,
    platform_name: str | None = None,
    executable: str | Path | None = None,
) -> bool:
    project_root = Path(project_root).resolve()
    platform_name = platform_name or sys.platform
    executable = Path(executable or sys.executable)
    is_packaged = (project_root / "interface.json").is_file()

    if not is_packaged:
        return True

    if platform_name.startswith("win"):
        bundled_python = project_root / "python" / "python.exe"
        if not _same_path(executable, bundled_python):
            raise RuntimeError(
                "Packaged Windows Agent must run with bundled Python: "
                f"{bundled_python}; current interpreter: {executable}"
            )
        return False

    return True
```

- [ ] **Step 4: Gate `.venv` creation in `agent/main.py`**

Change the bootstrap import to:

```python
from bootstrap import (
    ensure_venv_and_relaunch_if_needed,
    should_use_project_venv,
)
```

Replace the unconditional call with:

```python
    if should_use_project_venv(project_root):
        ensure_venv_and_relaunch_if_needed(project_root, current_file)
```

The Maa imports must remain after this block.

- [ ] **Step 5: Run focused and existing tests**

Run:

```powershell
python -m unittest tests.test_agent_bootstrap.AgentRuntimeModeTests -v
python -m unittest discover -s tests -v
```

Expected: runtime-mode tests pass and all existing tests remain green.

- [ ] **Step 6: Verify syntax**

Run:

```powershell
python -X utf8 -m compileall -q agent tests
git diff --check
```

Expected: exit code 0.

- [ ] **Step 7: Commit runtime-mode handling**

```powershell
git add agent/bootstrap.py agent/main.py tests/test_agent_bootstrap.py
git commit -m "fix: separate packaged Windows and venv Agent modes"
```

### Task 3: Prefer packaged wheels and repair Windows dependencies offline

**Files:**

- Modify: `tests/test_agent_bootstrap.py`
- Modify: `agent/bootstrap.py`
- Modify: `agent/main.py`

- [ ] **Step 1: Add failing offline-install tests**

Append to `tests/test_agent_bootstrap.py`:

```python
from unittest import mock


class AgentDependencyInstallTests(unittest.TestCase):
    def _project(self, directory: str) -> Path:
        root = Path(directory)
        (root / "requirements.txt").write_text(
            "maafw==v5.10.4\n",
            encoding="utf-8",
        )
        (root / "deps").mkdir()
        (root / "deps" / "maafw-5.10.4-py3-none-any.whl").write_bytes(b"wheel")
        return root

    def test_local_wheels_are_tried_without_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._project(directory)
            python_executable = Path("python")

            with mock.patch.object(bootstrap, "_ensure_pip"), mock.patch(
                "bootstrap.subprocess.run",
                return_value=mock.Mock(returncode=0),
            ) as run:
                bootstrap._install_requirements(
                    python_executable,
                    root,
                    root / "requirements.txt",
                )

            command = run.call_args.args[0]
            self.assertIn("--find-links", command)
            self.assertIn(str(root / "deps"), command)
            self.assertIn("--no-index", command)

    def test_failed_local_install_falls_back_online_on_linux(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._project(directory)

            with mock.patch.object(bootstrap, "_ensure_pip"), mock.patch(
                "bootstrap.subprocess.run",
                side_effect=[
                    mock.Mock(returncode=1),
                    mock.Mock(returncode=0),
                ],
            ) as run:
                bootstrap._install_requirements(
                    Path("python3"),
                    root,
                    root / "requirements.txt",
                    allow_online_fallback=True,
                )

            self.assertEqual(run.call_count, 2)
            self.assertNotIn("--no-index", run.call_args_list[1].args[0])

    def test_windows_repair_does_not_fall_back_online(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self._project(directory)

            with mock.patch.object(bootstrap, "_ensure_pip"), mock.patch(
                "bootstrap.subprocess.run",
                return_value=mock.Mock(returncode=1),
            ) as run:
                with self.assertRaises(SystemExit):
                    bootstrap._install_requirements(
                        Path("python.exe"),
                        root,
                        root / "requirements.txt",
                        allow_online_fallback=False,
                    )

            self.assertEqual(run.call_count, 1)
```

- [ ] **Step 2: Run the dependency tests and verify signature failures**

Run:

```powershell
python -m unittest tests.test_agent_bootstrap.AgentDependencyInstallTests -v
```

Expected: failures because `_install_requirements` does not accept `allow_online_fallback` and does not use `deps`.

- [ ] **Step 3: Implement local-wheel-first installation**

Replace `_install_requirements` in `agent/bootstrap.py` with:

```python
def _run_install(cmd: list[str], cwd: Path, operation: str) -> bool:
    logger.info("%s: %s", operation, " ".join(cmd))
    try:
        result = subprocess.run(cmd, cwd=cwd, check=False)
    except OSError as exc:
        logger.error("%s failed: %s", operation, exc)
        return False
    return result.returncode == 0


def _install_requirements(
    python_executable: Path,
    project_root: Path,
    requirements_path: Path,
    *,
    allow_online_fallback: bool = True,
) -> None:
    _ensure_pip(python_executable, project_root)
    base_cmd = [
        str(python_executable),
        "-m",
        "pip",
        "install",
        "-r",
        str(requirements_path),
    ]
    deps_dir = project_root / "deps"

    if deps_dir.is_dir() and any(deps_dir.glob("*.whl")):
        local_cmd = [
            *base_cmd,
            "--find-links",
            str(deps_dir),
            "--no-index",
        ]
        if _run_install(local_cmd, project_root, "install local Python requirements"):
            return
        logger.warning("Local wheel installation failed")

    if not allow_online_fallback:
        logger.error("Offline Python dependency repair failed")
        raise SystemExit(1)

    _run(base_cmd, project_root, "install Python requirements")
```

Keep Linux and development calls on the default `allow_online_fallback=True`.

- [ ] **Step 4: Add packaged-Windows dependency repair**

Add to `agent/bootstrap.py`:

```python
def ensure_embedded_dependencies(project_root: str | Path) -> None:
    project_root = Path(project_root).resolve()
    python_executable = Path(sys.executable)

    if _can_import_maa(python_executable, project_root):
        return

    requirements_path = project_root / REQUIREMENTS_FILE
    if not requirements_path.is_file():
        logger.error("Missing %s in project root", REQUIREMENTS_FILE)
        raise SystemExit(1)

    _install_requirements(
        python_executable,
        project_root,
        requirements_path,
        allow_online_fallback=False,
    )
```

Update the import in `agent/main.py`:

```python
from bootstrap import (
    ensure_embedded_dependencies,
    ensure_venv_and_relaunch_if_needed,
    should_use_project_venv,
)
```

Update the runtime block:

```python
    if should_use_project_venv(project_root):
        ensure_venv_and_relaunch_if_needed(project_root, current_file)
    else:
        ensure_embedded_dependencies(project_root)
```

- [ ] **Step 5: Make Linux missing-venv errors actionable**

Replace `_create_venv` with:

```python
def _create_venv(venv_dir: Path, project_root: Path) -> None:
    if venv_dir.exists():
        return

    try:
        subprocess.run(
            [sys.executable, "-m", "venv", str(venv_dir)],
            cwd=project_root,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        if sys.platform.startswith("linux"):
            logger.error(
                "Failed to create .venv. Install Python 3.12 and the "
                "python3-venv package, then retry."
            )
        raise SystemExit(exc.returncode) from exc
```

- [ ] **Step 6: Run all Agent tests**

Run:

```powershell
python -m unittest tests.test_agent_bootstrap -v
python -m unittest discover -s tests -v
python -X utf8 -m compileall -q agent tests
```

Expected: all tests pass and compileall exits 0.

- [ ] **Step 7: Commit offline dependency handling**

```powershell
git add agent/bootstrap.py agent/main.py tests/test_agent_bootstrap.py
git commit -m "fix: install Agent dependencies from packaged wheels"
```

### Task 4: Build Windows portable Python

**Files:**

- Create: `tools/ci/setup_embed_python.py`
- Create: `tests/test_setup_embed_python.py`

- [ ] **Step 1: Write failing portable-Python tests**

Create `tests/test_setup_embed_python.py`:

```python
import tempfile
import unittest
from pathlib import Path

from tools.ci.setup_embed_python import (
    PYTHON_VERSION,
    build_archive_url,
    embedded_python_executable,
    update_pth_file,
)


class SetupEmbedPythonTests(unittest.TestCase):
    def test_x86_64_archive_url(self):
        url = build_archive_url("x86_64")

        self.assertIn(f"python-{PYTHON_VERSION}", url)
        self.assertTrue(url.endswith(f"python-{PYTHON_VERSION}-embed-amd64.zip"))

    def test_aarch64_archive_url(self):
        url = build_archive_url("aarch64")

        self.assertTrue(url.endswith(f"python-{PYTHON_VERSION}-embed-arm64.zip"))

    def test_unknown_architecture_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported Windows architecture"):
            build_archive_url("riscv64")

    def test_python_executable_is_inside_destination(self):
        self.assertEqual(
            embedded_python_executable(Path("install/python")),
            Path("install/python/python.exe"),
        )

    def test_pth_enables_site_and_runtime_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            pth = Path(directory) / "python312._pth"
            pth.write_text("python312.zip\n.\n#import site\n", encoding="utf-8")

            update_pth_file(pth)

            lines = pth.read_text(encoding="utf-8").splitlines()
            self.assertIn("import site", lines)
            self.assertIn("Lib", lines)
            self.assertIn(r"Lib\site-packages", lines)
            self.assertIn("DLLs", lines)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the tests and verify the script is missing**

Run:

```powershell
python -m unittest tests.test_setup_embed_python -v
```

Expected: import error for `tools.ci.setup_embed_python`.

- [ ] **Step 3: Implement Windows portable-Python setup**

Create `tools/ci/setup_embed_python.py`:

```python
import argparse
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path


PYTHON_VERSION = "3.12.10"
ARCH_TO_SUFFIX = {
    "x86_64": "amd64",
    "aarch64": "arm64",
}


def build_archive_url(arch: str) -> str:
    try:
        suffix = ARCH_TO_SUFFIX[arch]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported Windows architecture: {arch}"
        ) from exc
    return (
        f"https://www.python.org/ftp/python/{PYTHON_VERSION}/"
        f"python-{PYTHON_VERSION}-embed-{suffix}.zip"
    )


def embedded_python_executable(destination: Path) -> Path:
    return destination / "python.exe"


def update_pth_file(pth_file: Path) -> None:
    lines = pth_file.read_text(encoding="utf-8").splitlines()
    normalized = [
        "import site" if line.strip() in {"#import site", "# import site"} else line
        for line in lines
    ]
    for required in (".", "Lib", r"Lib\site-packages", "DLLs"):
        if required not in normalized:
            normalized.append(required)
    pth_file.write_text("\n".join(normalized) + "\n", encoding="utf-8")


def find_pth_file(destination: Path) -> Path:
    preferred = destination / "python312._pth"
    if preferred.is_file():
        return preferred
    matches = sorted(destination.glob("python*._pth"))
    if not matches:
        raise FileNotFoundError("Portable Python archive has no python*._pth file")
    return matches[0]


def install_pip(python_executable: Path, destination: Path) -> None:
    get_pip = destination / "get-pip.py"
    try:
        urllib.request.urlretrieve(
            "https://bootstrap.pypa.io/get-pip.py",
            get_pip,
        )
        subprocess.run([str(python_executable), str(get_pip)], check=True)
    finally:
        get_pip.unlink(missing_ok=True)


def setup_embedded_python(destination: Path, arch: str) -> None:
    destination = destination.resolve()
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)

    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory)
        archive = temporary / "python.zip"
        urllib.request.urlretrieve(build_archive_url(arch), archive)

        with zipfile.ZipFile(archive) as package:
            package.extractall(destination)

    python_executable = embedded_python_executable(destination)
    if not python_executable.is_file():
        raise FileNotFoundError(f"Missing embedded Python: {python_executable}")

    update_pth_file(find_pth_file(destination))
    (destination / "Lib" / "site-packages").mkdir(parents=True, exist_ok=True)
    (destination / "DLLs").mkdir(exist_ok=True)
    install_pip(python_executable, destination)
    subprocess.run(
        [str(python_executable), "-m", "pip", "--version"],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arch", choices=sorted(ARCH_TO_SUFFIX), required=True)
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path("install/python"),
    )
    args = parser.parse_args()
    setup_embedded_python(args.destination, args.arch)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run unit tests and syntax checks**

Run:

```powershell
python -m unittest tests.test_setup_embed_python -v
python -X utf8 -m compileall -q tools tests
```

Expected: 5 tests pass and compileall exits 0.

- [ ] **Step 5: Perform a Windows x86_64 smoke setup**

Run from a disposable worktree or remove only the generated `install/python` afterward:

```powershell
python tools/ci/setup_embed_python.py --arch x86_64
.\install\python\python.exe -c "import sys; print(sys.version); print(sys.executable)"
.\install\python\python.exe -m pip --version
```

Expected: Python reports version 3.12.10, executable under `install\python`, and pip succeeds.

- [ ] **Step 6: Commit portable-Python setup**

```powershell
git add tools/ci/setup_embed_python.py tests/test_setup_embed_python.py
git commit -m "build: add Windows portable Python setup"
```

### Task 5: Download and validate target-platform wheels

**Files:**

- Create: `tools/ci/download_deps.py`
- Create: `tools/ci/validate_agent_artifact.py`
- Create: `tests/test_download_deps.py`
- Modify: `tools/requirements.txt`

- [ ] **Step 1: Add the wheel metadata dependency**

Change `tools/requirements.txt` to:

```text
json-with-comments
packaging
```

- [ ] **Step 2: Write failing pip-command and wheel-validation tests**

Create `tests/test_download_deps.py`:

```python
import tempfile
import unittest
from pathlib import Path

from tools.ci.download_deps import build_download_command
from tools.ci.validate_agent_artifact import validate_wheel_set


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

    def test_wheel_validation_requires_full_maa_dependency_set(self):
        with tempfile.TemporaryDirectory() as directory:
            deps = Path(directory)
            (deps / "maafw-5.10.4-py3-none-any.whl").write_bytes(b"")

            with self.assertRaisesRegex(RuntimeError, "maaagentbinary"):
                validate_wheel_set(deps, "win", "x86_64")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run tests and verify missing modules**

Run:

```powershell
python -m unittest tests.test_download_deps -v
```

Expected: import errors for both new CI modules.

- [ ] **Step 4: Implement cross-platform dependency download**

Create `tools/ci/download_deps.py`:

```python
import argparse
import subprocess
import sys
from pathlib import Path


TARGET_PLATFORMS = {
    ("win", "x86_64"): ["win_amd64"],
    ("win", "aarch64"): ["win_arm64"],
    ("linux", "x86_64"): [
        "manylinux_2_31_x86_64",
        "manylinux_2_28_x86_64",
        "manylinux2014_x86_64",
    ],
    ("linux", "aarch64"): [
        "manylinux_2_31_aarch64",
        "manylinux_2_28_aarch64",
        "manylinux2014_aarch64",
    ],
}


def build_download_command(
    *,
    python_executable: Path,
    requirements: Path,
    destination: Path,
    target_os: str,
    arch: str,
) -> list[str]:
    try:
        platforms = TARGET_PLATFORMS[(target_os, arch)]
    except KeyError as exc:
        raise ValueError(f"Unsupported dependency target: {target_os}/{arch}") from exc

    command = [
        str(python_executable),
        "-m",
        "pip",
        "download",
        "-r",
        str(requirements),
        "--dest",
        str(destination),
        "--python-version",
        "312",
        "--implementation",
        "cp",
        "--abi",
        "cp312",
        "--only-binary=:all:",
    ]
    for platform_tag in platforms:
        command.extend(["--platform", platform_tag])
    return command


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--os", choices=("win", "linux"), required=True)
    parser.add_argument("--arch", choices=("x86_64", "aarch64"), required=True)
    parser.add_argument(
        "--requirements",
        type=Path,
        default=Path("requirements.txt"),
    )
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path("install/deps"),
    )
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=True)

    command = build_download_command(
        python_executable=Path(sys.executable),
        requirements=args.requirements,
        destination=args.destination,
        target_os=args.os,
        arch=args.arch,
    )
    subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Implement wheel and artifact validation**

Create `tools/ci/validate_agent_artifact.py`:

```python
import argparse
import json
import sys
from pathlib import Path

from packaging.utils import canonicalize_name, parse_wheel_filename


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runtime_config import validate_packaged_agent_layout


REQUIRED_PROJECTS = {
    "maafw",
    "maaagentbinary",
    "numpy",
    "strenum",
}
TARGET_PLATFORMS = {
    ("win", "x86_64"): {"any", "win_amd64"},
    ("win", "aarch64"): {"any", "win_arm64"},
    ("linux", "x86_64"): {
        "any",
        "manylinux_2_31_x86_64",
        "manylinux_2_28_x86_64",
        "manylinux2014_x86_64",
    },
    ("linux", "aarch64"): {
        "any",
        "manylinux_2_31_aarch64",
        "manylinux_2_28_aarch64",
        "manylinux2014_aarch64",
    },
}


def validate_wheel_set(deps_dir: Path, target_os: str, arch: str) -> None:
    accepted_platforms = TARGET_PLATFORMS[(target_os, arch)]
    found_projects: set[str] = set()

    for wheel in deps_dir.glob("*.whl"):
        project, _, _, tags = parse_wheel_filename(wheel.name)
        found_projects.add(canonicalize_name(project))
        if not any(tag.platform in accepted_platforms for tag in tags):
            raise RuntimeError(
                f"Wheel does not support {target_os}/{arch}: {wheel.name}"
            )

    missing = sorted(
        canonicalize_name(name)
        for name in REQUIRED_PROJECTS
        if canonicalize_name(name) not in found_projects
    )
    if missing:
        raise RuntimeError(f"Missing required wheels: {', '.join(missing)}")


def validate_interface(root: Path, target_os: str) -> None:
    interface = json.loads(
        (root / "interface.json").read_text(encoding="utf-8")
    )
    expected_exec = (
        "./python/python.exe"
        if target_os == "win"
        else "python3"
    )
    if interface["agent"]["child_exec"] != expected_exec:
        raise RuntimeError(
            f"Unexpected child_exec: {interface['agent']['child_exec']}"
        )
    if interface["agent"]["child_args"] != ["-u", "./agent/main.py"]:
        raise RuntimeError("Unexpected packaged Agent arguments")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("install"))
    parser.add_argument("--os", choices=("win", "linux"), required=True)
    parser.add_argument("--arch", choices=("x86_64", "aarch64"), required=True)
    args = parser.parse_args()

    validate_packaged_agent_layout(args.root, args.os)
    validate_interface(args.root, args.os)
    validate_wheel_set(args.root / "deps", args.os, args.arch)


if __name__ == "__main__":
    main()
```

- [ ] **Step 6: Run unit tests**

Install tool dependencies, then run:

```powershell
python -m pip install -r tools/requirements.txt
python -m unittest tests.test_download_deps -v
python -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 7: Test a real Windows x86_64 dependency download**

Run:

```powershell
.\install\python\python.exe tools/ci/download_deps.py --os win --arch x86_64
.\install\python\python.exe -m pip install -r requirements.txt --no-index --find-links install/deps
.\install\python\python.exe -c "from maa.library import Library; Library.agent_server(); print('MaaAgentServer load OK')"
```

Expected: all commands succeed without contacting a package index during installation.

- [ ] **Step 8: Commit dependency tooling**

```powershell
git add tools/requirements.txt tools/ci/download_deps.py tools/ci/validate_agent_artifact.py tests/test_download_deps.py
git commit -m "build: package platform-specific Agent wheels"
```

### Task 6: Split CI into Windows, Linux, and unchanged-platform jobs

**Files:**

- Modify: `.github/workflows/install.yml`

- [ ] **Step 1: Add workflow paths for runtime files**

Extend both `push.paths` and `pull_request.paths`:

```yaml
      - "requirements.txt"
      - "agent/**"
      - "tools/**"
```

- [ ] **Step 2: Replace the current combined `install` job with a Windows job**

Use native runners so the packaged Python can be executed:

```yaml
  install_windows:
    needs: meta
    strategy:
      fail-fast: false
      matrix:
        include:
          - arch: x86_64
            runner: windows-latest
            mfa_arch: x64
          - arch: aarch64
            runner: windows-11-arm
            mfa_arch: arm64
    runs-on: ${{ matrix.runner }}
    steps:
      - uses: actions/checkout@v4
        with:
          submodules: true

      - name: Download MaaFramework
        uses: robinraju/release-downloader@v1
        with:
          repository: MaaXYZ/MaaFramework
          fileName: "MAA-win-${{ matrix.arch }}*"
          latest: ${{ env.MAAFW_VERSION == '' }}
          tag: ${{ env.MAAFW_VERSION }}
          out-file-path: deps
          extract: true

      - name: Download MFAAvalonia
        uses: robinraju/release-downloader@v1
        with:
          repository: luser-user/MFAAvalonia
          fileName: "MFAAvalonia-*-win-${{ matrix.mfa_arch }}*"
          latest: ${{ env.MFAA_VERSION == '' }}
          tag: ${{ env.MFAA_VERSION }}
          out-file-path: MFA
          extract: true

      - name: Prepare MFAAvalonia
        shell: pwsh
        run: |
          New-Item -ItemType Directory -Force install | Out-Null
          Copy-Item -Path MFA\* -Destination install -Recurse -Force
          Remove-Item -LiteralPath install\runtimes -Recurse -Force -ErrorAction SilentlyContinue

      - name: Install build tools
        run: python -m pip install -r tools/requirements.txt

      - name: Setup portable Python
        run: python tools/ci/setup_embed_python.py --arch ${{ matrix.arch }}

      - name: Download Agent wheels
        shell: pwsh
        run: |
          & .\install\python\python.exe tools\ci\download_deps.py `
            --os win `
            --arch ${{ matrix.arch }}

      - name: Install Agent dependencies
        shell: pwsh
        run: |
          & .\install\python\python.exe -m pip install `
            -r requirements.txt `
            --no-index `
            --find-links install\deps

      - name: Build artifact
        run: python tools/install.py ${{ needs.meta.outputs.tag }} win ${{ matrix.arch }}

      - name: Validate artifact
        run: python tools/ci/validate_agent_artifact.py --os win --arch ${{ matrix.arch }}

      - name: Smoke test Agent runtime
        shell: pwsh
        run: |
          & .\install\python\python.exe -c `
            "from maa.library import Library; Library.agent_server(); print('MaaAgentServer load OK')"
          if (Test-Path -LiteralPath install\.venv) {
            throw "Windows artifact created an unexpected .venv"
          }

      - uses: actions/upload-artifact@v4
        with:
          name: MaaXXX-win-${{ matrix.arch }}
          path: install
```

- [ ] **Step 3: Add the Linux job**

Use cross-platform wheel download for aarch64 and execute the native x86_64 smoke test:

```yaml
  install_linux:
    needs: meta
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        include:
          - arch: x86_64
            mfa_arch: x64
          - arch: aarch64
            mfa_arch: arm64
    steps:
      - uses: actions/checkout@v4
        with:
          submodules: true

      - name: Download MaaFramework
        uses: robinraju/release-downloader@v1
        with:
          repository: MaaXYZ/MaaFramework
          fileName: "MAA-linux-${{ matrix.arch }}*"
          latest: ${{ env.MAAFW_VERSION == '' }}
          tag: ${{ env.MAAFW_VERSION }}
          out-file-path: deps
          extract: true

      - name: Download MFAAvalonia
        uses: robinraju/release-downloader@v1
        with:
          repository: luser-user/MFAAvalonia
          fileName: "MFAAvalonia-*-linux-${{ matrix.mfa_arch }}*"
          latest: ${{ env.MFAA_VERSION == '' }}
          tag: ${{ env.MFAA_VERSION }}
          out-file-path: MFA
          extract: true

      - name: Prepare MFAAvalonia
        shell: bash
        run: |
          mkdir -p install
          rsync -av MFA/ install/
          rm -rf install/runtimes

      - name: Install build tools
        run: python3 -m pip install -r tools/requirements.txt

      - name: Download Agent wheels
        run: python3 tools/ci/download_deps.py --os linux --arch ${{ matrix.arch }}

      - name: Build artifact
        run: python3 tools/install.py ${{ needs.meta.outputs.tag }} linux ${{ matrix.arch }}

      - name: Validate artifact
        run: python3 tools/ci/validate_agent_artifact.py --os linux --arch ${{ matrix.arch }}

      - name: Smoke test x86_64 offline installation
        if: matrix.arch == 'x86_64'
        shell: bash
        run: |
          python3 -m venv .ci-agent-venv
          .ci-agent-venv/bin/python3 -m pip install \
            -r install/requirements.txt \
            --no-index \
            --find-links install/deps
          .ci-agent-venv/bin/python3 -c \
            "from maa.library import Library; Library.agent_server(); print('MaaAgentServer load OK')"
          rm -rf .ci-agent-venv

      - uses: actions/upload-artifact@v4
        with:
          name: MaaXXX-linux-${{ matrix.arch }}
          path: install
```

- [ ] **Step 4: Preserve macOS and Android as an unmodified-behavior job**

Use the existing build behavior in a dedicated job:

```yaml
  install_other:
    needs: meta
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        os: [macos, android]
        arch: [aarch64, x86_64]
    steps:
      - uses: actions/checkout@v4
        with:
          submodules: true

      - name: Download MaaFramework
        uses: robinraju/release-downloader@v1
        with:
          repository: MaaXYZ/MaaFramework
          fileName: "MAA-${{ matrix.os }}-${{ matrix.arch }}*"
          latest: ${{ env.MAAFW_VERSION == '' }}
          tag: ${{ env.MAAFW_VERSION }}
          out-file-path: deps
          extract: true

      - name: Download MFAAvalonia
        if: matrix.os != 'android'
        id: download_mfa
        uses: robinraju/release-downloader@v1
        with:
          repository: luser-user/MFAAvalonia
          fileName: "MFAAvalonia-*-osx-${{ (matrix.arch == 'x86_64' && 'x64') || 'arm64' }}*"
          latest: ${{ env.MFAA_VERSION == '' }}
          tag: ${{ env.MFAA_VERSION }}
          out-file-path: MFA
          extract: true

      - name: Clean up MFAAvalonia archive
        if: matrix.os != 'android'
        shell: bash
        run: |
          ARCHIVE_FILE_PATH="${{ fromJson(steps.download_mfa.outputs.downloaded_files)[0] }}"
          rm -f "${ARCHIVE_FILE_PATH}"
          rm -rf MFA/runtimes

      - name: Prepare install directory
        shell: bash
        run: |
          if [[ "${{ matrix.os }}" != "android" ]]; then
            mkdir -p install
            rsync -av --ignore-existing MFA/ install/
          fi

      - name: Install build tools
        run: python -m pip install -r tools/requirements.txt

      - name: Build artifact
        run: python tools/install.py ${{ needs.meta.outputs.tag }} ${{ matrix.os }} ${{ matrix.arch }}

      - uses: actions/upload-artifact@v4
        with:
          name: MaaXXX-${{ matrix.os }}-${{ matrix.arch }}
          path: install
```

Do not add portable Python, wheel validation, or Agent-support claims to this job.

- [ ] **Step 5: Update release dependencies**

Change:

```yaml
    needs: [meta, install, changelog]
```

to:

```yaml
    needs:
      - meta
      - install_windows
      - install_linux
      - install_other
      - changelog
```

- [ ] **Step 6: Validate workflow syntax locally**

Run:

```powershell
python -c "import pathlib, yaml; yaml.safe_load(pathlib.Path('.github/workflows/install.yml').read_text(encoding='utf-8')); print('workflow yaml OK')"
npx @nekosu/maa-tools check
git diff --check
```

If PyYAML is unavailable, install it only in the development environment:

```powershell
python -m pip install PyYAML
```

Expected: YAML parses, maa-tools check succeeds, and `git diff --check` reports no errors.

- [ ] **Step 7: Commit workflow changes**

```powershell
git add .github/workflows/install.yml
git commit -m "ci: build portable Windows and offline Linux Agents"
```

### Task 7: Document requirements and run full verification

**Files:**

- Modify: `docs/zh_cn/develop/faq.md`

- [ ] **Step 1: Add user-facing runtime requirements**

Append a section to `docs/zh_cn/develop/faq.md`:

```markdown
## Agent 需要单独安装 Python 吗？

- Windows 正式版自带 Python 3.12，不读取系统 PATH，也不需要安装 Python。
- Linux 正式版需要 Python 3.12、pip 和 venv。Debian/Ubuntu 可安装
  `python3 python3-pip python3-venv`。
- Linux 首次启动会在程序目录创建 `.venv`，并优先从随包 `deps` 目录离线安装依赖。
- 源码开发模式仍使用仓库根目录 `.venv`。
```

- [ ] **Step 2: Run the complete Python test suite**

Run:

```powershell
python -m unittest discover -s tests -v
```

Expected: all tests pass with zero failures and zero errors.

- [ ] **Step 3: Run repository syntax and JSON checks**

Run:

```powershell
python -X utf8 -m compileall -q agent tools tests
python -m json.tool assets/interface.json > $null
npx @nekosu/maa-tools check
git diff --check
```

Expected: every command exits with code 0.

- [ ] **Step 4: Validate a local Windows artifact**

Using the previously generated `install/python` and `install/deps`, run:

```powershell
python tools/install.py local-test win x86_64
python tools/ci/validate_agent_artifact.py --root install --os win --arch x86_64
.\install\python\python.exe -c "from maa.library import Library; Library.agent_server(); print('MaaAgentServer load OK')"
```

Expected:

- packaged `interface.json` uses `./python/python.exe`;
- packaged arguments use `./agent/main.py`;
- `.venv` is absent;
- AgentServer import succeeds.

- [ ] **Step 5: Review the GitHub Actions result**

Push the implementation branch and require these matrix entries to pass:

```text
install_windows (x86_64)
install_windows (aarch64)
install_linux (x86_64)
install_linux (aarch64)
```

Confirm that Windows artifacts contain `python/python.exe`, Linux artifacts do not contain `python/`, and all four contain `deps/*.whl`.

- [ ] **Step 6: Commit documentation**

```powershell
git add docs/zh_cn/develop/faq.md
git commit -m "docs: describe packaged Agent Python runtimes"
```

- [ ] **Step 7: Run final clean-worktree verification**

Run:

```powershell
git status --short
git log -7 --oneline
```

Expected: no uncommitted files from the implementation and seven focused commits covering configuration, runtime modes, offline installation, portable Python, dependency tooling, CI, and documentation.
