"""Real Chromium E2E tests for the Chromaflow MV3 extension using Playwright."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import threading
import time
from typing import Iterator

from playwright.sync_api import BrowserContext, Page, sync_playwright
import pytest
import uvicorn

from backend.main import app

EXTENSION_DIR = Path(__file__).resolve().parents[2] / "extension"


def _is_port_8000_free() -> bool:
    """Return True if nothing is currently listening on localhost:8000."""
    for host in ("127.0.0.1", "::1"):
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            try:
                if sock.connect_ex((host, 8000)) == 0:
                    return False
            except OSError:
                continue
    return True


def _wait_for_port_8000(expect_open: bool, timeout_sec: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        is_open = False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", 8000)) == 0:
                is_open = True
        if is_open == expect_open:
            return
        time.sleep(0.05)
    state = "open" if expect_open else "closed"
    raise RuntimeError(f"Timed out waiting for port 8000 to become {state}.")


class _ThreadedUvicornServer(uvicorn.Server):
    """Uvicorn server safe to run on a background test thread without signal hooks."""

    def install_signal_handlers(self) -> None:
        return


@contextmanager
def _run_backend_on_port_8000() -> Iterator[None]:
    """Start the real Chromaflow FastAPI app on 127.0.0.1:8000 for E2E checks."""
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=8000,
        log_level="warning",
        access_log=False,
    )
    server = _ThreadedUvicornServer(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5.0
        while not server.started and time.monotonic() < deadline:
            if not thread.is_alive():
                raise RuntimeError("Uvicorn test thread exited before startup completed.")
            time.sleep(0.05)
        _wait_for_port_8000(expect_open=True)
        yield
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        _wait_for_port_8000(expect_open=False)


class _ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


@contextmanager
def _run_wrong_service_on_port_8000() -> Iterator[None]:
    """Serve a non-Chromaflow /health payload on port 8000 to verify contract checks."""

    class WrongServiceHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (BaseHTTPRequestHandler API)
            payload = json.dumps({"status": "ok", "service": "foreign-app"}).encode(
                "utf-8"
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = _ReusableHTTPServer(("127.0.0.1", 8000), WrongServiceHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _wait_for_port_8000(expect_open=True)
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)
        _wait_for_port_8000(expect_open=False)


@contextmanager
def _open_extension_context(tmp_path: Path) -> Iterator[tuple[BrowserContext, str]]:
    """Launch Chromium with the unpacked Chromaflow MV3 extension loaded."""
    user_data_dir = tmp_path / "chromium-profile"
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            channel="chromium",
            headless=True,
            args=[
                f"--disable-extensions-except={EXTENSION_DIR}",
                f"--load-extension={EXTENSION_DIR}",
            ],
        )
        try:
            sw = (
                context.service_workers[0]
                if context.service_workers
                else context.wait_for_event("serviceworker", timeout=10000)
            )
            match = re.match(r"^chrome-extension://([a-p]{32})/", sw.url)
            assert match is not None, f"Unexpected service worker URL: {sw.url}"
            yield context, match.group(1)
        finally:
            context.close()


def _wait_until_settled(page: Page, expected_state: str) -> None:
    """Wait until the popup reaches the expected state and re-enables refresh."""
    page.locator(f'#status-badge[data-state="{expected_state}"]').wait_for(
        state="visible", timeout=10000
    )
    page.wait_for_function(
        "() => !document.getElementById('refresh-btn').disabled",
        timeout=10000,
    )


def _read_storage_and_badge(page: Page) -> tuple[dict, str]:
    snapshot = page.evaluate(
        "async () => (await chrome.storage.local.get('backendHealth')).backendHealth"
    )
    badge = page.evaluate("async () => await chrome.action.getBadgeText({})")
    return snapshot, badge


def test_extension_e2e_offline_online_recovery_and_contract_check(
    tmp_path: Path,
) -> None:
    """Verify full MV3 popup <-> service worker <-> FastAPI health lifecycle in Chromium."""
    port_free = _is_port_8000_free()

    with _open_extension_context(tmp_path) as (context, extension_id):
        page = context.new_page()
        page_errors: list[str] = []
        console_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text)
            if msg.type == "error"
            else None,
        )

        page.goto(f"chrome-extension://{extension_id}/popup.html")

        if not port_free:
            # Port 8000 already hosts a live backend; verify online contract cleanly.
            _wait_until_settled(page, "online")
            assert page.locator("#status-label").text_content() == "Verbunden"
            assert page.locator("#service-value").text_content() == "chromaflow-backend"
            snapshot, badge = _read_storage_and_badge(page)
            assert snapshot["state"] == "online"
            assert badge == "OK"
            assert page_errors == []
            pytest.skip(
                "Port 8000 already occupied; verified live online flow only (skipped offline/contract subphases)."
            )

        # Phase 1: Backend offline on initial open
        _wait_until_settled(page, "offline")
        assert page.locator("#status-label").text_content() == "Offline"
        assert page.locator("#service-value").text_content() == "—"
        hint_locator = page.locator("#hint-box")
        assert hint_locator.is_visible()
        assert "python3 backend/main.py" in (hint_locator.text_content() or "")
        snapshot, badge = _read_storage_and_badge(page)
        assert snapshot["state"] == "offline"
        assert badge == "OFF"

        # Phase 2: Start real FastAPI backend and click refresh
        with _run_backend_on_port_8000():
            page.locator("#refresh-btn").click()
            _wait_until_settled(page, "online")

            assert page.locator("#status-label").text_content() == "Verbunden"
            assert page.locator("#service-value").text_content() == "chromaflow-backend"
            latency_text = page.locator("#latency-value").text_content() or ""
            assert re.fullmatch(r"\d+ ms", latency_text)
            assert not hint_locator.is_visible()

            snapshot, badge = _read_storage_and_badge(page)
            assert snapshot["state"] == "online"
            assert snapshot["service"] == "chromaflow-backend"
            assert badge == "OK"

        # Phase 3: Backend stopped -> clean fallback to offline
        page.locator("#refresh-btn").click()
        _wait_until_settled(page, "offline")
        assert page.locator("#status-label").text_content() == "Offline"
        snapshot, badge = _read_storage_and_badge(page)
        assert snapshot["state"] == "offline"
        assert badge == "OFF"

        # Phase 4: Foreign server on port 8000 -> contract mismatch error
        with _run_wrong_service_on_port_8000():
            page.locator("#refresh-btn").click()
            _wait_until_settled(page, "error")
            assert page.locator("#status-label").text_content() == "Vertragsfehler"
            assert hint_locator.is_visible()
            assert "chromaflow-backend" in (hint_locator.text_content() or "")
            snapshot, badge = _read_storage_and_badge(page)
            assert snapshot["state"] == "error"
            assert badge == "ERR"

        assert page_errors == [], f"Unexpected extension page errors: {page_errors}"
        # Only assert zero console errors during clean checks (Chromium logs ERR_CONNECTION_REFUSED in offline phases)
        unexpected_console = [
            err for err in console_errors if "ERR_CONNECTION_REFUSED" not in err
        ]
        assert unexpected_console == [], f"Unexpected console errors: {unexpected_console}"
