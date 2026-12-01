#!/usr/bin/env python3
"""Render Chromaflow extension PNG icons (16/48/128) from extension/icons/logo.svg."""

from pathlib import Path
import struct
import sys

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = REPO_ROOT / "extension" / "icons"
MASTER_SVG_PATH = ICONS_DIR / "logo.svg"
ICON_SIZES = (16, 48, 128)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _validate_png(path: Path, expected_size: int) -> None:
    """Verify the rendered file is a valid PNG with exact expected dimensions."""
    raw = path.read_bytes()
    if not raw.startswith(PNG_MAGIC) or len(raw) < 24:
        raise RuntimeError(f"Generated file is not a valid PNG: {path}")
    chunk_len, chunk_type, width, height = struct.unpack(">I4sII", raw[8:24])
    if chunk_type != b"IHDR" or chunk_len != 13:
        raise RuntimeError(f"Invalid PNG IHDR chunk in {path}")
    if (width, height) != (expected_size, expected_size):
        raise RuntimeError(
            f"Icon {path.name} has dimensions {width}x{height}, expected {expected_size}x{expected_size}"
        )


def render_icons(svg_path: Path = MASTER_SVG_PATH, out_dir: Path = ICONS_DIR) -> list[Path]:
    """Render master SVG to 16x16, 48x48, and 128x128 transparent-corner PNGs."""
    if not svg_path.is_file():
        raise FileNotFoundError(f"Master SVG not found: {svg_path}")

    svg_markup = svg_path.read_text(encoding="utf-8")
    html_doc = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><style>"
        "html, body { margin: 0; padding: 0; width: 100%; height: 100%; "
        "background: transparent; overflow: hidden; }"
        "svg { display: block; width: 100%; height: 100%; }"
        f"</style></head><body>{svg_markup}</body></html>"
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(
                viewport={"width": 128, "height": 128},
                device_scale_factor=1,
            )
            page = context.new_page()
            page.set_content(html_doc, wait_until="load")

            for size in ICON_SIZES:
                page.set_viewport_size({"width": size, "height": size})
                out_path = out_dir / f"icon{size}.png"
                page.screenshot(path=str(out_path), type="png", omit_background=True)
                _validate_png(out_path, size)
                generated.append(out_path)
                print(f"Rendered {out_path.name} ({size}x{size})")
        finally:
            browser.close()

    return generated


def main() -> int:
    render_icons()
    return 0


if __name__ == "__main__":
    sys.exit(main())
