#!/usr/bin/env python3
"""Verify SemVer version synchronization across backend, extension, CHANGELOG, and optional git tag."""

import argparse
import ast
import json
from pathlib import Path
import re
import sys
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^(\d+\.\d+\.\d+)(?:-(?:rc|beta|alpha)\.\d+)?$")
CHANGELOG_HEADING_RE = re.compile(r"^##\s+\[([^\]]+)\]")


def extract_backend_version(backend_main_path: Path) -> str:
    """Reads APP_VERSION from backend/main.py via AST without importing runtime dependencies."""
    source = backend_main_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(backend_main_path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "APP_VERSION":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value.strip()
    raise ValueError(f"Could not find string constant APP_VERSION in {backend_main_path}")


def extract_changelog_top_version(changelog_path: Path) -> str:
    """Returns the top released version heading from CHANGELOG.md (skipping [Unreleased])."""
    for raw_line in changelog_path.read_text(encoding="utf-8").splitlines():
        match = CHANGELOG_HEADING_RE.match(raw_line.strip())
        if not match:
            continue
        heading = match.group(1).strip()
        if heading.lower() == "unreleased":
            continue
        return heading
    raise ValueError(f"Could not find a released version heading in {changelog_path}")


def check_version_sync(
    repo_root: Path = REPO_ROOT,
    tag: Optional[str] = None,
) -> tuple[bool, list[str]]:
    """Checks SemVer formatting and exact version parity across all release sources."""
    messages: list[str] = []
    ok = True

    backend_path = repo_root / "backend" / "main.py"
    manifest_path = repo_root / "extension" / "manifest.json"
    changelog_path = repo_root / "CHANGELOG.md"

    backend_version = extract_backend_version(backend_path)
    match = SEMVER_RE.fullmatch(backend_version)
    if not match:
        return False, [f"✖ backend/main.py APP_VERSION {backend_version!r} is not valid SemVer."]
    numeric_base = match.group(1)
    is_prerelease = backend_version != numeric_base
    messages.append(f"✔ backend/main.py APP_VERSION = {backend_version}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_version = str(manifest.get("version", "")).strip()
    manifest_version_name = manifest.get("version_name")

    if manifest_version != numeric_base:
        ok = False
        messages.append(
            f"✖ extension/manifest.json version {manifest_version!r} != expected numeric base {numeric_base!r}."
        )
    else:
        messages.append(f"✔ extension/manifest.json version = {manifest_version}")

    if is_prerelease:
        if manifest_version_name != backend_version:
            ok = False
            messages.append(
                f"✖ extension/manifest.json version_name {manifest_version_name!r} != pre-release {backend_version!r}."
            )
        else:
            messages.append(f"✔ extension/manifest.json version_name = {manifest_version_name}")
    elif manifest_version_name is not None and str(manifest_version_name).strip() != backend_version:
        ok = False
        messages.append(
            f"✖ extension/manifest.json version_name {manifest_version_name!r} != {backend_version!r}."
        )

    changelog_version = extract_changelog_top_version(changelog_path)
    if changelog_version != backend_version:
        ok = False
        messages.append(
            f"✖ CHANGELOG.md top release [{changelog_version}] != {backend_version!r}."
        )
    else:
        messages.append(f"✔ CHANGELOG.md top release = [{changelog_version}]")

    if tag is not None:
        normalized_tag = tag.strip()
        if not normalized_tag.startswith("v"):
            ok = False
            messages.append(f"✖ Git tag {normalized_tag!r} must start with 'v'.")
        else:
            tag_version = normalized_tag[1:]
            if tag_version != backend_version:
                ok = False
                messages.append(
                    f"✖ Git tag {normalized_tag!r} ({tag_version}) != APP_VERSION {backend_version!r}."
                )
            else:
                messages.append(f"✔ Git tag {normalized_tag} matches {backend_version}")

    return ok, messages


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Chromaflow SemVer synchronization.")
    parser.add_argument(
        "--tag",
        default=None,
        help="Optional git tag (e.g. v1.0.0-rc.1) to validate against repo versions.",
    )
    args = parser.parse_args(argv)

    try:
        ok, messages = check_version_sync(REPO_ROOT, tag=args.tag)
    except Exception as exc:
        print(f"✖ Version sync check error: {exc}", file=sys.stderr)
        return 1

    for line in messages:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
