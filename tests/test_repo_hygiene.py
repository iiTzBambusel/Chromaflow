"""Repository hygiene tests ensuring portable links and zero personal path leaks."""

from pathlib import Path
import re
import subprocess

REPO_ROOT = Path(__file__).resolve().parents[1]

BINARY_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".wav",
        ".mp3",
        ".pdf",
        ".pyc",
    }
)

FILE_URI_RE = re.compile(r"file" r":///", re.IGNORECASE)
LINUX_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])/" r"home/(?!<)[A-Za-z0-9._-]+/")
MAC_USERS_RE = re.compile(r"(?<![A-Za-z0-9_])/" r"Users/(?!<)[A-Za-z0-9._-]+/")
WIN_USERS_RE = re.compile(r"[A-Za-z]:[/\\]" r"Users[/\\](?!<)[A-Za-z0-9._-]+")
WSL_UNC_RE = re.compile(
    r"\\\\wsl(?:\.localhost|\$)\\[^\\\s]+\\home\\(?!<)[A-Za-z0-9._-]+"
)
REPO_CONTAINER_RE = re.compile(r"\bgit" r"Repos\b")

FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _find_personal_path_violations(text: str) -> list[str]:
    """Return matching labels for any non-portable personal path or file URI."""
    checks = (
        ("local-file-uri", FILE_URI_RE),
        ("linux-home-path", LINUX_HOME_RE),
        ("macos-users-path", MAC_USERS_RE),
        ("windows-users-path", WIN_USERS_RE),
        ("wsl-unc-home-path", WSL_UNC_RE),
        ("personal-repo-parent-dir", REPO_CONTAINER_RE),
    )
    findings: list[str] = []
    for label, pattern in checks:
        for match in pattern.finditer(text):
            findings.append(f"{label}: {match.group(0)}")
    return findings


def _iter_repo_text_files() -> list[Path]:
    """Return tracked repository text files (falling back to recursive scan)."""
    res = subprocess.run(
        ["git", "ls-files", "-z"],
        capture_output=True,
        cwd=str(REPO_ROOT),
    )
    if res.returncode == 0 and res.stdout:
        candidates = [
            REPO_ROOT / rel
            for rel in res.stdout.decode("utf-8", errors="replace").split("\0")
            if rel
        ]
    else:
        candidates = [
            p
            for p in REPO_ROOT.rglob("*")
            if p.is_file() and ".git" not in p.parts
        ]

    return sorted(
        p
        for p in candidates
        if p.is_file() and p.suffix.lower() not in BINARY_SUFFIXES
    )


def test_personal_path_detector_flags_leaks_and_allows_placeholders() -> None:
    """Verify hygiene patterns detect synthetic leaks while allowing generic placeholders."""
    synthetic_file_uri = "file" + ":///tmp/example"
    synthetic_linux_home = "/" + "home/" + "alice/project"
    synthetic_wsl_unc = "\\\\wsl.localhost\\Ubuntu\\home\\" + "alice\\Chromaflow"
    synthetic_win_users = "C:\\" + "Users\\alice\\Desktop"

    assert _find_personal_path_violations(synthetic_file_uri)
    assert _find_personal_path_violations(synthetic_linux_home)
    assert _find_personal_path_violations(synthetic_wsl_unc)
    assert _find_personal_path_violations(synthetic_win_users)

    safe_doc = (
        "Load \\\\wsl.localhost\\Ubuntu\\home\\<user>\\<pfad-zu>\\Chromaflow\\extension "
        "or `/<repo-root>/Chromaflow` using [PROJECT_PLAN](docs/PROJECT_PLAN.md)."
    )
    assert _find_personal_path_violations(safe_doc) == []


def test_no_personal_paths_or_file_uris_in_tracked_files() -> None:
    """Verify no tracked source, test, config, or doc file embeds personal local paths."""
    violations: list[str] = []
    for path in _iter_repo_text_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for hit in _find_personal_path_violations(text):
            violations.append(f"{path.relative_to(REPO_ROOT)} -> {hit}")

    assert violations == [], "Personal paths detected in repo:\n" + "\n".join(violations)


def test_markdown_relative_links_resolve_to_existing_files() -> None:
    """Verify all relative links in README.md and docs/ point to existing repository files."""
    md_files = [REPO_ROOT / "README.md", *sorted((REPO_ROOT / "docs").rglob("*.md"))]
    broken: list[str] = []

    for md_path in md_files:
        raw_text = md_path.read_text(encoding="utf-8")
        cleaned = FENCED_CODE_RE.sub("", raw_text)

        for match in MARKDOWN_LINK_RE.finditer(cleaned):
            raw_target = match.group(1).strip()
            if not raw_target or raw_target.startswith(
                ("http://", "https://", "mailto:", "#", "data:")
            ):
                continue
            if "<" in raw_target or ">" in raw_target:
                continue

            file_part = raw_target.split("#", 1)[0].strip()
            if not file_part:
                continue

            resolved = (md_path.parent / file_part).resolve()
            try:
                resolved.relative_to(REPO_ROOT.resolve())
            except ValueError:
                broken.append(
                    f"{md_path.relative_to(REPO_ROOT)} -> {raw_target} (escapes repo root)"
                )
                continue

            if not resolved.exists():
                broken.append(f"{md_path.relative_to(REPO_ROOT)} -> {raw_target}")

    assert broken == [], "Broken relative Markdown links:\n" + "\n".join(broken)


def _normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _parse_requirements_packages(req_path: Path) -> set[str]:
    packages: set[str] = set()
    for raw_line in req_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith(("-r ", "--requirement ")):
            nested_rel = line.split(maxsplit=1)[1].strip()
            packages.update(_parse_requirements_packages((req_path.parent / nested_rel).resolve()))
            continue
        pkg_match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        assert pkg_match is not None, f"Unparseable requirement line in {req_path.name}: {raw_line!r}"
        packages.add(_normalize_pkg_name(pkg_match.group(1)))
    return packages


def test_requirements_files_sync_with_doctor_required_packages() -> None:
    """Verify requirements.txt and requirements-dev.txt stay in sync with doctor.py."""
    from scripts.doctor import REQUIRED_PACKAGES

    runtime_req = REPO_ROOT / "requirements.txt"
    dev_req = REPO_ROOT / "requirements-dev.txt"
    assert runtime_req.is_file(), "requirements.txt must exist."
    assert dev_req.is_file(), "requirements-dev.txt must exist."
    assert "-r requirements.txt" in dev_req.read_text(encoding="utf-8")

    runtime_pkgs = _parse_requirements_packages(runtime_req)
    dev_pkgs = _parse_requirements_packages(dev_req)
    doctor_pkgs = {_normalize_pkg_name(pkg) for pkg in REQUIRED_PACKAGES}

    assert dev_pkgs == doctor_pkgs, (
        f"requirements-dev.txt {sorted(dev_pkgs)} != doctor.py REQUIRED_PACKAGES {sorted(doctor_pkgs)}"
    )
    assert "pytest" not in runtime_pkgs and "playwright" not in runtime_pkgs
    assert {"pytest", "playwright"}.issubset(dev_pkgs - runtime_pkgs)
