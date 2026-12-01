"""Static, security, and backend-contract tests for the Chromaflow MV3 extension."""

from html.parser import HTMLParser
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

from backend.main import app
from backend.synth import generate_chord, to_wav_bytes

REPO_ROOT = Path(__file__).resolve().parents[2]
EXTENSION_DIR = REPO_ROOT / "extension"
MANIFEST_PATH = EXTENSION_DIR / "manifest.json"
CONFIG_JS_PATH = EXTENSION_DIR / "shared" / "config.js"
CAMELOT_JS_PATH = EXTENSION_DIR / "shared" / "camelot.js"
PLATFORM_LINKS_JS_PATH = EXTENSION_DIR / "shared" / "platform_links.js"
MATCH_CLIENT_JS_PATH = EXTENSION_DIR / "shared" / "match_client.js"
VU_METER_JS_PATH = EXTENSION_DIR / "shared" / "vu_meter.js"
FONTS_DIR = EXTENSION_DIR / "fonts"
BACKGROUND_JS_PATH = EXTENSION_DIR / "background.js"
POPUP_HTML_PATH = EXTENSION_DIR / "popup.html"
POPUP_CSS_PATH = EXTENSION_DIR / "popup.css"
POPUP_JS_PATH = EXTENSION_DIR / "popup.js"
OFFSCREEN_HTML_PATH = EXTENSION_DIR / "offscreen.html"
OFFSCREEN_JS_PATH = EXTENSION_DIR / "offscreen.js"
AUDIO_GRAPH_JS_PATH = EXTENSION_DIR / "offscreen" / "audio_graph.js"
PCM_WORKLET_JS_PATH = EXTENSION_DIR / "offscreen" / "pcm_worklet.js"
PCM_BUFFER_JS_PATH = EXTENSION_DIR / "offscreen" / "pcm_buffer.js"
DISPATCHER_JS_PATH = EXTENSION_DIR / "offscreen" / "analysis_dispatcher.js"
TRACK_RECOGNIZER_JS_PATH = EXTENSION_DIR / "offscreen" / "track_recognizer.js"


class _PopupHtmlInspector(HTMLParser):
    """HTML parser that collects script tags, asset references, and event handlers."""

    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[dict[str, str | None]] = []
        self.asset_refs: list[str] = []
        self.inline_event_handlers: list[tuple[str, str]] = []
        self._in_script = False
        self._current_script_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        for attr_name, _ in attrs:
            if attr_name.lower().startswith("on"):
                self.inline_event_handlers.append((tag, attr_name))

        if tag == "script":
            self._in_script = True
            self._current_script_chunks = []
            self.scripts.append(
                {
                    "type": attr_map.get("type"),
                    "src": attr_map.get("src"),
                    "inline_body": "",
                }
            )
            if attr_map.get("src"):
                self.asset_refs.append(attr_map["src"])
        elif tag == "link" and attr_map.get("href"):
            self.asset_refs.append(attr_map["href"])

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._current_script_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_script:
            self.scripts[-1]["inline_body"] = "".join(self._current_script_chunks).strip()
            self._in_script = False
            self._current_script_chunks = []


def _resolve_extension_asset(rel_path: str) -> Path:
    candidate = (EXTENSION_DIR / rel_path).resolve()
    candidate.relative_to(EXTENSION_DIR.resolve())
    return candidate


def _extract_js_const(source: str, name: str) -> str:
    match = re.search(rf'export\s+const\s+{re.escape(name)}\s*=\s*"([^"]+)"', source)
    if match:
        return match.group(1)
    template_match = re.search(
        rf"export\s+const\s+{re.escape(name)}\s*=\s*`([^`]+)`", source
    )
    assert template_match is not None, f"Could not find string constant '{name}' in config.js"
    return template_match.group(1)


