"""Real Chromium E2E tests for the Chromaflow MV3 extension using Playwright."""

from contextlib import contextmanager, nullcontext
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

from backend.main import app, buffer_manager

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
            assert page.locator("#status-label").text_content() == "ONLINE"
            assert re.fullmatch(
                r"· \d+ms", page.locator("#header-latency").text_content() or ""
            )
            assert not page.locator("#diagnostics-drawer").is_visible()
            page.locator("#status-badge").click()
            assert page.locator("#diagnostics-drawer").is_visible()
            assert page.locator("#service-value").text_content() == "chromaflow-backend"
            page.locator("#status-badge").click()
            assert not page.locator("#diagnostics-drawer").is_visible()
            snapshot, badge = _read_storage_and_badge(page)
            assert snapshot["state"] == "online"
            assert badge == "OK"
            assert page_errors == []
            pytest.skip(
                "Port 8000 already occupied; verified live online flow only (skipped offline/contract subphases)."
            )

        # Phase 1: Backend offline on initial open -> diagnostics drawer auto-expands
        _wait_until_settled(page, "offline")
        assert page.locator("#status-label").text_content() == "OFFLINE"
        assert not page.locator("#header-latency").is_visible()
        drawer_locator = page.locator("#diagnostics-drawer")
        assert drawer_locator.is_visible()
        assert page.locator("#service-value").text_content() == "—"
        hint_locator = page.locator("#hint-box")
        assert hint_locator.is_visible()
        assert "python3 backend/main.py" in (hint_locator.text_content() or "")
        snapshot, badge = _read_storage_and_badge(page)
        assert snapshot["state"] == "offline"
        assert badge == "OFF"

        # Toggle drawer manually while OFFLINE -> OFFLINE->ONLINE transition must still auto-collapse it
        page.locator("#status-badge").click()
        assert not drawer_locator.is_visible()
        page.locator("#status-badge").click()
        assert drawer_locator.is_visible()

        # Phase 2: Start real FastAPI backend and click refresh -> drawer collapses on recovery + manual toggle works
        with _run_backend_on_port_8000():
            page.locator("#refresh-btn").click()
            _wait_until_settled(page, "online")

            assert page.locator("#status-label").text_content() == "ONLINE"
            assert re.fullmatch(
                r"· \d+ms", page.locator("#header-latency").text_content() or ""
            )
            assert not drawer_locator.is_visible()

            page.locator("#status-badge").click()
            assert drawer_locator.is_visible()
            assert page.locator("#status-badge").get_attribute("aria-expanded") == "true"
            assert page.locator("#service-value").text_content() == "chromaflow-backend"
            latency_text = page.locator("#latency-value").text_content() or ""
            assert re.fullmatch(r"\d+ ms", latency_text)
            assert not hint_locator.is_visible()

            page.locator("#status-badge").click()
            assert not drawer_locator.is_visible()
            assert page.locator("#status-badge").get_attribute("aria-expanded") == "false"

            snapshot, badge = _read_storage_and_badge(page)
            assert snapshot["state"] == "online"
            assert snapshot["service"] == "chromaflow-backend"
            assert badge == "OK"

        # Phase 3: Backend stopped -> clean fallback to offline + drawer re-opens automatically
        page.locator("#refresh-btn").click()
        _wait_until_settled(page, "offline")
        assert page.locator("#status-label").text_content() == "OFFLINE"
        assert drawer_locator.is_visible()
        assert hint_locator.is_visible()
        snapshot, badge = _read_storage_and_badge(page)
        assert snapshot["state"] == "offline"
        assert badge == "OFF"

        # Toggle drawer manually while OFFLINE -> OFFLINE->ONLINE transition must still auto-collapse it
        page.locator("#status-badge").click()
        assert not drawer_locator.is_visible()
        page.locator("#status-badge").click()
        assert drawer_locator.is_visible()

        # Phase 4: Foreign server on port 8000 -> contract mismatch error + drawer visible
        with _run_wrong_service_on_port_8000():
            page.locator("#refresh-btn").click()
            _wait_until_settled(page, "error")
            assert page.locator("#status-label").text_content() == "ERROR"
            assert drawer_locator.is_visible()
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
        assert page.locator("#capture-label").text_content() == "IDLE"
        assert page.locator("#capture-toggle-label").text_content() == "[ REC TAB AUDIO ]"
        assert page.locator("#capture-telemetry").text_content() == "— · PASSTHROUGH OFF"
        assert page.locator("#hero-title").text_content() == "BEREIT FÜR ANALYSE"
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
        assert page.locator("#capture-label").text_content() == "CAPTURING"
        assert (
            page.locator("#capture-telemetry").text_content()
            == "48.0 kHz · 2 Ch · PASSTHROUGH ON"
        )
        assert page.locator("#hero-title").text_content() == "LIVE AUDIO STREAM"
        assert page.locator("#hero-subtitle").text_content() in (
            "Track-Suche startet… · Chromaflow",
            "Track-Suche startet… · AKTIVER TAB",
        )
        assert page.locator("#capture-toggle-label").text_content() == "[ STOP CAPTURE ]"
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
        assert page.locator("#capture-label").text_content() == "IDLE"
        assert page.locator("#capture-toggle-label").text_content() == "[ REC TAB AUDIO ]"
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


def test_extension_e2e_ring_buffer_resample_96khz_and_wav_roundtrip(
    tmp_path: Path,
) -> None:
    """Verify 96 kHz PcmRingBuffer, OfflineAudioContext resampling to 22.05 kHz, WAV encoding, and backend DSP."""
    port_free = _is_port_8000_free()
    backend_ctx = _run_backend_on_port_8000() if port_free else nullcontext()

    try:
        with backend_ctx, _open_extension_context(tmp_path) as (context, extension_id):
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(f"chrome-extension://{extension_id}/popup.html")

            result = page.evaluate(
                """async () => {
                    const { PcmRingBuffer, resampleMonoPcm, encodeWavPcm16 } = await import('./offscreen/pcm_buffer.js');

                    // 1. Verify PcmRingBuffer sliding window wrap-around at 96 kHz
                    const ring = new PcmRingBuffer(96000, 5.0);
                    const totalWrite = 96000 * 6;
                    const chunkLen = 4096;
                    for (let offset = 0; offset < totalWrite; offset += chunkLen) {
                        const len = Math.min(chunkLen, totalWrite - offset);
                        const chunk = new Float32Array(len);
                        for (let i = 0; i < len; i += 1) {
                            chunk[i] = offset + i;
                        }
                        ring.push(chunk);
                    }
                    const win = ring.getWindow();
                    const expectedFirst = totalWrite - ring.capacity;

                    // 2. Verify delta extraction + overflow fallback without gaps or duplicates
                    const deltaRing = new PcmRingBuffer(96000, 5.0);
                    deltaRing.push(new Float32Array(96000 * 1.5));
                    const ext1 = deltaRing.extractPending({ forceFullWindow: false, minDurationSec: 0.5 });
                    deltaRing.acknowledge(ext1.targetAck);
                    const pendingAfterAck = deltaRing.pendingCount;
                    deltaRing.push(new Float32Array(96000 * 1.0));
                    const ext2 = deltaRing.extractPending({ forceFullWindow: false, minDurationSec: 0.5 });
                    deltaRing.push(new Float32Array(96000 * 6.0));
                    const extOverflow = deltaRing.extractPending({ forceFullWindow: false, minDurationSec: 0.5 });

                    // 3. Synthesize 5s A Minor + 128 BPM click track at 96 kHz, resample -> 22.05 kHz WAV -> POST /api/analyze
                    const sr = 96000;
                    const durationSec = 5.0;
                    const nSamples = sr * durationSec;
                    const synthBuf = new PcmRingBuffer(sr, 5.0);
                    const freqs = [220.0, 261.63, 329.63];
                    const beatInterval = 60.0 / 128.0;
                    const clickLenSec = 0.025;
                    const decayTau = clickLenSec / 4.0;

                    const track = new Float32Array(nSamples);
                    for (let i = 0; i < nSamples; i += 1) {
                        const t = i / sr;
                        let chordSum = 0;
                        for (const f of freqs) {
                            chordSum += Math.sin(2 * Math.PI * f * t);
                        }
                        const chordVal = (chordSum / freqs.length) * 0.6;

                        const beatPos = t % beatInterval;
                        let clickVal = 0;
                        if (beatPos < clickLenSec) {
                            clickVal =
                                Math.sin(2 * Math.PI * 1000.0 * beatPos) *
                                Math.exp(-beatPos / decayTau) *
                                0.35;
                        }
                        track[i] = Math.max(-1, Math.min(1, chordVal + clickVal));
                    }

                    for (let offset = 0; offset < track.length; offset += 4096) {
                        synthBuf.push(track.subarray(offset, offset + 4096));
                    }

                    const resampled = await resampleMonoPcm(synthBuf.getWindow(), sr, 22050);
                    const wavBytes = encodeWavPcm16(resampled.samples, resampled.sampleRate);
                    const wavHeader = String.fromCharCode(...wavBytes.slice(0, 4)) + String.fromCharCode(...wavBytes.slice(8, 12));

                    const resp = await fetch('http://localhost:8000/api/analyze', {
                        method: 'POST',
                        headers: { 'Content-Type': 'audio/wav' },
                        body: wavBytes,
                    });
                    const body = await resp.json();

                    return {
                        ringCapacity: ring.capacity,
                        ringSize: ring.size,
                        ringDuration: ring.durationSec,
                        winLength: win.length,
                        winFirst: win[0],
                        winLast: win[win.length - 1],
                        expectedFirst,
                        expectedLast: totalWrite - 1,
                        ext1Len: ext1.samples.length,
                        ext1Full: ext1.isFullWindow,
                        pendingAfterAck,
                        ext2Len: ext2.samples.length,
                        ext2Full: ext2.isFullWindow,
                        overflowFlag: extOverflow.overflowed,
                        overflowFull: extOverflow.isFullWindow,
                        overflowLen: extOverflow.samples.length,
                        resampledRate: resampled.sampleRate,
                        resampledLen: resampled.samples.length,
                        wavHeader,
                        wavByteLength: wavBytes.byteLength,
                        httpStatus: resp.status,
                        body,
                    };
                }"""
            )

            assert result["ringCapacity"] == 480000
            assert result["ringSize"] == 480000
            assert result["ringDuration"] == 5.0
            assert result["winLength"] == 480000
            assert result["winFirst"] == result["expectedFirst"]
            assert result["winLast"] == result["expectedLast"]

            assert result["ext1Len"] == 144000
            assert result["ext1Full"] is False
            assert result["pendingAfterAck"] == 0
            assert result["ext2Len"] == 96000
            assert result["ext2Full"] is False
            assert result["overflowFlag"] is True
            assert result["overflowFull"] is True
            assert result["overflowLen"] == 480000

            assert result["resampledRate"] == 22050
            assert abs(result["resampledLen"] - 22050 * 5) <= 5
            assert result["wavHeader"] == "RIFFWAVE"
            assert result["wavByteLength"] == 44 + result["resampledLen"] * 2

            assert result["httpStatus"] == 200
            assert result["body"]["status"] == "ok"
            assert result["body"]["key"] == "A Minor"
            assert abs(result["body"]["bpm"] - 128.0) <= 2.5
            assert result["body"]["sample_rate"] == 22050
            assert result["body"]["duration"] == pytest.approx(5.0, abs=0.05)

            assert page_errors == [], f"Unexpected extension page errors: {page_errors}"
    finally:
        if port_free:
            buffer_manager.clear_all()


