#!/usr/bin/env python3
"""Create/refresh the MCP server venv. Idempotent.

Usage:
    python setup.py            # create venv, install deps, health-check ComfyUI
    python setup.py --check    # only verify

Works the same on macOS, Linux and Windows; standard library only.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"

_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, msg: str) -> str:
    return f"\033[{code}m{msg}\033[0m" if _COLOR else msg


def say(msg: str) -> None:
    print("\n" + _c("1;36", f"== {msg}"))


def ok(msg: str) -> None:
    print(_c("1;32", f"   ok: {msg}"))


def warn(msg: str) -> None:
    print(_c("1;33", f"!! {msg}"))


def die(msg: str) -> None:
    print(_c("1;31", f"ERROR: {msg}"), file=sys.stderr)
    raise SystemExit(1)


def venv_python() -> Path:
    if os.name == "nt":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument(
        "--python", default=os.environ.get("PYTHON"),
        help="base python to create the venv with (default: $PYTHON or this interpreter)",
    )
    parser.add_argument("--check", action="store_true", help="only verify, change nothing")
    args = parser.parse_args()
    check = args.check
    base_python = args.python or sys.executable

    say(f"Venv: {VENV}")
    py = venv_python()
    if not py.exists():
        if check:
            die("venv missing (run python setup.py)")
        try:
            subprocess.run([base_python, "-m", "venv", str(VENV)], check=True)
        except OSError as exc:
            die(f"cannot run base python {base_python}: {exc}")
        except subprocess.CalledProcessError as exc:
            die(f"venv creation failed: {exc}")
        ok(f"created with {base_python}")
    else:
        ok("present")

    say("Dependencies")
    if not check:
        subprocess.run([str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"], check=True)
        subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", str(HERE / "requirements.txt")],
                       check=True)
    mcp_version = subprocess.run(
        [str(py), "-c", "import importlib.metadata as m; print(m.version('mcp'))"],
        capture_output=True, text=True,
    )
    if check and mcp_version.returncode != 0:
        die("mcp SDK missing in venv (run python setup.py)")
    ok(f"mcp installed ({mcp_version.stdout.strip()})")

    say("ComfyUI health")
    health = subprocess.run([str(py), str(HERE / "cli.py"), "status"])
    if health.returncode != 0:
        warn("ComfyUI is not reachable; start it, then rerun")

    say("Done")
    print(
        "Add to the project that should generate assets (absolute paths!):\n"
        "\n"
        '  "mcp": {\n'
        '    "hy3d": {\n'
        '      "type": "local",\n'
        f'      "command": ["{py}", "{HERE / "server.py"}"],\n'
        '      "enabled": true,\n'
        '      "environment": { "HY3D_COMFYUI_URL": "http://127.0.0.1:8188" }\n'
        "    }\n"
        "  }"
    )


if __name__ == "__main__":
    main()