def _assert_html_csp_and_single_module_script(
    html_path: Path, expected_script_src: str
) -> None:
    html_text = html_path.read_text(encoding="utf-8")
    inspector = _PopupHtmlInspector()
    inspector.feed(html_text)

    assert not inspector.inline_event_handlers, (
        f"Inline event handlers in {html_path.name} violate MV3 CSP: "
        f"{inspector.inline_event_handlers}"
    )
    assert len(inspector.scripts) == 1
    script = inspector.scripts[0]
    assert script["type"] == "module"
    assert script["src"] == expected_script_src
    assert script["inline_body"] == ""

    for asset_ref in inspector.asset_refs:
        assert not asset_ref.startswith(("http://", "https://", "//")), (
            f"External asset URL forbidden by MV3 CSP: {asset_ref}"
        )
        assert _resolve_extension_asset(asset_ref).is_file(), f"Missing asset: {asset_ref}"


def test_manifest_v3_structure_and_minimal_permissions() -> None:
    """Verify Manifest V3 fields and minimal least-privilege permissions."""
    assert MANIFEST_PATH.is_file(), "extension/manifest.json must exist."
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    assert manifest["manifest_version"] == 3
    assert manifest["name"] == "Chromaflow"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    if "version_name" in manifest:
        assert re.fullmatch(
            r"\d+\.\d+\.\d+(?:-(?:rc|beta|alpha)\.\d+)?",
            manifest["version_name"],
        )
        assert manifest["version_name"].startswith(manifest["version"])

    assert set(manifest["permissions"]) == {"tabCapture", "offscreen", "storage", "activeTab"}
    assert "tabs" not in manifest["permissions"]
    assert manifest["host_permissions"] == ["http://localhost:8000/*"]

    assert manifest["background"] == {
        "service_worker": "background.js",
        "type": "module",
    }
    assert manifest["action"]["default_popup"] == "popup.html"