def test_extension_e2e_live_worklet_dispatcher_streaming_and_session_cleanup(
    tmp_path: Path,
) -> None:
    """Verify AudioWorkletNode -> PcmRingBuffer -> AnalysisDispatcher -> FastAPI streaming & DELETE cleanup."""
    port_free = _is_port_8000_free()
    backend_ctx = _run_backend_on_port_8000() if port_free else nullcontext()

    try:
        with backend_ctx, _open_extension_context(tmp_path) as (context, extension_id):
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(f"chrome-extension://{extension_id}/popup.html")

            result = page.evaluate(
                """async () => {
                    const { createCaptureAudioGraph } = await import('./offscreen/audio_graph.js');
                    const { PcmRingBuffer } = await import('./offscreen/pcm_buffer.js');
                    const { createAnalysisDispatcher } = await import('./offscreen/analysis_dispatcher.js');

                    const sourceCtx = new AudioContext();
                    if (sourceCtx.state === 'suspended') {
                        await sourceCtx.resume();
                    }
                    const streamDest = sourceCtx.createMediaStreamDestination();

                    // A Minor polyphonic chord
                    const chordGain = sourceCtx.createGain();
                    chordGain.gain.value = 0.2;
                    chordGain.connect(streamDest);
                    const oscs = [220.0, 261.63, 329.63].map((freq) => {
                        const osc = sourceCtx.createOscillator();
                        osc.type = 'sine';
                        osc.frequency.value = freq;
                        osc.connect(chordGain);
                        osc.start();
                        return osc;
                    });

                    // Sample-accurate 128 BPM percussive click loop in the Web Audio thread
                    const sr = sourceCtx.sampleRate;
                    const beatSamples = Math.round((60.0 / 128.0) * sr);
                    const clickBuffer = sourceCtx.createBuffer(1, beatSamples, sr);
                    const clickData = clickBuffer.getChannelData(0);
                    const clickLen = Math.max(1, Math.round(0.025 * sr));
                    const decayTau = 0.025 / 4.0;
                    for (let i = 0; i < clickLen && i < beatSamples; i += 1) {
                        const t = i / sr;
                        clickData[i] = Math.sin(2 * Math.PI * 1000.0 * t) * Math.exp(-t / decayTau) * 0.4;
                    }
                    const clickSource = sourceCtx.createBufferSource();
                    clickSource.buffer = clickBuffer;
                    clickSource.loop = true;
                    clickSource.connect(streamDest);
                    clickSource.start();

                    let pcmBuffer = null;
                    let workletChunks = 0;
                    const graph = await createCaptureAudioGraph(streamDest.stream, {
                        onPcmChunk: (chunk, sampleRate) => {
                            if (!pcmBuffer) {
                                pcmBuffer = new PcmRingBuffer(sampleRate, 5.0);
                            }
                            pcmBuffer.push(chunk);
                            workletChunks += 1;
                        },
                    });

                    if (!pcmBuffer) {
                        pcmBuffer = new PcmRingBuffer(graph.sampleRate, 5.0);
                    }

                    const updates = [];
                    const dispatcher = createAnalysisDispatcher({
                        sampleRate: graph.sampleRate,
                        buffer: pcmBuffer,
                        dispatchIntervalMs: 1000,
                        minChunkDurationSec: 0.7,
                        onUpdate: (snapshot) => {
                            updates.push(snapshot);
                        },
                    });
                    dispatcher.start();

                    const deadline = performance.now() + 12000;
                    while (performance.now() < deadline) {
                        const settledOk = updates.find(
                            (u) => u.state === 'ok' && typeof u.duration === 'number' && u.duration >= 2.5
                        );
                        if (settledOk) {
                            break;
                        }
                        await new Promise((resolve) => setTimeout(resolve, 100));
                    }

                    const graphInfo = graph.getInfo();
                    const sessionId = dispatcher.sessionId;
                    await dispatcher.stop();
                    await graph.dispose();

                    clickSource.stop();
                    for (const osc of oscs) {
                        osc.stop();
                    }
                    await sourceCtx.close();

                    const deleteProbe = await fetch(
                        `http://localhost:8000/api/sessions/${encodeURIComponent(sessionId)}`,
                        { method: 'DELETE' }
                    );

                    return {
                        workletChunks,
                        graphInfo,
                        sessionId,
                        updates,
                        deleteProbeStatus: deleteProbe.status,
                    };
                }"""
            )

            assert result["workletChunks"] >= 10
            assert result["graphInfo"]["passthroughActive"] is True
            assert result["graphInfo"]["pcmTapActive"] is True
            assert re.fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                result["sessionId"],
            )

            updates = result["updates"]
            assert any(u["state"] == "buffering" for u in updates)
            ok_updates = [u for u in updates if u["state"] == "ok"]
            assert ok_updates, f"Expected at least one 'ok' update, got: {updates}"
            final_ok = ok_updates[-1]
            assert final_ok["key"] == "A Minor"
            assert abs(final_ok["bpm"] - 128.0) <= 3.5
            assert final_ok["duration"] >= 2.0

            # dispatcher.stop() already sent DELETE /api/sessions/{sessionId}, so probing returns 404.
            assert result["deleteProbeStatus"] == 404
            if port_free:
                assert buffer_manager.active_session_count == 0

            assert page_errors == [], f"Unexpected extension page errors: {page_errors}"
    finally:
        if port_free:
            buffer_manager.clear_all()


