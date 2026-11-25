"""Hybrid track recognition, title parsing, and SSRF-safe cover proxy package."""

from backend.metadata.cover_proxy import (
    CoverProxyCache,
    CoverProxyError,
    detect_image_mime,
    validate_cover_url,
)
from backend.metadata.providers import (
    ItunesCatalogProvider,
    ShazamProvider,
    TrackMatch,
)
from backend.metadata.service import TrackRecognitionService
from backend.metadata.title_parser import ParsedTabTitle, parse_tab_title

__all__ = [
    "CoverProxyCache",
    "CoverProxyError",
    "ItunesCatalogProvider",
    "ParsedTabTitle",
    "ShazamProvider",
    "TrackMatch",
    "TrackRecognitionService",
    "detect_image_mime",
    "parse_tab_title",
    "validate_cover_url",
]
