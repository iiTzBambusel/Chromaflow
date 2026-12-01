"""Tests for SemVer version synchronization across backend, extension, CHANGELOG, and git tags."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

from scripts.check_version_sync import check_version_sync

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_version_sync.py"


def _copy_version_files(target_root: Path) -> None:
    (target_root / "backend").mkdir(parents=True, exist_ok=True)
    (target_root / "extension").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "backend" / "main.py", target_root / "backend" / "main.py")
    shutil.copy2(
        REPO_ROOT / "extension" / "manifest.json",
        target_root / "extension" / "manifest.json",
    )
    shutil.copy2(REPO_ROOT / "CHANGELOG.md", target_root / "CHANGELOG.md")


def test_repo_versions_are_synchronized_for_rc_tag() -> None:
    """Verify real repository files and v1.0.0-rc.1 tag are synchronized."""
    ok, messages = check_version_sync(REPO_ROOT, tag="v1.0.0-rc.1")
    assert ok, "\n".join(messages)


def test_check_version_sync_runs_cleanly_from_tmp_without_pythonpath() -> None:
    """Verify scripts/check_version_sync.py resolves paths when invoked from /tmp."""
    res = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), "--tag", "v1.0.0-rc.1"],
        cwd="/tmp",
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"stdout={res.stdout}\nstderr={res.stderr}"


def test_check_version_sync_detects_mismatches(tmp_path: Path) -> None:
    """Verify version sync script flags mismatches in manifest, changelog, or tag."""
    _copy_version_files(tmp_path)

    ok_tag_mismatch, msgs_tag = check_version_sync(tmp_path, tag="v9.9.9")
    assert not ok_tag_mismatch
    assert any("Git tag" in m for m in msgs_tag)

    manifest_path = tmp_path / "extension" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("version_name", None)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    ok_missing_name, msgs_name = check_version_sync(tmp_path)
    assert not ok_missing_name
    assert any("version_name" in m for m in msgs_name)

    _copy_version_files(tmp_path)
    changelog_path = tmp_path / "CHANGELOG.md"
    changelog_path.write_text("# Changelog\n\n## [Unreleased]\n\n## [0.0.1]\n", encoding="utf-8")
    ok_changelog, msgs_cl = check_version_sync(tmp_path)
    assert not ok_changelog
    assert any("CHANGELOG.md" in m for m in msgs_cl)