def test_extension_e2e_dispatcher_error_handling_reconnect_and_popup_analysis_ui(
    tmp_path: Path,
) -> None:
    """Verify fatal 400/403/413 vs. retryable 503/network backoff recovery and popup analysis UI."""
    with _open_extension_context(tmp_path) as (context, extension_id):
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(f"chrome-extension://{extension_id}/popup.html")

        dispatcher_res = page.evaluate(
            """async () => {
                const { PcmRingBuffer } = await import('./offscreen/pcm_buffer.js');
                const {
                    createAnalysisDispatcher,
                    computeBackoffMs,
                    parseRetryAfterMs,
                } = await import('./offscreen/analysis_dispatcher.js');

                // 1. Fatal statuses (400, 403, 413) stop immediately without retries
                const fatalResults = {};
                for (const status of [400, 403, 413]) {
                    const buf = new PcmRingBuffer(22050, 5.0);
                    buf.push(new Float32Array(22050));
                    let calls = 0;
                    const updates = [];
                    const d = createAnalysisDispatcher({
                        sampleRate: 22050,
                        buffer: buf,
                        dispatchIntervalMs: 10,
                        backoffBaseMs: 20,
                        backoffMaxMs: 60,
                        fetchImpl: async () => {
                            calls += 1;
                            return new Response(JSON.stringify({ detail: `err-${status}` }), {
                                status,
                                headers: { 'Content-Type': 'application/json' },
                            });
                        },
                        onUpdate: (snap) => updates.push(snap),
                    });
                    d.start();
                    const deadline = performance.now() + 2000;
                    while (updates.length === 0 && performance.now() < deadline) {
                        await new Promise((r) => setTimeout(r, 15));
                    }
                    await new Promise((r) => setTimeout(r, 60));
                    fatalResults[status] = {
                        calls,
                        state: updates[0]?.state,
                        httpStatus: updates[0]?.httpStatus,
                        error: updates[0]?.error,
                        stopped: d.getState().stopped,
                    };
                    await d.stop();
                }

                // 2. Local pre-flight upload limit guard prevents sending > maxUploadBytes
                const guardBuf = new PcmRingBuffer(22050, 5.0);
                guardBuf.push(new Float32Array(22050));
                let guardCalls = 0;
                const guardUpdates = [];
                const guardDisp = createAnalysisDispatcher({
                    sampleRate: 22050,
                    buffer: guardBuf,
                    dispatchIntervalMs: 10,
                    maxUploadBytes: 128,
                    fetchImpl: async () => {
                        guardCalls += 1;
                        return new Response('{}', { status: 200 });
                    },
                    onUpdate: (snap) => guardUpdates.push(snap),
                });
                guardDisp.start();
                while (guardUpdates.length === 0) {
                    await new Promise((r) => setTimeout(r, 15));
                }
                const guardSummary = {
                    calls: guardCalls,
                    state: guardUpdates[0].state,
                    httpStatus: guardUpdates[0].httpStatus,
                    stopped: guardDisp.getState().stopped,
                };
                await guardDisp.stop();

                // 3. Transient 503 + network TypeError -> exponential backoff -> recovery with reset=true
                const recBuf = new PcmRingBuffer(22050, 5.0);
                recBuf.push(new Float32Array(22050 * 2));
                const seenRequests = [];
                const recUpdates = [];
                const recDisp = createAnalysisDispatcher({
                    sampleRate: 22050,
                    buffer: recBuf,
                    dispatchIntervalMs: 15,
                    backoffBaseMs: 35,
                    backoffMaxMs: 120,
                    fetchImpl: async (url, init) => {
                        const parsed = new URL(url);
                        const idx = seenRequests.length;
                        seenRequests.push({
                            method: init.method,
                            reset: parsed.searchParams.get('reset'),
                            sessionId: parsed.searchParams.get('session_id'),
                        });

                        if (init.method === 'DELETE') {
                            return new Response(JSON.stringify({ status: 'cleared' }), { status: 200 });
                        }
                        if (idx === 0) {
                            // Simulate new PCM arriving while the first request is in-flight.
                            recBuf.push(new Float32Array(22050));
                            return new Response(JSON.stringify({
                                status: 'ok',
                                bpm: 126.0,
                                key: 'C Major',
                                confidence: 0.85,
                                key_confidence: 0.8,
                                bpm_confidence: 0.9,
                                duration: 2.0,
                                sample_rate: 22050,
                                session_id: parsed.searchParams.get('session_id'),
                            }), { status: 200, headers: { 'Content-Type': 'application/json' } });
                        }
                        if (idx === 1) {
                            return new Response(JSON.stringify({ detail: 'busy' }), { status: 503 });
                        }
                        if (idx === 2) {
                            throw new TypeError('Failed to fetch');
                        }
                        return new Response(JSON.stringify({
                            status: 'ok',
                            bpm: 128.0,
                            key: 'A Minor',
                            confidence: 0.91,
                            key_confidence: 0.9,
                            bpm_confidence: 0.92,
                            duration: 3.0,
                            sample_rate: 22050,
                            session_id: parsed.searchParams.get('session_id'),
                        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
                    },
                    onUpdate: (snap) => recUpdates.push(snap),
                });
                recDisp.start();

                const recDeadline = performance.now() + 4000;
                while (performance.now() < recDeadline) {
                    const last = recUpdates[recUpdates.length - 1];
                    if (recUpdates.length >= 4 && last?.state === 'ok' && last?.bpm === 128.0) {
                        break;
                    }
                    await new Promise((r) => setTimeout(r, 15));
                }
                await recDisp.stop();

                return {
                    fatalResults,
                    guardSummary,
                    seenRequests,
                    recUpdates,
                    retryAfter2s: parseRetryAfterMs('2'),
                    backoffWithRetryAfter: computeBackoffMs(1, {
                        baseMs: 1000,
                        maxMs: 15000,
                        retryAfterMs: 3000,
                    }),
                };
            }"""
        )

        for status_code in ("400", "403", "413"):
            item = dispatcher_res["fatalResults"][status_code]
            assert item["calls"] == 1
            assert item["state"] == "error"
            assert item["httpStatus"] == int(status_code)
            assert item["stopped"] is True
            assert status_code in item["error"]

        assert dispatcher_res["guardSummary"]["calls"] == 0
        assert dispatcher_res["guardSummary"]["state"] == "error"
        assert dispatcher_res["guardSummary"]["httpStatus"] == 413
        assert dispatcher_res["guardSummary"]["stopped"] is True

        assert dispatcher_res["retryAfter2s"] == 2000
        assert dispatcher_res["backoffWithRetryAfter"] == 3000

        seen = dispatcher_res["seenRequests"]
        post_reqs = [r for r in seen if r["method"] == "POST"]
        delete_reqs = [r for r in seen if r["method"] == "DELETE"]
        assert len(post_reqs) >= 4
        assert post_reqs[0]["reset"] == "true"
        assert post_reqs[1]["reset"] == "false"
        assert post_reqs[3]["reset"] == "true"
        assert len(delete_reqs) == 1

        rec_updates = dispatcher_res["recUpdates"]
        assert rec_updates[0]["state"] == "ok"
        assert rec_updates[1]["state"] == "reconnecting"
        assert rec_updates[1]["retryCount"] == 1
        assert rec_updates[1]["nextRetryMs"] == 35
        assert rec_updates[1]["bpm"] == 126.0
        assert rec_updates[1]["key"] == "C Major"
        assert rec_updates[2]["state"] == "reconnecting"
        assert rec_updates[2]["retryCount"] == 2
        assert rec_updates[2]["nextRetryMs"] == 70
        assert rec_updates[3]["state"] == "ok"
        assert rec_updates[3]["retryCount"] == 0
        assert rec_updates[3]["bpm"] == 128.0
        assert rec_updates[3]["key"] == "A Minor"

        # 4. Verify popup studio UI rendering across all analysis states and clean STOP_CAPTURE reset
        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'buffering',
                        bpm: null,
                        key: 'A Minor',
                        confidence: 0.72,
                        keyConfidence: 0.72,
                        bpmConfidence: null,
                        duration: 1.5,
                        sampleRate: 22050,
                        bufferedSec: 1.5
                    }
                });
            }"""
        )
        page.locator('#capture-badge[data-studio-state="buffering"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-label").text_content() == "BUFFERING"
        assert page.locator("#analysis-bpm").text_content() == "SYNC…"
        assert page.locator("#analysis-key").text_content() == "A Minor · 8A"

        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'ok',
                        bpm: 128.4,
                        key: 'A Minor',
                        confidence: 0.91,
                        keyConfidence: 0.90,
                        bpmConfidence: 0.92,
                        duration: 5.0,
                        sampleRate: 22050,
                        bufferedSec: 5.0
                    }
                });
            }"""
        )
        page.locator('#capture-badge[data-studio-state="capturing"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-label").text_content() == "CAPTURING"
        assert page.locator("#analysis-bpm").text_content() == "128 BPM"
        assert page.locator("#analysis-key").text_content() == "A Minor · 8A"
        assert page.locator("#analysis-confidence").text_content() == "91%"
        assert "5.0 s @ 22.05 kHz" in (page.locator("#capture-telemetry").text_content() or "")
        assert page.locator("#matching-summary").text_content() == "7A · 8A · 9A · 8B · ±3%"
        assert page.locator("#matching-chips").is_visible()
        assert page.locator("#matching-chips .match-chip").count() == 5
        assert not page.locator("#capture-error").is_visible()

        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'silent',
                        bpm: null,
                        key: null,
                        confidence: 0.0,
                        duration: 5.0,
                        sampleRate: 22050
                    }
                });
            }"""
        )
        page.locator('#capture-badge[data-studio-state="silent"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-label").text_content() == "SILENT"
        assert page.locator("#capture-error").is_visible()
        assert "Kein Audiosignal" in (page.locator("#capture-error").text_content() or "")
        assert page.locator("#analysis-key").text_content() == "KEY —"

        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'error',
                        bpm: null,
                        key: null,
                        confidence: null,
                        error: 'Zugriff vom Backend blockiert (HTTP 403).'
                    }
                });
            }"""
        )
        page.locator('#capture-badge[data-studio-state="error"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-label").text_content() == "ERROR"
        assert page.locator("#capture-error").is_visible()
        assert "HTTP 403" in (page.locator("#capture-error").text_content() or "")

        stop_res = page.evaluate(
            "async () => await chrome.runtime.sendMessage({ type: 'chromaflow:stop-capture' })"
        )
        assert stop_res["state"] == "idle"
        page.locator('#capture-badge[data-studio-state="idle"]').wait_for(
            state="visible", timeout=10000
        )
        assert page.locator("#capture-label").text_content() == "IDLE"
        assert page.locator("#analysis-bpm").text_content() == "BPM —"
        assert page.locator("#analysis-key").text_content() == "KEY —"
        assert page.locator("#analysis-confidence").text_content() == "—"
        assert not page.locator("#capture-error").is_visible()
        assert not page.locator("#matching-chips").is_visible()

        assert page_errors == [], f"Unexpected extension page errors: {page_errors}"


def test_extension_e2e_popup_studio_ui_fonts_camelot_xss_and_vu_port(
    tmp_path: Path,
) -> None:
    """Verify 380x580 studio layout, local WOFF2 fonts, Camelot mapping, VU scaling, XSS safety, beat pulse, and runtime.connect VU port."""
    with _open_extension_context(tmp_path) as (context, extension_id):
        page = context.new_page()
        page.set_viewport_size({"width": 380, "height": 580})
        page_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(f"chrome-extension://{extension_id}/popup.html")
        page.locator('#capture-badge[data-studio-state="idle"]').wait_for(
            state="visible", timeout=10000
        )

        # 0. Verify idle telemetry badges share uniform height, placeholder format, and hidden beat-dot
        idle_badges = page.evaluate(
            """() => {
                const bpm = document.getElementById('bpm-badge');
                const key = document.getElementById('key-badge');
                const genre = document.getElementById('genre-badge');
                const dot = bpm.querySelector('.beat-dot');
                return {
                    texts: [
                        document.getElementById('analysis-bpm').textContent,
                        document.getElementById('analysis-key').textContent,
                        document.getElementById('analysis-genre').textContent,
                    ],
                    heights: [
                        bpm.getBoundingClientRect().height,
                        key.getBoundingClientRect().height,
                        genre.getBoundingClientRect().height,
                    ],
                    dotDisplay: getComputedStyle(dot).display,
                };
            }"""
        )
        assert idle_badges["texts"] == ["BPM —", "KEY —", "GENRE —"]
        assert max(idle_badges["heights"]) - min(idle_badges["heights"]) <= 1.0
        assert idle_badges["dotDisplay"] == "none"

        # 1. Verify bundled WOFF2 fonts loaded + dimensions <= 380x580 even with drawer & error open
        fonts_and_bounds = page.evaluate(
            """async () => {
                await document.fonts.ready;
                const loadedFamilies = Array.from(document.fonts)
                    .filter((f) => f.status === 'loaded')
                    .map((f) => f.family.replace(/["']/g, ''));

                const shell = document.querySelector('.popup-shell');
                const collapsedDims = {
                    scrollWidth: document.documentElement.scrollWidth,
                    scrollHeight: document.documentElement.scrollHeight,
                    shellHeight: shell.getBoundingClientRect().height,
                };

                // Open drawer AND force an analysis error banner simultaneously to test worst-case height
                document.getElementById('diagnostics-drawer').hidden = false;
                document.getElementById('hint-box').textContent = 'Starte in WSL2: python3 backend/main.py';
                document.getElementById('hint-box').hidden = false;
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'ok',
                        bpm: 128,
                        key: 'A Minor',
                        confidence: 0.91,
                        keyConfidence: 0.9,
                        bpmConfidence: 0.92,
                        duration: 5.0,
                        sampleRate: 22050,
                    }
                });
                await new Promise((r) => setTimeout(r, 80));
                const expandedWithChipsDims = {
                    scrollWidth: document.documentElement.scrollWidth,
                    scrollHeight: document.documentElement.scrollHeight,
                    shellHeight: shell.getBoundingClientRect().height,
                };

                document.getElementById('capture-error').textContent = 'Tab-Audio-Capture fehlgeschlagen.';
                document.getElementById('capture-error').hidden = false;
                const worstCaseDims = {
                    scrollWidth: document.documentElement.scrollWidth,
                    scrollHeight: document.documentElement.scrollHeight,
                    shellHeight: shell.getBoundingClientRect().height,
                };

                return {
                    loadedFamilies,
                    collapsedDims,
                    expandedWithChipsDims,
                    worstCaseDims,
                };
            }"""
        )
        assert "Space Grotesk" in fonts_and_bounds["loadedFamilies"]
        assert "JetBrains Mono" in fonts_and_bounds["loadedFamilies"]
        for key in ("collapsedDims", "expandedWithChipsDims", "worstCaseDims"):
            dims = fonts_and_bounds[key]
            assert dims["scrollWidth"] <= 380, f"{key} overflowed width: {dims}"
            assert dims["scrollHeight"] <= 580, f"{key} overflowed height: {dims}"

        # 2. Verify Camelot Wheel (all 24 keys, enharmonics, wrap-around) & VU-Meter pure helpers
        module_checks = page.evaluate(
            """async () => {
                const camelot = await import('./shared/camelot.js');
                const vu = await import('./shared/vu_meter.js');

                const allKeysMapped = Object.keys(camelot.CAMELOT_BY_KEY).map((key) => ({
                    key,
                    mapped: camelot.keyToCamelot(key),
                }));

                const segmentsZones = Array.from({ length: 24 }, (_, idx) =>
                    vu.getSegmentZone(idx, 24)
                );

                return {
                    count24: Object.keys(camelot.CAMELOT_BY_KEY).length,
                    allValid: allKeysMapped.every((e) => e.mapped && e.mapped.code === camelot.CAMELOT_BY_KEY[e.key]),
                    abMinor: camelot.formatKeyWithCamelot('Ab Minor'),
                    ebMajor: camelot.formatKeyWithCamelot('Eb Major'),
                    bbMajor: camelot.formatKeyWithCamelot('Bb Major'),
                    dbMajor: camelot.formatKeyWithCamelot('Db Major'),
                    gbMajor: camelot.formatKeyWithCamelot('Gb Major'),
                    wrap1A: camelot.getHarmonicMatches('G# Minor').map((m) => m.code),
                    wrap12B: camelot.getHarmonicMatches('E Major').map((m) => m.code),
                    bpmRange128: camelot.computeBpmMatchRange(128),
                    dbSilent: vu.rmsToDb(0),
                    dbFullScale: vu.rmsToDb(1),
                    litSilent: vu.dbToLitSegments(-54),
                    litLow: vu.dbToLitSegments(-30),
                    litMid: vu.dbToLitSegments(-26),
                    litPeak: vu.dbToLitSegments(-14),
                    litFull: vu.dbToLitSegments(-6),
                    readoutActive: vu.formatDbReadout(-12.4, { active: true }),
                    readoutIdle: vu.formatDbReadout(-12.4, { active: false }),
                    segmentsZones,
                    dbSmootherCheck: (() => {
                        const ds = vu.createDbDisplaySmoother({ intervalMs: 200, alpha: 0.35 });
                        const t0 = ds.update(-20, { active: true, rms: 0.1, nowMs: 100 });
                        const t1 = ds.update(-10, { active: true, rms: 0.3, nowMs: 150 });
                        const t2 = ds.update(-10, { active: true, rms: 0.3, nowMs: 320 });
                        const tOff = ds.update(-10, { active: false, rms: 0, nowMs: 400 });
                        return { t0, t1, t2, tOff };
                    })(),
                };
            }"""
        )
        assert module_checks["dbSmootherCheck"] == {
            "t0": "-20 dB",
            "t1": "-20 dB",
            "t2": "-14 dB",
            "tOff": "-∞ dB",
        }
        assert module_checks["count24"] == 24
        assert module_checks["allValid"] is True
        assert module_checks["abMinor"] == "G# Minor · 1A"
        assert module_checks["ebMajor"] == "D# Major · 5B"
        assert module_checks["bbMajor"] == "A# Major · 6B"
        assert module_checks["dbMajor"] == "C# Major · 3B"
        assert module_checks["gbMajor"] == "F# Major · 2B"
        assert module_checks["wrap1A"] == ["12A", "1A", "2A", "1B"]
        assert module_checks["wrap12B"] == ["11B", "12B", "1B", "12A"]
        assert module_checks["bpmRange128"] == {
            "center": 128,
            "min": 124,
            "max": 132,
            "tolerancePercent": 3,
        }
        assert module_checks["dbSilent"] == -54
        assert module_checks["dbFullScale"] == 0
        assert module_checks["litSilent"] == 0
        assert module_checks["litLow"] == 12
        assert module_checks["litMid"] == 14
        assert module_checks["litPeak"] == 20
        assert module_checks["litFull"] == 24
        assert module_checks["readoutActive"] == "-12 dB"
        assert module_checks["readoutIdle"] == "-∞ dB"
        assert module_checks["segmentsZones"][:14] == ["low"] * 14
        assert module_checks["segmentsZones"][14:20] == ["mid"] * 6
        assert module_checks["segmentsZones"][20:] == ["peak"] * 4

        # 3. Verify BPM beat pulse + confidence bar + live CSS tooltip + prefers-reduced-motion fallback
        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'ok',
                        bpm: 120.2,
                        key: 'A Minor',
                        confidence: 0.91,
                        keyConfidence: 0.9,
                        bpmConfidence: 0.92,
                        duration: 5.0,
                        sampleRate: 22050
                    }
                });
            }"""
        )
        page.locator('#bpm-badge[data-pulsing="true"]').wait_for(
            state="visible", timeout=10000
        )
        pulse_check = page.evaluate(
            """() => {
                const badge = document.getElementById('bpm-badge');
                const dot = badge.querySelector('.beat-dot');
                const fill = document.getElementById('confidence-fill');
                const tooltipEl = document.getElementById('confidence-tooltip');
                return {
                    cssBpmVar: badge.style.getPropertyValue('--bpm'),
                    animationName: getComputedStyle(dot).animationName,
                    animationDuration: getComputedStyle(dot).animationDuration,
                    fillScale: fill.style.getPropertyValue('--confidence'),
                    tooltip: tooltipEl.textContent,
                    rowHasNativeTitle: document.getElementById('confidence-row').hasAttribute('title'),
                };
            }"""
        )
        assert pulse_check["cssBpmVar"] == "120"
        assert pulse_check["animationName"] == "beat-pulse"
        assert pulse_check["animationDuration"] == "0.5s"
        assert pulse_check["fillScale"] == "0.91"
        assert pulse_check["tooltip"] == "Key: 90% · BPM: 92%"
        assert pulse_check["rowHasNativeTitle"] is False

        # Live update refreshes custom tooltip text & beat duration dynamically
        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'ok',
                        bpm: 150.0,
                        key: 'A Minor',
                        confidence: 0.83,
                        keyConfidence: 0.8,
                        bpmConfidence: 0.85,
                        duration: 5.0,
                        sampleRate: 22050
                    }
                });
            }"""
        )
        page.wait_for_function(
            "() => document.getElementById('confidence-tooltip').textContent === 'Key: 80% · BPM: 85%' && getComputedStyle(document.querySelector('#bpm-badge .beat-dot')).animationDuration === '0.4s'",
            timeout=10000,
        )

        # Verify WCAG 1.4.13 Escape dismissal on confidence tooltip
        tooltip_dismiss = page.evaluate(
            """() => {
                const row = document.getElementById('confidence-row');
                row.focus();
                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
                const dismissedAfterEsc = row.dataset.tooltipDismissed;
                row.blur();
                row.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
                const dismissedAfterBlur = row.dataset.tooltipDismissed;
                return { dismissedAfterEsc, dismissedAfterBlur };
            }"""
        )
        assert tooltip_dismiss["dismissedAfterEsc"] == "true"
        assert tooltip_dismiss["dismissedAfterBlur"] is None

        page.emulate_media(reduced_motion="reduce")
        reduced_anim = page.evaluate(
            "() => getComputedStyle(document.querySelector('#bpm-badge .beat-dot')).animationName"
        )
        assert reduced_anim == "none"
        page.emulate_media(reduced_motion="no-preference")

        # 4. Verify XSS injection payloads render strictly as literal text
        xss_payload = '<img src=x onerror="window.__chromaflowXss=1">'
        page.evaluate(
            """async (payload) => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'ok',
                        bpm: 124,
                        key: payload,
                        confidence: 0.5,
                        duration: 3.0,
                        sampleRate: 22050
                    }
                });
            }""",
            xss_payload,
        )
        page.wait_for_function(
            "() => document.getElementById('analysis-key').textContent.includes('<img')",
            timeout=10000,
        )
        page.evaluate(
            """async (payload) => {
                await chrome.storage.local.set({
                    analysisState: {
                        state: 'error',
                        error: payload
                    }
                });
            }""",
            xss_payload,
        )
        page.locator('#capture-badge[data-studio-state="error"]').wait_for(
            state="visible", timeout=10000
        )
        xss_state = page.evaluate(
            """() => ({
                marker: window.__chromaflowXss,
                imgCount: document.querySelectorAll('img').length,
                errorText: document.getElementById('capture-error').textContent,
            })"""
        )
        assert xss_state["marker"] is None
        assert xss_state["imgCount"] == 0
        assert xss_state["errorText"] == xss_payload

        # 5. Verify real chrome.runtime.connect VU-meter port lifecycle between popup and offscreen
        page.evaluate(
            "async () => await chrome.runtime.sendMessage({ type: 'chromaflow:stop-capture' })"
        )
        page.locator('#capture-badge[data-studio-state="idle"]').wait_for(
            state="visible", timeout=10000
        )
        page.evaluate(
            """async () => {
                await chrome.offscreen.createDocument({
                    url: 'offscreen.html',
                    reasons: ['USER_MEDIA'],
                    justification: 'E2E VU meter port lifecycle check'
                });
            }"""
        )
        status_before = page.evaluate(
            "async () => await chrome.runtime.sendMessage({ target: 'offscreen', type: 'chromaflow:offscreen-get-status' })"
        )
        assert status_before["vuSubscribers"] == 0

        # Simulate active captureState so popup opens chrome.runtime.connect('chromaflow:vu-meter')
        page.evaluate(
            """async () => {
                await chrome.storage.local.set({
                    captureState: {
                        state: 'capturing',
                        tabId: 99,
                        sampleRate: 96000,
                        channelCount: 2,
                        passthroughActive: true,
                        startedAt: new Date().toISOString(),
                        error: null,
                        updatedAt: new Date().toISOString()
                    }
                });
            }"""
        )
        page.wait_for_function(
            """async () => {
                const st = await chrome.runtime.sendMessage({
                    target: 'offscreen',
                    type: 'chromaflow:offscreen-get-status'
                });
                return st && st.vuSubscribers === 1;
            }""",
            timeout=10000,
        )

        # Verify 24 DOM VU segments and exact color-zone distribution
        vu_dom = page.evaluate(
            """() => {
                const segs = Array.from(document.querySelectorAll('#vu-meter .vu-seg'));
                return segs.map((s) => s.dataset.zone);
            }"""
        )
        assert len(vu_dom) == 24
        assert vu_dom[:14] == ["low"] * 14
        assert vu_dom[14:20] == ["mid"] * 6
        assert vu_dom[20:] == ["peak"] * 4

        vu_db_style = page.evaluate(
            """() => {
                const dbEl = document.getElementById('vu-db');
                const badgesEl = document.querySelector('.hero-badges');
                const csDb = getComputedStyle(dbEl);
                return {
                    whiteSpace: csDb.whiteSpace,
                    badgesMinHeight: parseFloat(getComputedStyle(badgesEl).minHeight),
                };
            }"""
        )
        assert vu_db_style["whiteSpace"] == "nowrap"
        assert vu_db_style["badgesMinHeight"] >= 44

        # Simulate popup closing via pagehide -> port disconnects -> vuSubscribers drops back to 0
        page.evaluate("() => window.dispatchEvent(new Event('pagehide'))")
        page.wait_for_function(
            """async () => {
                const st = await chrome.runtime.sendMessage({
                    target: 'offscreen',
                    type: 'chromaflow:offscreen-get-status'
                });
                return st && st.vuSubscribers === 0;
            }""",
            timeout=10000,
        )

        # Stop capture cleans up offscreen doc and resets VU readout
        page.evaluate(
            "async () => await chrome.runtime.sendMessage({ type: 'chromaflow:stop-capture' })"
        )
        page.locator('#capture-badge[data-studio-state="idle"]').wait_for(
            state="visible", timeout=10000
        )
        assert _count_offscreen_contexts(page) == 0
        assert page.locator("#vu-db").text_content() == "-∞ dB"

        assert page_errors == [], f"Unexpected extension page errors: {page_errors}"


