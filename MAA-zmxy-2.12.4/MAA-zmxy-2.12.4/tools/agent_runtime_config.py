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
        if not deps_dir.is_dir() or not any(
            path.is_file() for path in deps_dir.glob("*.whl")
        ):
            missing.append(deps_dir)

    if (root / ".venv").exists():
        raise RuntimeError("Packaged artifact must not contain .venv")

    if missing:
        relative = ", ".join(
            str(path.relative_to(root)).replace("\\", "/")
            for path in missing
        )
        raise FileNotFoundError(f"Incomplete Agent artifact: {relative}")
