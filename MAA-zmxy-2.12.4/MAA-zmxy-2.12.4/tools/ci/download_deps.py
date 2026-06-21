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