def test_extension_e2e_seamless_overlap_discard_resampling_96khz(
    tmp_path: Path,
) -> None:
    """Verify seamless 96 kHz -> 22.05 kHz overlap-discard delta resampling without clicks or drift."""
    with _open_extension_context(tmp_path) as (context, extension_id):
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        page.goto(f"chrome-extension://{extension_id}/popup.html")

        result = page.evaluate(
            """async () => {
                const { RESAMPLE_CONTEXT_PAD_SEC, TARGET_ANALYSIS_SAMPLE_RATE } =
                    await import('./shared/config.js');
                const { PcmRingBuffer, computeResampleAlignment, resampleMonoPcm } =
                    await import('./offscreen/pcm_buffer.js');

                const srcRate = 96000;
                const dstRate = TARGET_ANALYSIS_SAMPLE_RATE;
                const alignment = computeResampleAlignment(srcRate, dstRate);
                const durationSec = 4.0;
                const totalSrcSamples = srcRate * durationSec;

                const sine96 = new Float32Array(totalSrcSamples);
                for (let i = 0; i < totalSrcSamples; i += 1) {
                    sine96[i] = 0.7 * Math.sin((2 * Math.PI * 440 * i) / srcRate);
                }

                const ring = new PcmRingBuffer(srcRate, 5.0);
                const chunkOutputs = [];
                let totalAckedSrc = 0;

                // Feed 4 x 1.0s blocks and extract/resample with overlap-discard padding
                const step = srcRate;
                for (let offset = 0; offset < totalSrcSamples; offset += step) {
                    ring.push(sine96.subarray(offset, offset + step));
                    const extracted = ring.extractPending({
                        forceFullWindow: false,
                        minDurationSec: 0.5,
                        contextPadSec: RESAMPLE_CONTEXT_PAD_SEC,
                        alignQuantum: alignment.stepSrc,
                    });
                    if (!extracted) {
                        continue;
                    }
                    const resampled = await resampleMonoPcm(
                        extracted.samples,
                        srcRate,
                        dstRate,
                        {
                            trimStartSamples: extracted.leftPadSamples || 0,
                            trimEndSamples: extracted.rightPadSamples || 0,
                        }
                    );
                    ring.acknowledge(extracted.targetAck);
                    totalAckedSrc = extracted.targetAck;
                    chunkOutputs.push({
                        coreSrc: extracted.coreSamplesCount,
                        leftPad: extracted.leftPadSamples,
                        rightPad: extracted.rightPadSamples,
                        samples: Array.from(resampled.samples),
                    });
                }

                // Concatenated streamed output vs continuous full-signal reference
                const streamed = [];
                for (const c of chunkOutputs) {
                    for (const s of c.samples) {
                        streamed.push(s);
                    }
                }
                const ref = await resampleMonoPcm(
                    sine96.subarray(0, totalAckedSrc),
                    srcRate,
                    dstRate
                );

                // Measure step continuity across every internal chunk seam vs inner slope
                let maxInnerStep = 0;
                for (let i = 1; i < streamed.length; i += 1) {
                    maxInnerStep = Math.max(
                        maxInnerStep,
                        Math.abs(streamed[i] - streamed[i - 1])
                    );
                }
                const seamJumps = [];
                let cursor = 0;
                for (let k = 0; k < chunkOutputs.length - 1; k += 1) {
                    cursor += chunkOutputs[k].samples.length;
                    const jump = Math.abs(streamed[cursor] - streamed[cursor - 1]);
                    seamJumps.push(jump);
                }

                // Compute interior RMS difference vs single-shot reference (skipping 20ms filter startup)
                const skip = Math.round(dstRate * 0.02);
                const cmpEnd = Math.min(streamed.length, ref.samples.length) - skip;
                let sqErr = 0;
                let count = 0;
                for (let i = skip; i < cmpEnd; i += 1) {
                    const d = streamed[i] - ref.samples[i];
                    sqErr += d * d;
                    count += 1;
                }
                const interiorRmsDiff = count > 0 ? Math.sqrt(sqErr / count) : 1;

                return {
                    alignment,
                    chunkCount: chunkOutputs.length,
                    totalAckedSrc,
                    streamedLength: streamed.length,
                    expectedLength: Math.round((totalAckedSrc * dstRate) / srcRate),
                    maxInnerStep,
                    seamJumps,
                    interiorRmsDiff,
                };
            }"""
        )

        assert result["alignment"] == {"stepSrc": 640, "stepDst": 147, "exact": True}
        assert result["chunkCount"] >= 3
        assert result["streamedLength"] == result["expectedLength"]
        for jump in result["seamJumps"]:
            assert jump <= result["maxInnerStep"] * 1.15, (
                f"Chunk seam discontinuity detected: jump={jump}, maxInner={result['maxInnerStep']}"
            )
        assert result["interiorRmsDiff"] < 0.02
        assert page_errors == [], f"Unexpected extension page errors: {page_errors}"