def test_manifest_referenced_files_and_png_icons_valid() -> None:
    """Verify every file referenced by manifest.json exists and icons are valid PNGs."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    text_targets = [
        manifest["background"]["service_worker"],
        manifest["action"]["default_popup"],
    ]
    for rel_path in text_targets:
        resolved = _resolve_extension_asset(rel_path)
        assert resolved.is_file(), f"Referenced extension file missing: {rel_path}"

    icon_groups = [
        manifest.get("icons", {}),
        manifest.get("action", {}).get("default_icon", {}),
    ]
    assert all(group for group in icon_groups), "Both icons and action.default_icon must be defined."

    for group in icon_groups:
        assert set(group.keys()) == {"16", "48", "128"}
        for size_str, rel_path in group.items():
            expected_size = int(size_str)
            icon_path = _resolve_extension_asset(rel_path)
            assert icon_path.is_file(), f"Icon file missing: {rel_path}"
            raw = icon_path.read_bytes()
            assert raw.startswith(b"\x89PNG\r\n\x1a\n"), f"{rel_path} is not a valid PNG."
            chunk_len, chunk_type, width, height = struct.unpack(">I4sII", raw[8:24])
            assert chunk_type == b"IHDR" and chunk_len == 13
            assert (width, height) == (expected_size, expected_size), (
                f"{rel_path} dimensions {width}x{height} != {expected_size}x{expected_size}"
            )


def test_popup_html_csp_and_asset_hygiene() -> None:
    """Verify popup.html avoids inline scripts, inline handlers, and external URLs."""
    _assert_html_csp_and_single_module_script(POPUP_HTML_PATH, "popup.js")


def test_offscreen_html_csp_and_asset_hygiene() -> None:
    """Verify offscreen.html avoids inline scripts, inline handlers, and external URLs."""
    assert OFFSCREEN_HTML_PATH.is_file(), "extension/offscreen.html must exist."
    _assert_html_csp_and_single_module_script(OFFSCREEN_HTML_PATH, "offscreen.js")


def test_extension_js_static_security_and_imports() -> None:
    """Verify extension JS avoids XSS sinks, resolves ES imports, and uses MV3 onMessage properly."""
    js_files = sorted(EXTENSION_DIR.rglob("*.js"))
    assert len(js_files) >= 10

    forbidden_patterns = (
        r"\.innerHTML\b",
        r"\.outerHTML\b",
        r"\.insertAdjacentHTML\b",
        r"\bdocument\.write\s*\(",
        r"\beval\s*\(",
        r"\bnew\s+Function\b",
    )
    import_re = re.compile(r'import\s+(?:[\s\S]*?\s+from\s+)?["\'](\.[^"\']+)["\']')

    for js_path in js_files:
        src = js_path.read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            assert not re.search(pattern, src), (
                f"Forbidden security pattern {pattern!r} found in {js_path.name}"
            )

        for rel_import in import_re.findall(src):
            target = (js_path.parent / rel_import).resolve()
            target.relative_to(EXTENSION_DIR.resolve())
            assert target.is_file(), (
                f"Broken relative ES import '{rel_import}' in {js_path.relative_to(REPO_ROOT)}"
            )

    for listener_path in (BACKGROUND_JS_PATH, OFFSCREEN_JS_PATH):
        src = listener_path.read_text(encoding="utf-8")
        assert "sender.id !== chrome.runtime.id" in src
        assert not re.search(
            r"chrome\.runtime\.onMessage\.addListener\(\s*async\b", src
        ), f"onMessage listener must not be async in Manifest V3 ({listener_path.name})."
        assert "return true;" in src

    offscreen_src = OFFSCREEN_JS_PATH.read_text(encoding="utf-8")
    assert "MSG_TARGETS.OFFSCREEN" in offscreen_src


def test_offscreen_capture_and_passthrough_contracts() -> None:
    """Verify MV3 offscreen capture, Web Audio passthrough, and cleanup contracts."""
    bg_src = BACKGROUND_JS_PATH.read_text(encoding="utf-8")
    assert "chrome.offscreen.createDocument" in bg_src
    assert "chrome.offscreen.closeDocument" in bg_src
    assert "chrome.runtime.getContexts" in bg_src
    assert "USER_MEDIA" in bg_src
    assert "chrome.tabs.onRemoved" in bg_src

    offscreen_src = OFFSCREEN_JS_PATH.read_text(encoding="utf-8")
    assert "navigator.mediaDevices.getUserMedia" in offscreen_src
    assert "chromeMediaSource" in offscreen_src
    assert '"tab"' in offscreen_src
    assert "chromeMediaSourceId" in offscreen_src
    assert "video: false" in offscreen_src

    graph_src = AUDIO_GRAPH_JS_PATH.read_text(encoding="utf-8")
    assert "new AudioContext" in graph_src
    assert "createMediaStreamSource" in graph_src
    assert "audioContext.destination" in graph_src
    assert "audioContext.close" in graph_src

    popup_src = POPUP_JS_PATH.read_text(encoding="utf-8")
    assert "chrome.tabCapture.getMediaStreamId" in popup_src

    for src in (popup_src, bg_src, offscreen_src):
        assert not re.search(
            r"chrome\.storage\.local\.set\([\s\S]{0,200}\bstreamId\b", src
        ), "Short-lived tabCapture streamId must never be persisted in chrome.storage.local."


def test_backend_health_contract_matches_extension_config() -> None:
    """Verify FastAPI GET /health matches extension config constants and CORS rules."""
    config_src = CONFIG_JS_PATH.read_text(encoding="utf-8")
    base_url = _extract_js_const(config_src, "BACKEND_BASE_URL")
    raw_endpoint = _extract_js_const(config_src, "HEALTH_ENDPOINT")
    expected_service = _extract_js_const(config_src, "EXPECTED_SERVICE_NAME")

    resolved_endpoint = raw_endpoint.replace("${BACKEND_BASE_URL}", base_url)
    assert resolved_endpoint == "http://localhost:8000/health"
    health_path = resolved_endpoint.removeprefix(base_url)

    client = TestClient(app)
    ext_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    response = client.get(health_path, headers={"Origin": ext_origin})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == ext_origin
    assert response.headers.get("access-control-allow-credentials") is None
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("cache-control") == "no-store"
    assert response.json() == {
        "status": "ok",
        "service": expected_service,
    }


def test_sampling_buffer_and_dispatcher_security_contracts() -> None:
    """Verify AudioWorklet PCM tap, randomUUID session handling, and error guards."""
    for path in (PCM_WORKLET_JS_PATH, PCM_BUFFER_JS_PATH, DISPATCHER_JS_PATH):
        assert path.is_file(), f"Missing extension audio module: {path.name}"

    graph_src = AUDIO_GRAPH_JS_PATH.read_text(encoding="utf-8")
    assert "AudioWorkletNode" in graph_src
    assert "audioWorklet.addModule" in graph_src
    assert "createScriptProcessor" not in graph_src

    worklet_src = PCM_WORKLET_JS_PATH.read_text(encoding="utf-8")
    assert "registerProcessor" in worklet_src
    assert "AudioWorkletProcessor" in worklet_src

    dispatcher_src = DISPATCHER_JS_PATH.read_text(encoding="utf-8")
    assert "crypto.randomUUID" in dispatcher_src
    assert "AbortController" in dispatcher_src
    for status_code in ("400", "403", "413", "503"):
        assert status_code in dispatcher_src, (
            f"Dispatcher must explicitly handle HTTP {status_code}."
        )

    for js_path in sorted(EXTENSION_DIR.rglob("*.js")):
        src = js_path.read_text(encoding="utf-8")
        assert not re.search(
            r"chrome\.storage\.local\.set\([\s\S]{0,250}\bsessionId\b", src
        ), f"sessionId must stay ephemeral in memory and not be persisted ({js_path.name})."


def test_backend_analyze_and_session_contracts_match_extension_config() -> None:
    """Verify FastAPI /api/analyze and /api/sessions/{id} match extension config and CORS rules."""
    config_src = CONFIG_JS_PATH.read_text(encoding="utf-8")
    base_url = _extract_js_const(config_src, "BACKEND_BASE_URL")
    analyze_endpoint = _extract_js_const(config_src, "ANALYZE_ENDPOINT").replace(
        "${BACKEND_BASE_URL}", base_url
    )
    sessions_endpoint = _extract_js_const(config_src, "SESSIONS_ENDPOINT").replace(
        "${BACKEND_BASE_URL}", base_url
    )

    assert analyze_endpoint == "http://localhost:8000/api/analyze"
    assert sessions_endpoint == "http://localhost:8000/api/sessions"

    analyze_path = analyze_endpoint.removeprefix(base_url)
    sessions_path = sessions_endpoint.removeprefix(base_url)

    client = TestClient(app)
    ext_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    session_id = "123e4567-e89b-42d3-a456-426614174000"

    preflight = client.options(
        analyze_path,
        headers={
            "Origin": ext_origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == ext_origin
    assert "POST" in (preflight.headers.get("access-control-allow-methods") or "")
    assert "DELETE" in (preflight.headers.get("access-control-allow-methods") or "")

    chord = generate_chord([220.0, 261.63, 329.63], duration_sec=1.0, sample_rate=22050)
    wav_bytes = to_wav_bytes(chord, sample_rate=22050, num_channels=1)

    analyze_resp = client.post(
        analyze_path,
        params={"session_id": session_id, "reset": "true"},
        content=wav_bytes,
        headers={"Origin": ext_origin, "Content-Type": "audio/wav"},
    )
    assert analyze_resp.status_code == 200
    assert analyze_resp.headers.get("access-control-allow-origin") == ext_origin
    assert analyze_resp.headers.get("x-content-type-options") == "nosniff"
    assert analyze_resp.headers.get("cache-control") == "no-store"

    body = analyze_resp.json()
    assert body["status"] == "buffering"
    assert body["key"] == "A Minor"
    assert body["sample_rate"] == 22050
    assert body["session_id"] == session_id

    del_resp = client.delete(
        f"{sessions_path}/{session_id}",
        headers={"Origin": ext_origin},
    )
    assert del_resp.status_code == 200
    assert del_resp.json() == {"status": "cleared", "session_id": session_id}

    del_again = client.delete(
        f"{sessions_path}/{session_id}",
        headers={"Origin": ext_origin},
    )
    assert del_again.status_code == 404


def test_popup_css_local_fonts_and_styleguide_contracts() -> None:
    """Verify popup.css bundles local OFL WOFF2 fonts, zero external URLs, and styleguide invariants."""
    assert (FONTS_DIR / "OFL.txt").is_file(), "Missing OFL font license notice in extension/fonts/OFL.txt."

    css_src = POPUP_CSS_PATH.read_text(encoding="utf-8")
    assert not re.search(r"(?:https?:)?//", css_src), (
        "External URLs are forbidden in extension/popup.css under MV3 CSP."
    )

    font_urls = re.findall(r'url\(["\']?([^)"\']+)["\']?\)', css_src)
    assert len(font_urls) >= 2, "Expected local @font-face WOFF2 references in popup.css."
    for rel_url in font_urls:
        font_path = _resolve_extension_asset(rel_url)
        font_path.relative_to(FONTS_DIR.resolve())
        assert font_path.is_file(), f"Missing bundled font asset: {rel_url}"
        raw = font_path.read_bytes()
        assert raw.startswith(b"wOF2") and len(raw) > 1000, (
            f"Font file {rel_url} is not a valid WOFF2 binary."
        )

    for token in (
        "--bg-canvas",
        "--neon-cyan",
        "--neon-magenta",
        "--cyber-yellow",
        "--beat-duration",
        "tabular-nums",
        "prefers-reduced-motion",
    ):
        assert token in css_src, f"Expected styleguide/a11y token {token!r} in popup.css."


def test_camelot_vu_meter_and_port_security_contracts() -> None:
    """Verify Camelot/VU pure modules, runtime.onConnect sender guard, and disconnect safety."""
    for path in (CAMELOT_JS_PATH, VU_METER_JS_PATH):
        assert path.is_file(), f"Missing extension shared module: {path.name}"

    offscreen_src = OFFSCREEN_JS_PATH.read_text(encoding="utf-8")
    assert "chrome.runtime.onConnect.addListener" in offscreen_src
    assert "port.sender?.id !== chrome.runtime.id" in offscreen_src
    assert "PORT_NAMES.VU_METER" in offscreen_src

    popup_src = POPUP_JS_PATH.read_text(encoding="utf-8")
    assert "chrome.runtime.connect" in popup_src
    assert "chrome.runtime.lastError" in popup_src
    assert "document.createElement" in popup_src


def test_track_recognition_and_cover_proxy_contracts() -> None:
    """Verify track_recognizer.js, identify/cover config constants, and /api/identify contract."""
    assert TRACK_RECOGNIZER_JS_PATH.is_file(), "Missing extension/offscreen/track_recognizer.js."

    config_src = CONFIG_JS_PATH.read_text(encoding="utf-8")
    base_url = _extract_js_const(config_src, "BACKEND_BASE_URL")
    identify_ep = _extract_js_const(config_src, "IDENTIFY_ENDPOINT").replace(
        "${BACKEND_BASE_URL}", base_url
    )
    cover_ep = _extract_js_const(config_src, "COVER_ENDPOINT").replace(
        "${BACKEND_BASE_URL}", base_url
    )
    assert identify_ep == "http://localhost:8000/api/identify"
    assert cover_ep == "http://localhost:8000/api/cover"

    recognizer_src = TRACK_RECOGNIZER_JS_PATH.read_text(encoding="utf-8")
    assert "validateCoverProxyUrl" in recognizer_src
    assert "AbortController" in recognizer_src

    client = TestClient(app)
    ext_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    resp = client.post(
        "/api/identify",
        json={"session_id": "manifest-check-session", "tab_title": "Test"},
        headers={"Origin": ext_origin},
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == ext_origin
    assert resp.json()["status"] == "buffering"


def test_matching_engine_platform_links_and_endpoint_contracts() -> None:
    """Verify Etappe 4.2 platform link allowlist, local SVGs, match client, and /api/matches."""
    for path in (PLATFORM_LINKS_JS_PATH, MATCH_CLIENT_JS_PATH):
        assert path.is_file(), f"Missing extension matching module: {path.name}"

    config_src = CONFIG_JS_PATH.read_text(encoding="utf-8")
    base_url = _extract_js_const(config_src, "BACKEND_BASE_URL")
    matches_ep = _extract_js_const(config_src, "MATCHES_ENDPOINT").replace(
        "${BACKEND_BASE_URL}", base_url
    )
    assert matches_ep == "http://localhost:8000/api/matches"

    links_src = PLATFORM_LINKS_JS_PATH.read_text(encoding="utf-8")
    for required_host in ("open.spotify.com", "www.youtube.com", "soundcloud.com"):
        assert required_host in links_src
    assert 'parsed.protocol !== "https:"' in links_src
    assert "createElementNS" in links_src

    client_src = MATCH_CLIENT_JS_PATH.read_text(encoding="utf-8")
    assert "AbortController" in client_src
    assert "validatePlatformUrl" in client_src

    popup_html = POPUP_HTML_PATH.read_text(encoding="utf-8")
    assert 'id="matching-list"' in popup_html
    assert 'id="matching-shuffle-btn"' in popup_html
    assert 'id="diag-catalog-value"' in popup_html

    popup_js = POPUP_JS_PATH.read_text(encoding="utf-8")
    assert 'rel", "noopener noreferrer"' in popup_js
    assert "createPlatformIconSvg" in popup_js

    client = TestClient(app)
    ext_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    resp = client.post(
        "/api/matches",
        json={"bpm": 128.0, "key": "A Minor", "genre": "House", "limit": 5},
        headers={"Origin": ext_origin},
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == ext_origin
    payload = resp.json()
    assert payload["status"] == "ok"
    assert len(payload["matches"]) >= 1
    assert set(payload["matches"][0]["links"].keys()) == {
        "spotify",
        "youtube",
        "soundcloud",
    }


def test_brand_logo_svg_and_readme_branding_hygiene() -> None:
    """Verify master logo.svg MV3-CSP hygiene, unique popup SVG gradients, and README logo."""
    logo_svg_path = EXTENSION_DIR / "icons" / "logo.svg"
    render_script_path = REPO_ROOT / "scripts" / "render_icons.py"
    readme_path = REPO_ROOT / "README.md"

    assert logo_svg_path.is_file(), "Missing extension/icons/logo.svg."
    assert render_script_path.is_file(), "Missing scripts/render_icons.py."

    svg_text = logo_svg_path.read_text(encoding="utf-8")
    root = ET.fromstring(svg_text)
    assert root.tag.endswith("svg")
    assert root.attrib.get("viewBox") == "0 0 128 128"

    lower_svg = svg_text.lower()
    assert "<script" not in lower_svg
    assert "foreignobject" not in lower_svg
    assert "javascript:" not in lower_svg
    assert not re.search(r"\bon[a-z]+\s*=", lower_svg)
    assert not re.search(
        r"""(?:href|xlink:href)\s*=\s*["']https?://|url\(\s*["']?https?://""",
        lower_svg,
    )

    for required_color in ("#090b10", "#00f0ff", "#d946ef", "#facc15"):
        assert required_color in lower_svg, (
            f"Expected styleguide color {required_color} in extension/icons/logo.svg."
        )

    popup_html = POPUP_HTML_PATH.read_text(encoding="utf-8")
    gradient_ids = re.findall(r'<linearGradient\b[^>]*\bid=["\']([^"\']+)["\']', popup_html)
    assert len(gradient_ids) >= 2, "Expected header and cover-fallback SVG gradients in popup.html."
    assert len(gradient_ids) == len(set(gradient_ids)), (
        f"Duplicate SVG linearGradient IDs in popup.html: {gradient_ids}"
    )

    readme_text = readme_path.read_text(encoding="utf-8")
    assert "extension/icons/logo.svg" in readme_text

    popup_js = POPUP_JS_PATH.read_text(encoding="utf-8")
    assert "manifest.version_name || manifest.version" in popup_js
    assert "chrome.storage.local.get" in popup_js
