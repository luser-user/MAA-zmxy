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
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"
REQUIRED_PTH_PATHS = (".", "Lib", r"Lib\site-packages", "DLLs")


def build_archive_url(arch: str) -> str:
    try:
        suffix = ARCH_TO_SUFFIX[arch]
    except KeyError as exc:
        raise ValueError(f"Unsupported Windows architecture: {arch}") from exc
    return (
        f"https://www.python.org/ftp/python/{PYTHON_VERSION}/"
        f"python-{PYTHON_VERSION}-embed-{suffix}.zip"
    )


def embedded_python_executable(destination: Path) -> Path:
    return destination / "python.exe"


def update_pth_file(pth_file: Path) -> None:
    normalized = []
    seen_paths = set()
    site_enabled = False

    for line in pth_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped in {"#import site", "# import site", "import site"}:
            if not site_enabled:
                normalized.append("import site")
                site_enabled = True
            continue
        if stripped in REQUIRED_PTH_PATHS:
            if stripped not in seen_paths:
                normalized.append(stripped)
                seen_paths.add(stripped)
            continue
        normalized.append(line)

    for required in REQUIRED_PTH_PATHS:
        if required not in seen_paths:
            normalized.append(required)

    pth_file.write_text("\n".join(normalized) + "\n", encoding="utf-8")


def find_pth_file(destination: Path) -> Path:
    preferred = destination / "python312._pth"
    if preferred.is_file():
        return preferred
    matches = sorted(
        path for path in destination.glob("python*._pth") if path.is_file()
    )
    if not matches:
        raise FileNotFoundError("Portable Python archive has no python*._pth file")
    return matches[0]


def install_pip(python_executable: Path, destination: Path) -> None:
    get_pip = destination / "get-pip.py"
    try:
        urllib.request.urlretrieve(GET_PIP_URL, get_pip)
        subprocess.run([str(python_executable), str(get_pip)], check=True)
    finally:
        get_pip.unlink(missing_ok=True)


def setup_embedded_python(destination: Path, arch: str) -> None:
    destination = destination.resolve()
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)

    with tempfile.TemporaryDirectory() as directory:
        archive = Path(directory) / "python.zip"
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