def test_extension_e2e_track_recognition_cover_proxy_and_idea01_tab_title(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify IDEA-01 tab title, provisional search hint, Shazam upgrade, cover proxy <img>, and cleanup."""
    if not _is_port_8000_free():
        pytest.skip("Port 8000 is already occupied by an external process.")

    import base64
    from backend import main as main_module
    from backend.metadata import CoverProxyCache, ShazamProvider, TrackRecognitionService

    sample_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    )
    monkeypatch.setattr(
        main_module,
        "cover_proxy_cache",
        CoverProxyCache(
            transport=None,
        ),
    )

    async def _fake_shazam(_wav: bytes) -> dict:
        return {
            "track": {
                "title": "Midnight City",
                "subtitle": "M83",
                "genres": {"primary": "Synthpop"},
                "images": {"coverarthq": "https://cdn.shazam.com/midnight.png"},
            }
        }

    import httpx

    fake_cover_cache = CoverProxyCache(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, content=sample_png, headers={"Content-Type": "image/png"})
        )
    )
    fake_service = TrackRecognitionService(
        shazam_provider=ShazamProvider(recognize_fn=_fake_shazam),
        cover_cache=fake_cover_cache,
    )
    monkeypatch.setattr(main_module, "cover_proxy_cache", fake_cover_cache)
    monkeypatch.setattr(main_module, "track_service", fake_service)

    with _run_backend_on_port_8000():
        with _open_extension_context(tmp_path) as (context, extension_id):
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(f"chrome-extension://{extension_id}/popup.html")
            page.locator('#capture-badge[data-studio-state="idle"]').wait_for(
                state="visible", timeout=10000
            )

            # 1. IDEA-01: readable original tabTitle in hero-subtitle, slim telemetry line
            raw_tab_title = "M83 - Midnight City (Official Video) - YouTube"
            page.evaluate(
                """async (title) => {
                    await chrome.storage.local.set({
                        captureState: {
                            state: 'capturing',
                            tabId: 123,
                            tabTitle: title,
                            sampleRate: 96000,
                            channelCount: 2,
                            passthroughActive: true,
                            startedAt: new Date().toISOString(),
                            error: null,
                            updatedAt: new Date().toISOString()
                        },
                        analysisState: {
                            state: 'ok',
                            bpm: 105,
                            key: 'E Minor',
                            confidence: 0.88,
                            duration: 5.0,
                            sampleRate: 22050
                        },
                        trackState: {
                            state: 'buffering',
                            canUpgrade: true,
                            scanAttempts: 0,
                            maxScanAttempts: 3,
                            scanning: false
                        }
                    });
                }""",
                raw_tab_title,
            )
            page.wait_for_function(
                "() => document.getElementById('hero-subtitle').textContent.includes('Track-Suche startet…') && document.getElementById('hero-subtitle').textContent.includes('M83 - Midnight City')",
                timeout=10000,
            )
            assert page.locator("#capture-telemetry").text_content() == "96.0 kHz · 2 Ch · PASSTHROUGH ON"
            assert not page.locator("#identify-btn").is_hidden()
            assert "M83 - Midnight City" in (page.locator("#diag-tab-title-value").text_content() or "")

            # 2. Provisional tab_title match shows transparent search hint (1/3)
            page.evaluate(
                """async () => {
                    await chrome.storage.local.set({
                        trackState: {
                            state: 'matched',
                            source: 'tab_title',
                            title: 'Midnight City',
                            artist: 'M83',
                            genre: 'Electronic',
                            coverUrl: null,
                            isProvisional: true,
                            canUpgrade: true,
                            scanAttempts: 1,
                            maxScanAttempts: 3,
                            scanning: false
                        }
                    });
                }"""
            )
            page.wait_for_function(
                "() => document.getElementById('hero-subtitle').textContent.includes('Vorläufig (Suche 1/3…)')",
                timeout=10000,
            )
            assert page.locator("#hero-title").text_content() == "Midnight City"
            assert page.locator("#analysis-genre").text_content() == "ELECTRONIC"
            assert page.locator("#genre-badge").get_attribute("data-active") == "true"

            # 3. Live /api/identify + /api/cover/{id} through track_recognizer.js
            rec_res = page.evaluate(
                """async (title) => {
                    const { createTrackRecognizer } = await import('./offscreen/track_recognizer.js');
                    const sr = 22050;
                    const total = sr * 5;
                    const pcm = new Float32Array(total);
                    for (let i = 0; i < total; i += 1) {
                        pcm[i] = 0.5 * Math.sin((2 * Math.PI * 440 * i) / sr);
                    }
                    // Build minimal 16-bit WAV
                    const buf = new ArrayBuffer(44 + total * 2);
                    const view = new DataView(buf);
                    const writeStr = (off, s) => { for (let i = 0; i < s.length; i += 1) view.setUint8(off + i, s.charCodeAt(i)); };
                    writeStr(0, 'RIFF');
                    view.setUint32(4, 36 + total * 2, true);
                    writeStr(8, 'WAVEfmt ');
                    view.setUint32(16, 16, true);
                    view.setUint16(20, 1, true);
                    view.setUint16(22, 1, true);
                    view.setUint32(24, sr, true);
                    view.setUint32(28, sr * 2, true);
                    view.setUint16(32, 2, true);
                    view.setUint16(34, 16, true);
                    writeStr(36, 'data');
                    view.setUint32(40, total * 2, true);
                    for (let i = 0; i < total; i += 1) {
                        view.setInt16(44 + i * 2, Math.round(pcm[i] * 32767), true);
                    }
                    await fetch('http://localhost:8000/api/analyze?session_id=e2e-track-41', {
                        method: 'POST',
                        headers: { 'Content-Type': 'audio/wav' },
                        body: buf
                    });

                    const updates = [];
                    const recognizer = createTrackRecognizer({
                        sessionId: 'e2e-track-41',
                        tabTitle: title,
                        onUpdate: (snap) => updates.push(snap),
                    });
                    const snap = await recognizer.identifyNow({ force: true });
                    // Immediate second force call hits backend 3s cooldown; recognizer must preserve matched state
                    const cooldownSnap = await recognizer.identifyNow({ force: true });
                    recognizer.stop();
                    return { snap, cooldownSnap };
                }""",
                raw_tab_title,
            )
            assert rec_res["snap"]["state"] == "matched"
            assert rec_res["snap"]["source"] == "fingerprint"
            assert rec_res["snap"]["title"] == "Midnight City"
            assert rec_res["snap"]["artist"] == "M83"
            assert rec_res["snap"]["genre"] == "Synthpop"
            assert rec_res["snap"]["coverUrl"].startswith("http://localhost:8000/api/cover/")
            assert rec_res["cooldownSnap"]["state"] == "matched"
            assert rec_res["cooldownSnap"]["title"] == "Midnight City"
            assert rec_res["cooldownSnap"]["coverUrl"] == rec_res["snap"]["coverUrl"]

            # 3b. Real MV3 message chain: TRACK_UPDATE -> background.js -> chrome.storage.local -> popup.js
            track_update_res = page.evaluate(
                """async (snapshot) => {
                    return await chrome.runtime.sendMessage({
                        target: 'background',
                        type: 'chromaflow:track-update',
                        tabId: 123,
                        snapshot
                    });
                }""",
                rec_res["cooldownSnap"],
            )
            assert track_update_res["ok"] is True
            assert track_update_res.get("ignored") is not True

            page.locator("#hero-cover-img").wait_for(state="visible", timeout=10000)
            page.wait_for_function(
                "() => { const img = document.getElementById('hero-cover-img'); return Boolean(img && img.complete && img.naturalWidth > 0); }",
                timeout=10000,
            )
            cover_layout = page.evaluate(
                """() => {
                    const img = document.getElementById('hero-cover-img');
                    const svg = document.getElementById('hero-cover-svg');
                    const slot = document.getElementById('hero-cover-slot');
                    const imgRect = img ? img.getBoundingClientRect() : null;
                    const slotRect = slot ? slot.getBoundingClientRect() : null;
                    return {
                        loaded: Boolean(img && img.complete && img.naturalWidth > 0),
                        svgHiddenAttr: svg ? svg.hasAttribute('hidden') : false,
                        svgDisplay: svg ? getComputedStyle(svg).display : null,
                        imgTop: imgRect ? imgRect.top : null,
                        slotTop: slotRect ? slotRect.top : null,
                        imgWidth: imgRect ? imgRect.width : 0,
                        imgHeight: imgRect ? imgRect.height : 0,
                    };
                }"""
            )
            assert cover_layout["loaded"] is True
            assert cover_layout["svgHiddenAttr"] is True
            assert cover_layout["svgDisplay"] == "none"
            assert abs(cover_layout["imgTop"] - cover_layout["slotTop"]) <= 2
            assert cover_layout["imgWidth"] >= 60
            assert cover_layout["imgHeight"] >= 60
            assert page.locator("#hero-title").text_content() == "Midnight City"
            assert page.locator("#hero-subtitle").text_content() == "M83"
            assert page.locator("#analysis-genre").text_content() == "SYNTHPOP"
            assert "matched · fingerprint" in (page.locator("#diag-track-value").text_content() or "")

            # 3c. Clicking #identify-btn when offscreen has no active session must re-enable cleanly via finally
            page.locator("#identify-btn").click()
            page.wait_for_function(
                "() => { const btn = document.getElementById('identify-btn'); return !btn.disabled && btn.dataset.scanning === 'false'; }",
                timeout=10000,
            )

            # 3d. Live UPDATE_TAB_TITLE updates captureState.tabTitle and #diag-tab-title-value
            updated_title = "Daft Punk - Harder Better Faster Stronger - YouTube"
            title_update_res = page.evaluate(
                """async (newTitle) => {
                    return await chrome.runtime.sendMessage({
                        type: 'chromaflow:update-tab-title',
                        tabId: 123,
                        tabTitle: newTitle
                    });
                }""",
                updated_title,
            )
            assert title_update_res["ok"] is True
            page.wait_for_function(
                "() => document.getElementById('diag-tab-title-value').textContent.includes('Harder Better Faster Stronger')",
                timeout=10000,
            )

            # 3e. setTabTitle transition resets to buffering immediately and flushes after titleChangeDelayMs,
            #     and a regimeEpoch jump inside the debounce window schedules a deferred retry instead of dropping.
            transition_res = page.evaluate(
                """async () => {
                    const { createTrackRecognizer } = await import('./offscreen/track_recognizer.js');
                    let identifyCalls = 0;
                    const emitted = [];
                    const recognizer = createTrackRecognizer({
                        sessionId: 'e2e-transition',
                        tabTitle: 'Old Artist - Old Track - YouTube',
                        titleChangeDelayMs: 60,
                        fetchImpl: async () => {
                            identifyCalls += 1;
                            return new Response(JSON.stringify({
                                status: 'matched',
                                source: 'fingerprint',
                                title: 'New Track',
                                artist: 'New Artist',
                                genre: 'Electronic',
                                cover_url: null,
                                is_provisional: false,
                                can_upgrade: false,
                                scan_attempts: 1,
                                max_scan_attempts: 3,
                                next_retry_sec: null,
                                cached: false,
                                session_id: 'e2e-transition'
                            }), { status: 200, headers: { 'Content-Type': 'application/json' } });
                        },
                        onUpdate: (snap) => emitted.push({ state: snap.state, title: snap.title }),
                    });
                    await recognizer.identifyNow({ force: true });
                    recognizer.setTabTitle('New Artist - New Track - YouTube');
                    const immediateState = recognizer.getState().lastSnapshot;
                    await new Promise((r) => setTimeout(r, 150));
                    const callsAfterFlush = identifyCalls;
                    // Regime jump right after identify (within 10s debounce) must schedule retry, not drop
                    recognizer.notifyAnalysis({ status: 'ok', duration: 6.0, regimeEpoch: 1 });
                    const afterRegimeState = recognizer.getState().lastSnapshot;
                    recognizer.stop();
                    return { immediateState, callsAfterFlush, afterRegimeState, emittedCount: emitted.length };
                }"""
            )
            assert transition_res["immediateState"]["state"] == "buffering"
            assert transition_res["immediateState"]["title"] is None
            assert transition_res["callsAfterFlush"] == 2
            assert transition_res["emittedCount"] >= 4

            # 4. Stop capture cleans up trackState, cover img, and tabTitle
            page.evaluate(
                "async () => await chrome.runtime.sendMessage({ type: 'chromaflow:stop-capture' })"
            )
            page.locator('#capture-badge[data-studio-state="idle"]').wait_for(
                state="visible", timeout=10000
            )
            assert page.locator("#hero-cover-img").count() == 0
            assert page.evaluate(
                "() => { const svg = document.getElementById('hero-cover-svg'); return !svg.hasAttribute('hidden') && getComputedStyle(svg).display !== 'none'; }"
            ) is True
            assert page.locator("#hero-title").text_content() == "BEREIT FÜR ANALYSE"
            assert page.locator("#identify-btn").is_hidden()
            assert page_errors == [], f"Unexpected extension page errors: {page_errors}"


def test_extension_e2e_matching_tracks_list_shuffle_platform_links_and_xss(
    tmp_path: Path,
) -> None:
    """Verify Etappe 4.2 live /api/matches UI, scrollable list, shuffle, SVG links, and XSS guard."""
    if not _is_port_8000_free():
        pytest.skip("Port 8000 is already occupied by an external process.")

    with _run_backend_on_port_8000():
        with _open_extension_context(tmp_path) as (context, extension_id):
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(f"chrome-extension://{extension_id}/popup.html")
            _wait_until_settled(page, "online")

            # 1. Verify platform_links.js allowlist directly in Chromium
            link_guard_check = page.evaluate(
                """async () => {
                    const { validatePlatformUrl, createPlatformIconSvg } =
                        await import('./shared/platform_links.js');
                    return {
                        okSpotifyTrack: Boolean(validatePlatformUrl('https://open.spotify.com/track/1eyzqe2QqGZUmfcPZtrIyt', 'spotify')),
                        okYoutube: Boolean(validatePlatformUrl('https://www.youtube.com/results?search_query=test', 'youtube')),
                        okSoundcloud: Boolean(validatePlatformUrl('https://soundcloud.com/search/sounds?q=test', 'soundcloud')),
                        badProto: validatePlatformUrl('http://open.spotify.com/search/test', 'spotify'),
                        badJs: validatePlatformUrl('javascript:alert(1)', 'spotify'),
                        badSpoof: validatePlatformUrl('https://open.spotify.com.evil.example/track/123', 'spotify'),
                        badCrossHost: validatePlatformUrl('https://www.youtube.com/results?search_query=x', 'spotify'),
                        svgTags: ['spotify', 'youtube', 'soundcloud'].map(
                            (p) => createPlatformIconSvg(p, document).tagName.toLowerCase()
                        ),
                    };
                }"""
            )
            assert link_guard_check["okSpotifyTrack"] is True
            assert link_guard_check["okYoutube"] is True
            assert link_guard_check["okSoundcloud"] is True
            assert link_guard_check["badProto"] is None
            assert link_guard_check["badJs"] is None
            assert link_guard_check["badSpoof"] is None
            assert link_guard_check["badCrossHost"] is None
            assert link_guard_check["svgTags"] == ["svg", "svg", "svg"]

            # 2. Simulate active capture + analysis + recognized track -> triggers POST /api/matches
            page.evaluate(
                """async () => {
                    await chrome.storage.local.set({
                        captureState: {
                            state: 'capturing',
                            tabId: 42,
                            tabTitle: 'Mau P - Drugs From Amsterdam - YouTube',
                            sampleRate: 96000,
                            channelCount: 2,
                            passthroughActive: true,
                            startedAt: new Date().toISOString(),
                            error: null,
                            updatedAt: new Date().toISOString()
                        },
                        analysisState: {
                            state: 'ok',
                            bpm: 138.0,
                            key: 'G Minor',
                            confidence: 0.88,
                            keyConfidence: 0.86,
                            bpmConfidence: 0.90,
                            duration: 5.0,
                            sampleRate: 22050,
                            updatedAt: new Date().toISOString()
                        },
                        trackState: {
                            state: 'matched',
                            source: 'fingerprint',
                            title: 'Levels',
                            artist: 'Avicii',
                            genre: 'Dance',
                            coverUrl: null,
                            isProvisional: false,
                            canUpgrade: false,
                            scanAttempts: 1,
                            maxScanAttempts: 3,
                            updatedAt: new Date().toISOString()
                        }
                    });
                }"""
            )

            page.locator("#matching-list .match-row").first.wait_for(
                state="visible", timeout=10000
            )
            page.wait_for_function(
                "() => (document.getElementById('diag-catalog-value')?.textContent || '').includes('Anker: DB')",
                timeout=10000,
            )

            initial_ui = page.evaluate(
                """() => {
                    const rows = Array.from(document.querySelectorAll('#matching-list .match-row'));
                    const firstLinks = rows[0]
                        ? Array.from(rows[0].querySelectorAll('a.platform-link')).map((a) => ({
                            platform: a.dataset.platform,
                            href: a.getAttribute('href'),
                            target: a.getAttribute('target'),
                            rel: a.getAttribute('rel'),
                            hasSvg: Boolean(a.querySelector('svg')),
                        }))
                        : [];
                    const listStyle = getComputedStyle(document.getElementById('matching-list'));
                    return {
                        rowCount: rows.length,
                        ids: rows.map((r) => r.dataset.trackId),
                        titles: rows.map((r) => r.querySelector('.match-title')?.textContent || ''),
                        heroBpm: document.getElementById('analysis-bpm')?.textContent || '',
                        heroKey: document.getElementById('analysis-key')?.textContent || '',
                        firstLinks,
                        summary: document.getElementById('matching-summary')?.textContent || '',
                        diagCatalog: document.getElementById('diag-catalog-value')?.textContent || '',
                        shuffleVisible: !document.getElementById('matching-shuffle-btn').hidden,
                        listOverflowY: listStyle.overflowY,
                        shellHeight: document.querySelector('.popup-shell').getBoundingClientRect().height,
                    };
                }"""
            )
            assert initial_ui["rowCount"] >= 5
            assert "Levels" not in initial_ui["titles"]
            assert initial_ui["heroBpm"] == "126 BPM"
            assert initial_ui["heroKey"] in {"C# Minor · 12A", "B Major · 1B"}
            assert initial_ui["shuffleVisible"] is True
            assert initial_ui["listOverflowY"] == "auto"
            assert initial_ui["shellHeight"] <= 580.5
            assert (
                "11A · 12A · 1A · 12B" in initial_ui["summary"]
                or "12A · 1B · 2B · 1A" in initial_ui["summary"]
            )
            assert "Tracks" in initial_ui["diagCatalog"]
            assert "Anker: DB" in initial_ui["diagCatalog"]

            # 2b. Anti-jitter lock: mutating live analysisState BPM/Key must NOT change locked list, DOM nodes, or DB hero values
            page.evaluate(
                """async () => {
                    window.__firstMatchRowRef = document.querySelector('#matching-list .match-row');
                    await chrome.storage.local.set({
                        analysisState: {
                            state: 'ok',
                            bpm: 172.0,
                            key: 'D Minor',
                            confidence: 0.72,
                            keyConfidence: 0.70,
                            bpmConfidence: 0.74,
                            duration: 5.0,
                            sampleRate: 22050,
                            updatedAt: new Date().toISOString()
                        }
                    });
                    await new Promise((r) => setTimeout(r, 250));
                }"""
            )
            after_jitter = page.evaluate(
                """() => ({
                    sameFirstRowNode: document.querySelector('#matching-list .match-row') === window.__firstMatchRowRef,
                    ids: Array.from(document.querySelectorAll('#matching-list .match-row')).map((r) => r.dataset.trackId),
                    heroBpm: document.getElementById('analysis-bpm')?.textContent || '',
                    heroKey: document.getElementById('analysis-key')?.textContent || '',
                })"""
            )
            assert after_jitter["sameFirstRowNode"] is True
            assert after_jitter["ids"] == initial_ui["ids"]
            assert after_jitter["heroBpm"] == "126 BPM"
            assert after_jitter["heroKey"] == initial_ui["heroKey"]

            assert [l["platform"] for l in initial_ui["firstLinks"]] == [
                "spotify",
                "youtube",
                "soundcloud",
            ]
            for link in initial_ui["firstLinks"]:
                assert link["target"] == "_blank"
                assert link["rel"] == "noopener noreferrer"
                assert link["hasSvg"] is True
                assert link["href"].startswith("https://")
            assert initial_ui["firstLinks"][0]["href"].startswith("https://open.spotify.com/")
            assert initial_ui["firstLinks"][1]["href"].startswith("https://www.youtube.com/results?")
            assert initial_ui["firstLinks"][2]["href"].startswith("https://soundcloud.com/search/sounds?")

            # 3. Click shuffle button -> fetches fresh set of matches
            page.locator("#matching-shuffle-btn").click()
            page.wait_for_function(
                """(prevIds) => {
                    const btn = document.getElementById('matching-shuffle-btn');
                    if (btn.dataset.loading === 'true') return false;
                    const currIds = Array.from(document.querySelectorAll('#matching-list .match-row'))
                        .map((r) => r.dataset.trackId);
                    return currIds.length > 0 && JSON.stringify(currIds) !== JSON.stringify(prevIds);
                }""",
                arg=initial_ui["ids"],
                timeout=10000,
            )

            # 4. Verify match_client strips malicious URLs and keeps XSS payloads harmless
            xss_check = page.evaluate(
                """async () => {
                    const { createMatchClient } = await import('./shared/match_client.js');
                    const client = createMatchClient({
                        fetchImpl: async () => new Response(JSON.stringify({
                            status: 'ok',
                            catalog_source: 'seed',
                            catalog_size: 1,
                            total_candidates: 1,
                            matches: [{
                                id: 'xss-1',
                                title: '<img src=x onerror="window.__matchXss=1">',
                                artist: '<script>window.__matchXss=2</script>',
                                bpm: 128,
                                key: 'A Minor',
                                camelot: '8A',
                                genre: 'House',
                                score: 0.9,
                                camelot_relation: 'same',
                                bpm_delta: 0,
                                links: {
                                    spotify: 'javascript:alert(1)',
                                    youtube: 'https://evil.example/watch?v=1',
                                    soundcloud: 'https://soundcloud.com/search/sounds?q=safe',
                                }
                            }]
                        }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
                    });
                    return await client.fetchMatches({ bpm: 128, key: 'A Minor' });
                }"""
            )
            assert xss_check["ok"] is True
            assert len(xss_check["matches"]) == 1
            assert xss_check["matches"][0]["links"]["spotify"] is None
            assert xss_check["matches"][0]["links"]["youtube"] is None
            assert xss_check["matches"][0]["links"]["soundcloud"] == "https://soundcloud.com/search/sounds?q=safe"

            # 5. Stop capture resets matching list & shuffle button cleanly
            page.evaluate(
                "async () => await chrome.runtime.sendMessage({ type: 'chromaflow:stop-capture' })"
            )
            page.locator('#capture-badge[data-studio-state="idle"]').wait_for(
                state="visible", timeout=10000
            )
            assert page.locator("#matching-list").is_hidden()
            assert page.locator("#matching-shuffle-btn").is_hidden()
            assert page_errors == [], f"Unexpected extension page errors: {page_errors}"
