import os
import sys
from pathlib import Path

# Windows embeddable Python with a ._pth file does not add the script
# directory automatically, so local modules must be visible before imports.
_AGENT_DIR = Path(__file__).resolve().parent
_AGENT_PATH = str(_AGENT_DIR)
if _AGENT_PATH not in sys.path:
    sys.path.insert(0, _AGENT_PATH)

from bootstrap import ensure_venv_and_relaunch_if_needed
from utils import logger


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def _configure_project_root() -> tuple[Path, Path]:
    current_file = Path(__file__).resolve()
    agent_dir = current_file.parent
    project_root = agent_dir.parent

    if Path.cwd().resolve() != project_root:
        os.chdir(project_root)

    agent_path = str(agent_dir)
    if agent_path not in sys.path:
        sys.path.insert(0, agent_path)

    return current_file, project_root


def _print_usage() -> None:
    print("Usage: python agent/main.py <socket_id>")
    print("socket_id is provided by MaaFramework AgentIdentifier.")


def main() -> int:
    _configure_stdio()
    current_file, project_root = _configure_project_root()

    if len(sys.argv) < 2:
        _print_usage()
        return 1

    ensure_venv_and_relaunch_if_needed(project_root, current_file)

    from maa.agent.agent_server import AgentServer
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit

    import custom

    Toolkit.init_option("./")
    custom.register_all()
    Tasker.set_log_dir("./debug")

    socket_id = sys.argv[-1]
    print(f"Using socket_id: {socket_id}")
    logger.info("Starting AgentServer")

    started = False
    try:
        AgentServer.start_up(socket_id)
        started = True
        AgentServer.join()
        return 0
    finally:
        if started:
            AgentServer.shut_down()
            logger.info("AgentServer shut down")


if __name__ == "__main__":
    raise SystemExit(main())
