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
                "--autoplay-policy=no-user-gesture-required",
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


def _count_offscreen_contexts(page: Page) -> int:
    return int(
        page.evaluate(
            "async () => (await chrome.runtime.getContexts({ contextTypes: ['OFFSCREEN_DOCUMENT'] })).length"
        )
    )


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


def test_extension_e2e_offscreen_lifecycle_reconciliation_and_capture_ui(
    tmp_path: Path,
) -> None:
    """Verify MV3 Offscreen lifecycle, rollback, reconciliation, badge priority, and popup capture UI."""
    with _open_extension_context(tmp_path) as (context, extension_id):
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(f"chrome-extension://{extension_id}/popup.html")

        # 1. Initial idle capture state and zero offscreen documents
        page.locator('#capture-badge[data-capture-state="idle"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-label").text_content() == "Inaktiv"
        assert page.locator("#capture-toggle-label").text_content() == "Tab-Audio starten"
        assert _count_offscreen_contexts(page) == 0

        # 2. Clicking start on extension page fails gracefully without leaking an offscreen doc
        page.locator("#capture-toggle-btn").click()
        page.locator('#capture-badge[data-capture-state="error"]').wait_for(
            state="visible", timeout=10000
        )
        page.wait_for_function(
            "() => !document.getElementById('capture-toggle-btn').disabled",
            timeout=10000,
        )
        capture_error_el = page.locator("#capture-error")
        assert capture_error_el.is_visible()
        assert len((capture_error_el.text_content() or "").strip()) > 0
        assert _count_offscreen_contexts(page) == 0

        # 3. Invalid streamId creates offscreen doc, rejects getUserMedia, and rolls back cleanly
        start_result = page.evaluate(
            """async () => await chrome.runtime.sendMessage({
                type: 'chromaflow:start-capture',
                streamId: 'invalid-test-stream-id',
                tabId: 42
            })"""
        )
        assert start_result["state"] == "error"
        assert start_result["error"]
        assert _count_offscreen_contexts(page) == 0

        # 4. Open offscreen.html directly, probe OFFSCREEN_GET_STATUS, then STOP_CAPTURE cleans it up
        page.evaluate(
            """async () => {
                await chrome.offscreen.createDocument({
                    url: 'offscreen.html',
                    reasons: ['USER_MEDIA'],
                    justification: 'E2E offscreen status and teardown verification'
                });
            }"""
        )
        assert _count_offscreen_contexts(page) == 1

        offscreen_status = page.evaluate(
            """async () => await chrome.runtime.sendMessage({
                target: 'offscreen',
                type: 'chromaflow:offscreen-get-status'
            })"""
        )
        assert offscreen_status["ok"] is True
        assert offscreen_status["capturing"] is False

        stop_result = page.evaluate(
            "async () => await chrome.runtime.sendMessage({ type: 'chromaflow:stop-capture' })"
        )
        assert stop_result["state"] == "idle"
        assert _count_offscreen_contexts(page) == 0

        # 5. Simulated capturing snapshot updates popup & LIVE badge; GET_CAPTURE_STATE reconciles back to idle
        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    captureState: {
                        state: 'capturing',
                        tabId: 77,
                        sampleRate: 48000,
                        channelCount: 2,
                        passthroughActive: true,
                        startedAt: new Date().toISOString(),
                        error: null,
                        updatedAt: new Date().toISOString()
                    }
                });
            }"""
        )
        page.locator('#capture-badge[data-capture-state="capturing"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-source-value").text_content() == "Tab #77"
        assert page.locator("#capture-sample-rate").text_content() == "48.0 kHz (2 Ch)"
        assert page.locator("#capture-passthrough").text_content() == "Aktiv (Hörbar)"
        assert page.locator("#capture-toggle-label").text_content() == "Capture stoppen"
        page.wait_for_function(
            "async () => (await chrome.action.getBadgeText({})) === 'LIVE'",
            timeout=10000,
        )

        reconciled = page.evaluate(
            "async () => await chrome.runtime.sendMessage({ type: 'chromaflow:get-capture-state' })"
        )
        assert reconciled["state"] == "idle"
        page.locator('#capture-badge[data-capture-state="idle"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-toggle-label").text_content() == "Tab-Audio starten"
        page.wait_for_function(
            "async () => (await chrome.action.getBadgeText({})) !== 'LIVE'",
            timeout=10000,
        )

        assert page_errors == [], f"Unexpected extension page errors: {page_errors}"


def test_extension_e2e_web_audio_passthrough_graph_and_teardown(
    tmp_path: Path,
) -> None:
    """Verify real Chromium Web Audio passthrough signal flow, RMS tap, and idempotent teardown."""
    with _open_extension_context(tmp_path) as (context, extension_id):
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(f"chrome-extension://{extension_id}/popup.html")

        result = page.evaluate(
            """async () => {
                const { createCaptureAudioGraph } = await import('./offscreen/audio_graph.js');

                // Phase A: Active 440 Hz sine stream -> createCaptureAudioGraph -> measure non-zero RMS
                const sourceCtx = new AudioContext();
                if (sourceCtx.state === 'suspended') {
                    await sourceCtx.resume();
                }
                const osc = sourceCtx.createOscillator();
                osc.type = 'sine';
                osc.frequency.value = 440;
                const gain = sourceCtx.createGain();
                gain.gain.value = 0.5;
                const streamDest = sourceCtx.createMediaStreamDestination();
                osc.connect(gain);
                gain.connect(streamDest);
                osc.start();

                let manualEndedCount = 0;
                const graph = await createCaptureAudioGraph(streamDest.stream, {
                    onTrackEnded: () => {
                        manualEndedCount += 1;
                    },
                });

                let peakRms = 0;
                for (let i = 0; i < 20; i += 1) {
                    peakRms = Math.max(peakRms, graph.measureRms());
                    if (peakRms > 0.05) {
                        break;
                    }
                    await new Promise((resolve) => setTimeout(resolve, 25));
                }

                const infoBeforeDispose = graph.getInfo();
                const trackBeforeDispose = streamDest.stream.getAudioTracks()[0].readyState;

                // Idempotent dispose must close AudioContext without triggering onTrackEnded
                await graph.dispose();
                await graph.dispose();

                const infoAfterDispose = graph.getInfo();
                const trackAfterDispose = streamDest.stream.getAudioTracks()[0].readyState;
                const rmsAfterDispose = graph.measureRms();

                osc.stop();
                await sourceCtx.close();

                // Phase B: Unexpected external track end must trigger onTrackEnded once and dispose graph
                const sourceCtx2 = new AudioContext();
                if (sourceCtx2.state === 'suspended') {
                    await sourceCtx2.resume();
                }
                const osc2 = sourceCtx2.createOscillator();
                const streamDest2 = sourceCtx2.createMediaStreamDestination();
                osc2.connect(streamDest2);
                osc2.start();

                let externalEndedCount = 0;
                const graph2 = await createCaptureAudioGraph(streamDest2.stream, {
                    onTrackEnded: () => {
                        externalEndedCount += 1;
                    },
                });

                const track2 = streamDest2.stream.getAudioTracks()[0];
                track2.stop();
                track2.dispatchEvent(new Event('ended'));

                for (let i = 0; i < 20; i += 1) {
                    if (externalEndedCount >= 1 && graph2.disposed) {
                        break;
                    }
                    await new Promise((resolve) => setTimeout(resolve, 25));
                }

                const graph2Disposed = graph2.disposed;
                const graph2CtxState = graph2.audioContext.state;

                osc2.stop();
                await sourceCtx2.close();

                return {
                    peakRms,
                    infoBeforeDispose,
                    trackBeforeDispose,
                    infoAfterDispose,
                    trackAfterDispose,
                    rmsAfterDispose,
                    manualEndedCount,
                    externalEndedCount,
                    graph2Disposed,
                    graph2CtxState,
                };
            }"""
        )

        assert result["infoBeforeDispose"]["audioContextState"] == "running"
        assert result["infoBeforeDispose"]["sampleRate"] >= 8000
        assert result["infoBeforeDispose"]["channelCount"] >= 1
        assert result["infoBeforeDispose"]["passthroughActive"] is True
        assert result["trackBeforeDispose"] == "live"
        assert result["peakRms"] > 0.05

        assert result["infoAfterDispose"]["audioContextState"] == "closed"
        assert result["infoAfterDispose"]["passthroughActive"] is False
        assert result["infoAfterDispose"]["disposed"] is True
        assert result["trackAfterDispose"] == "ended"
        assert result["rmsAfterDispose"] == 0
        assert result["manualEndedCount"] == 0

        assert result["externalEndedCount"] == 1
        assert result["graph2Disposed"] is True
        assert result["graph2CtxState"] == "closed"

        assert page_errors == [], f"Unexpected extension page errors: {page_errors}"
