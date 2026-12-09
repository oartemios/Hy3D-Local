"""MCP stdio handshake smoke test: initialize + tools/list against server.py.

Guards the contract that broke silently before: a syntax error, a bad import or
an SDK regression must not let a PR disable the MCP server unnoticed.
Runs the real server as a subprocess; no ComfyUI needed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SERVER = REPO / "mcp" / "server.py"
PROTOCOL_VERSION = "2024-11-05"

EXPECTED_TOOLS = {
    "generate_3d",
    "generate_3d_from_image",
    "start_text_to_3d",
    "start_image_to_3d",
    "job_status",
    "wait_for_job",
    "cancel_job",
    "copy_result",
    "list_outputs",
    "server_status",
    "free_memory",
}


@pytest.fixture(scope="module")
def mcp_available():
    pytest.importorskip("mcp", reason="MCP SDK not installed")
    if not SERVER.exists():
        pytest.skip(f"server not found: {SERVER}")


def _reader(proc, out: list) -> None:
    """Collect parsed stdout frames in a background thread."""
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass  # server logs, banners


def _wait_for(out: list, pred, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for msg in out:
            if pred(msg):
                return msg
        time.sleep(0.1)
    return None


def run_handshake() -> dict:
    if os.name == "nt":
        venv_python = REPO / "mcp" / ".venv" / "Scripts" / "python.exe"
    else:
        venv_python = REPO / "mcp" / ".venv" / "bin" / "python"
    python = str(venv_python) if venv_python.exists() else sys.executable
    proc = subprocess.Popen(
        [python, str(SERVER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(REPO / "mcp"),
    )
    frames: list[dict] = []
    reader = threading.Thread(target=_reader, args=(proc, frames), daemon=True)
    reader.start()

    def send(obj: dict) -> None:
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    try:
        send({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "hy3d-ci", "version": "0"},
            },
        })
        init = _wait_for(frames, lambda m: m.get("id") == 1)
        assert init is not None, "no initialize response (server did not answer)"
        assert "result" in init, f"initialize error: {init.get('error')}"
        assert init["result"]["serverInfo"]["name"] == "hy3d-local"

        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        listing = _wait_for(frames, lambda m: m.get("id") == 2)
        assert listing is not None, "no tools/list response"
        assert "result" in listing, f"tools/list error: {listing.get('error')}"
        return listing["result"]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_handshake_and_tools(mcp_available):
    result = run_handshake()
    names = {tool["name"] for tool in result["tools"]}
    assert EXPECTED_TOOLS <= names, f"missing tools: {EXPECTED_TOOLS - names}"


def test_tools_have_descriptions(mcp_available):
    result = run_handshake()
    for tool in result["tools"]:
        assert tool.get("description"), f"tool {tool['name']} has no description"
        schema = tool.get("inputSchema") or {}
        assert schema.get("type") == "object", f"tool {tool['name']} has no input schema"
