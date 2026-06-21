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


def _wheel_supports_target(wheel: Path, accepted_platforms: set[str]) -> bool:
    _, _, _, tags = parse_wheel_filename(wheel.name)
    return any(tag.platform in accepted_platforms for tag in tags)


def validate_wheel_set(deps_dir: Path, target_os: str, arch: str) -> None:
    try:
        accepted_platforms = TARGET_PLATFORMS[(target_os, arch)]
    except KeyError as exc:
        raise ValueError(f"Unsupported artifact target: {target_os}/{arch}") from exc

    found_projects: set[str] = set()
    wheel_files = sorted(path for path in deps_dir.glob("*.whl") if path.is_file())

    for wheel in wheel_files:
        project, _, _, _ = parse_wheel_filename(wheel.name)
        found_projects.add(canonicalize_name(project))
        if not _wheel_supports_target(wheel, accepted_platforms):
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
    interface = json.loads((root / "interface.json").read_text(encoding="utf-8"))
    expected_exec = "./python/python.exe" if target_os == "win" else "python3"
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
