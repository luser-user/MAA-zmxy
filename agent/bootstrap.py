import hashlib
import os
import subprocess
import sys
from pathlib import Path

from utils import logger

VENV_NAME = ".venv"
REQUIREMENTS_FILE = "requirements.txt"
REQUIREMENTS_STATE_FILE = ".requirements.sha256"


def _venv_dir(project_root: Path) -> Path:
    return project_root / VENV_NAME


def _venv_python(venv_dir: Path) -> Path:
    if sys.platform.startswith("win"):
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python3"


def _resolved_path(path: Path) -> Path:
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        try:
            return path.absolute()
        except (OSError, RuntimeError):
            return path


def should_use_project_venv(
    project_root: str | Path,
    platform_name: str | None = None,
    executable: str | Path | None = None,
) -> bool:
    project_root = _resolved_path(Path(project_root))
    platform_name = platform_name or sys.platform
    executable = Path(executable or sys.executable)

    if not (project_root / "interface.json").is_file():
        return True

    if platform_name.startswith("win"):
        bundled_python = project_root / "python" / "python.exe"
        resolved_bundled_python = _resolved_path(bundled_python)
        resolved_executable = _resolved_path(executable)
        if resolved_executable != resolved_bundled_python:
            raise RuntimeError(
                "Packaged Windows Agent must run with bundled Python: "
                f"{resolved_bundled_python}; current interpreter: "
                f"{resolved_executable}"
            )
        return False

    return True


def _is_running_in_project_venv(venv_dir: Path) -> bool:
    try:
        return Path(sys.prefix).resolve() == venv_dir.resolve()
    except Exception:
        return False


def _run(cmd: list[str], cwd: Path, operation: str) -> None:
    logger.info("%s: %s", operation, " ".join(cmd))
    try:
        subprocess.run(cmd, cwd=cwd, check=True)
    except subprocess.CalledProcessError as exc:
        logger.error("%s failed with exit code %s", operation, exc.returncode)
        raise SystemExit(exc.returncode) from exc
    except OSError as exc:
        logger.error("%s failed: %s", operation, exc)
        raise SystemExit(1) from exc


def _requirements_hash(requirements_path: Path) -> str:
    digest = hashlib.sha256()
    with open(requirements_path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _state_file(venv_dir: Path) -> Path:
    return venv_dir / REQUIREMENTS_STATE_FILE


def _requirements_are_current(venv_dir: Path, requirements_path: Path) -> bool:
    state_path = _state_file(venv_dir)
    if not state_path.exists():
        return False
    try:
        return state_path.read_text(encoding="utf-8").strip() == _requirements_hash(
            requirements_path
        )
    except Exception:
        return False


def _write_requirements_state(venv_dir: Path, requirements_path: Path) -> None:
    _state_file(venv_dir).write_text(
        _requirements_hash(requirements_path), encoding="utf-8"
    )


def _can_import_maa(python_executable: Path, project_root: Path) -> bool:
    result = subprocess.run(
        [str(python_executable), "-c", "import maa"],
        cwd=project_root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def _ensure_pip(python_executable: Path, project_root: Path) -> None:
    result = subprocess.run(
        [str(python_executable), "-m", "pip", "--version"],
        cwd=project_root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode == 0:
        return
    _run(
        [str(python_executable), "-m", "ensurepip", "--upgrade"],
        project_root,
        "ensure pip",
    )


def _install_requirements(
    python_executable: Path, project_root: Path, requirements_path: Path
) -> None:
    _ensure_pip(python_executable, project_root)
    _run(
        [
            str(python_executable),
            "-m",
            "pip",
            "install",
            "-r",
            str(requirements_path),
        ],
        project_root,
        "install Python requirements",
    )


def _create_venv(venv_dir: Path, project_root: Path) -> None:
    if venv_dir.exists():
        return
    _run([sys.executable, "-m", "venv", str(venv_dir)], project_root, "create venv")


def _ensure_venv_dependencies(project_root: Path, venv_dir: Path) -> Path:
    python_executable = _venv_python(venv_dir)
    if not python_executable.exists() and not sys.platform.startswith("win"):
        python_executable = venv_dir / "bin" / "python"
    if not python_executable.exists():
        logger.error("Python executable not found in venv: %s", python_executable)
        raise SystemExit(1)

    requirements_path = project_root / REQUIREMENTS_FILE
    if not requirements_path.exists():
        logger.error("Missing %s in project root", REQUIREMENTS_FILE)
        raise SystemExit(1)

    if _requirements_are_current(venv_dir, requirements_path) and _can_import_maa(
        python_executable, project_root
    ):
        return python_executable

    _install_requirements(python_executable, project_root, requirements_path)
    _write_requirements_state(venv_dir, requirements_path)
    return python_executable


def ensure_venv_and_relaunch_if_needed(
    project_root: str | Path, current_file_path: str | Path
) -> None:
    project_root = Path(project_root).resolve()
    current_file_path = Path(current_file_path).resolve()
    venv_dir = _venv_dir(project_root)

    if _is_running_in_project_venv(venv_dir):
        return

    _create_venv(venv_dir, project_root)
    python_executable = _ensure_venv_dependencies(project_root, venv_dir)

    cmd = [str(python_executable), str(current_file_path), *sys.argv[1:]]
    logger.info("Relaunching Agent in project venv")
    result = subprocess.run(cmd, cwd=project_root, env=os.environ.copy(), check=False)
    raise SystemExit(result.returncode)
