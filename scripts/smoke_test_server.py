#!/usr/bin/env python3
"""Live dual-startup smoke test for the Chromaflow FastAPI backend.

Starts the backend sequentially via both documented entry points (Uvicorn CLI
and `python3 backend/main.py` without PYTHONPATH), verifies GET /health returns
HTTP 200 with the expected JSON payload, shuts down each process group cleanly,
and asserts that port 8000 is released afterwards.
"""

import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
if not (REPO_ROOT / "backend" / "main.py").is_file():
    raise RuntimeError(f"Could not locate Chromaflow backend/main.py under {REPO_ROOT}")

HEALTH_URL = "http://127.0.0.1:8000/health"
EXPECTED_PAYLOAD = {"status": "ok", "service": "chromaflow-backend"}
PORT = 8000


def is_port_free(port: int = PORT) -> bool:
    """Checks whether TCP port on 0.0.0.0 is available to bind."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", port))
        sock.close()
        return True
    except OSError:
        sock.close()
        return False


def wait_for_port_free(port: int = PORT, timeout: float = 5.0) -> bool:
    """Waits until the given TCP port becomes free or timeout expires."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_port_free(port):
            return True
        time.sleep(0.2)
    return is_port_free(port)


def _terminate_process_group(proc: subprocess.Popen[str]) -> None:
    """Cleanly terminates a subprocess and its entire reloader process group."""
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            os.killpg(pgid, signal.SIGKILL)
            proc.wait(timeout=2)
    except ProcessLookupError:
        pass


def smoke_test_command(label: str, cmd: list[str]) -> None:
    """Starts the server with cmd, checks /health, and verifies clean shutdown."""
    if not is_port_free(PORT):
        raise RuntimeError(f"{label}: Port {PORT} is already occupied before starting.")

    env = os.environ.copy()
    env.pop("PYTHONPATH", None)

    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )

    try:
        deadline = time.monotonic() + 10.0
        last_error: Exception | None = None

        while time.monotonic() < deadline:
            if proc.poll() is not None:
                output, _ = proc.communicate(timeout=2)
                raise RuntimeError(
                    f"{label}: process exited prematurely with code {proc.returncode}:\n{output}"
                )

            try:
                with urllib.request.urlopen(HEALTH_URL, timeout=1.0) as resp:
                    if resp.status == 200:
                        payload = json.loads(resp.read().decode("utf-8"))
                        if payload != EXPECTED_PAYLOAD:
                            raise AssertionError(
                                f"{label}: unexpected /health payload: {payload}"
                            )
                        print(f"✔ {label}: HTTP {resp.status}, payload={payload}")
                        return
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                last_error = exc

            time.sleep(0.25)

        raise RuntimeError(
            f"{label}: timed out waiting for {HEALTH_URL} (last error: {last_error})"
        )
    finally:
        _terminate_process_group(proc)
        if not wait_for_port_free(PORT, timeout=5.0):
            raise RuntimeError(f"{label}: Port {PORT} remained occupied after shutdown.")


def main() -> int:
    """Runs the dual-startup live server smoke test."""
    commands = [
        (
            "Uvicorn CLI (--reload)",
            ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"],
        ),
        (
            "Direct script (python3 backend/main.py)",
            [sys.executable, "backend/main.py"],
        ),
    ]

    try:
        for label, cmd in commands:
            smoke_test_command(label, cmd)
        print(f"✔ Port {PORT} is free after smoke tests.")
        return 0
    except Exception as exc:
        print(f"✖ Server smoke test failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
