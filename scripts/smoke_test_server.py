#!/usr/bin/env python3
"""Live dual-startup smoke test for the Chromaflow FastAPI backend.

Starts the backend sequentially via both documented entry points (Uvicorn CLI
and `python3 backend/main.py` without PYTHONPATH), verifies GET /health,
executes a live POST /api/analyze request with synthetic audio + valid extension
Origin, verifies that untrusted cross-origin POST requests are blocked (HTTP 403),
shuts down each process group cleanly, and asserts port 8000 is released.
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

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np
from backend.synth import generate_chord, generate_click_track, to_wav_bytes

BASE_URL = "http://127.0.0.1:8000"
HEALTH_URL = f"{BASE_URL}/health"
ANALYZE_URL = f"{BASE_URL}/api/analyze"
MATCHES_URL = f"{BASE_URL}/api/matches"
EXPECTED_HEALTH = {"status": "ok", "service": "chromaflow-backend"}
VALID_EXT_ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
EVIL_ORIGIN = "https://evil.example"
PORT = 8000


def _build_smoke_wav() -> bytes:
    """Builds a deterministic 5s A Minor + 128 BPM WAV payload for live testing."""
    sr = 44100
    chord = generate_chord([220.00, 261.63, 329.63], duration_sec=5.0, sample_rate=sr, amplitude=0.6)
    clicks = generate_click_track(bpm=128.0, duration_sec=5.0, sample_rate=sr, amplitude=0.35)
    mixed = np.clip(chord + clicks, -1.0, 1.0).astype(np.float32)
    return to_wav_bytes(mixed, sample_rate=sr)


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


def _verify_live_analyze_and_security(label: str, wav_bytes: bytes) -> None:
    """Verifies live DSP analysis (HTTP 200) and cross-origin blocking (HTTP 403)."""
    req_ok = urllib.request.Request(
        ANALYZE_URL,
        data=wav_bytes,
        method="POST",
        headers={
            "Content-Type": "audio/wav",
            "Origin": VALID_EXT_ORIGIN,
        },
    )
    with urllib.request.urlopen(req_ok, timeout=10.0) as resp:
        if resp.status != 200:
            raise AssertionError(f"{label}: expected HTTP 200 from /api/analyze, got {resp.status}")
        payload = json.loads(resp.read().decode("utf-8"))
        acao = resp.headers.get("access-control-allow-origin")
        nosniff = resp.headers.get("x-content-type-options")

    if payload.get("status") != "ok":
        raise AssertionError(f"{label}: unexpected status in /api/analyze: {payload}")
    if payload.get("key") != "A Minor":
        raise AssertionError(f"{label}: expected key 'A Minor', got {payload}")
    bpm = payload.get("bpm")
    if bpm is None or abs(bpm - 128.0) > 1.5:
        raise AssertionError(f"{label}: expected bpm ~128.0, got {payload}")
    if payload.get("duration") != 5.0:
        raise AssertionError(f"{label}: expected duration 5.0, got {payload}")
    if acao != VALID_EXT_ORIGIN:
        raise AssertionError(f"{label}: expected ACAO={VALID_EXT_ORIGIN!r}, got {acao!r}")
    if nosniff != "nosniff":
        raise AssertionError(f"{label}: expected X-Content-Type-Options='nosniff', got {nosniff!r}")

    print(
        f"✔ {label} (/api/analyze): HTTP 200, key={payload['key']}, "
        f"bpm={payload['bpm']}, duration={payload['duration']}"
    )

    match_body = json.dumps(
        {"bpm": payload["bpm"], "key": payload["key"], "genre": "Tech House", "limit": 5}
    ).encode("utf-8")
    req_matches = urllib.request.Request(
        MATCHES_URL,
        data=match_body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Origin": VALID_EXT_ORIGIN,
        },
    )
    with urllib.request.urlopen(req_matches, timeout=10.0) as mresp:
        if mresp.status != 200:
            raise AssertionError(f"{label}: expected HTTP 200 from /api/matches, got {mresp.status}")
        mpayload = json.loads(mresp.read().decode("utf-8"))
    if mpayload.get("status") != "ok" or not mpayload.get("matches"):
        raise AssertionError(f"{label}: unexpected /api/matches payload: {mpayload}")
    print(
        f"✔ {label} (/api/matches): HTTP 200, source={mpayload['catalog_source']} "
        f"({mpayload['catalog_size']} tracks), returned={len(mpayload['matches'])}"
    )

    req_evil = urllib.request.Request(
        ANALYZE_URL,
        data=wav_bytes[:512],
        method="POST",
        headers={
            "Content-Type": "audio/wav",
            "Origin": EVIL_ORIGIN,
        },
    )
    try:
        with urllib.request.urlopen(req_evil, timeout=5.0) as resp:
            raise AssertionError(
                f"{label}: expected HTTP 403 for untrusted Origin {EVIL_ORIGIN}, got {resp.status}"
            )
    except urllib.error.HTTPError as exc:
        if exc.code != 403:
            raise AssertionError(
                f"{label}: expected HTTP 403 for untrusted Origin {EVIL_ORIGIN}, got {exc.code}"
            ) from exc
        exc.close()

    print(f"✔ {label} (Cross-Origin Guard): HTTP 403 blocked Origin={EVIL_ORIGIN}")


def smoke_test_command(label: str, cmd: list[str], wav_bytes: bytes) -> None:
    """Starts the server with cmd, checks /health, /api/analyze, CORS guard, and shutdown."""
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
                        if payload != EXPECTED_HEALTH:
                            raise AssertionError(
                                f"{label}: unexpected /health payload: {payload}"
                            )
                        print(f"✔ {label} (/health): HTTP {resp.status}, payload={payload}")
                        _verify_live_analyze_and_security(label, wav_bytes)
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
    wav_bytes = _build_smoke_wav()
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
            smoke_test_command(label, cmd, wav_bytes)
        print(f"✔ Port {PORT} is free after smoke tests.")
        return 0
    except Exception as exc:
        print(f"✖ Server smoke test failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
