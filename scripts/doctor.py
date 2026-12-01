#!/usr/bin/env python3
"""Chromaflow Environment & Readiness Doctor.

Runs diagnostics to verify if the development environment (WSL2, Python,
dependencies, ports, git sync, and automated tests) is ready for work.
"""

import argparse
import importlib.metadata
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent

# ANSI Colors
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
BLUE = "\033[94m"
RESET = "\033[0m"
BOLD = "\033[1m"

REQUIRED_PACKAGES = [
    "fastapi",
    "pydantic",
    "uvicorn",
    "httpx",
    "pytest",
    "numpy",
    "python_multipart",
    "librosa",
    "scipy",
    "playwright",
    "shazamio",
    "pip-audit",
]
OPTIONAL_FUTURE_PACKAGES: list[str] = []


def log_pass(msg: str) -> None:
    print(f"  {GREEN}✔{RESET} {msg}")


def log_warn(msg: str) -> None:
    print(f"  {YELLOW}▲{RESET} {YELLOW}{msg}{RESET}")


def log_fail(msg: str) -> None:
    print(f"  {RED}✖{RESET} {RED}{msg}{RESET}")


def check_os() -> bool:
    print(f"\n{BOLD}[1/6] Operating System & WSL2 Check{RESET}")
    sys_name = platform.system()
    if sys_name != "Linux":
        log_fail(f"Non-Linux OS detected ({sys_name}). Chromaflow backend must run in WSL2 (Ubuntu).")
        return False

    is_wsl = False
    try:
        with open("/proc/version", "r", encoding="utf-8") as f:
            proc_ver = f.read().lower()
            if "microsoft" in proc_ver or "wsl" in proc_ver:
                is_wsl = True
    except Exception:
        pass

    if is_wsl:
        log_pass("Running natively inside WSL2 (Ubuntu).")
    else:
        log_warn("Running on Linux, but WSL2 signature not confirmed.")
    return True


def check_python_version() -> bool:
    print(f"\n{BOLD}[2/6] Python Version Check{RESET}")
    major, minor = sys.version_info.major, sys.version_info.minor
    if (major, minor) < (3, 10):
        log_fail(f"Python {major}.{minor} is too old. Required: >= 3.10.")
        return False
    log_pass(f"Python version {major}.{minor}.{sys.version_info.micro} (>= 3.10) verified.")
    return True


def check_dependencies() -> bool:
    print(f"\n{BOLD}[3/6] Python Dependencies Check{RESET}")
    all_ok = True
    missing_required = []

    for pkg in REQUIRED_PACKAGES:
        try:
            ver = importlib.metadata.version(pkg)
            log_pass(f"Required package '{pkg}' is installed (v{ver}).")
        except importlib.metadata.PackageNotFoundError:
            log_fail(f"Missing required package: '{pkg}'")
            missing_required.append(pkg)
            all_ok = False

    if missing_required:
        fix_cmd = "pip install -r requirements-dev.txt --break-system-packages"
        print(f"    {YELLOW}Fix with:{RESET} {BOLD}{fix_cmd}{RESET}")

    for pkg in OPTIONAL_FUTURE_PACKAGES:
        try:
            ver = importlib.metadata.version(pkg)
            log_pass(f"Future DSP package '{pkg}' is already installed (v{ver}).")
        except importlib.metadata.PackageNotFoundError:
            log_warn(f"Future package '{pkg}' not yet installed (required in Phase 1.2+).")

    return all_ok


def check_port_8000() -> bool:
    print(f"\n{BOLD}[4/6] Port 8000 Availability{RESET}")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", 8000))
        sock.close()
        log_pass("Port 8000 is free and can bind to 0.0.0.0.")
        return True
    except OSError:
        log_warn("Port 8000 is currently occupied (a FastAPI/Uvicorn server might already be running).")
        return True


def _is_git_ancestor(ancestor_sha: str, descendant_sha: str) -> bool:
    """Returns True if ancestor_sha is reachable from descendant_sha locally."""
    obj_check = subprocess.run(
        ["git", "cat-file", "-e", f"{ancestor_sha}^{{commit}}"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    if obj_check.returncode != 0:
        return False

    res = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor_sha, descendant_sha],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    return res.returncode == 0


def check_git_status() -> bool:
    print(f"\n{BOLD}[5/6] Git Repository & Remote Sync{RESET}")
    try:
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            text=True,
            cwd=str(REPO_ROOT),
        ).strip()
        local_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            text=True,
            cwd=str(REPO_ROOT),
        ).strip()
        log_pass(f"On git branch '{branch}' at {local_sha[:7]}.")

        porcelain = subprocess.check_output(
            ["git", "status", "--porcelain"],
            text=True,
            cwd=str(REPO_ROOT),
        )
        changed_lines = [line for line in porcelain.splitlines() if line.strip()]
        if not changed_lines:
            log_pass("Working tree is clean (no uncommitted changes).")
        else:
            log_warn(
                f"Working tree has {len(changed_lines)} uncommitted change(s). Run: git status -sb"
            )

        remote_ref = "HEAD" if branch == "HEAD" else f"refs/heads/{branch}"
        remote_label = "origin/HEAD" if branch == "HEAD" else f"origin/{branch}"
        ls_res = subprocess.run(
            ["git", "ls-remote", "origin", remote_ref],
            capture_output=True,
            text=True,
            timeout=8,
            cwd=str(REPO_ROOT),
        )
        if ls_res.returncode == 0 and ls_res.stdout.strip():
            remote_sha = ls_res.stdout.strip().split()[0]
            if remote_sha == local_sha:
                log_pass(f"Local HEAD ({local_sha[:7]}) matches remote '{remote_label}'.")
            elif _is_git_ancestor(remote_sha, local_sha):
                log_warn(
                    f"Local branch is AHEAD of '{remote_label}' ({remote_sha[:7]}). Run: git push origin {branch}"
                )
            elif _is_git_ancestor(local_sha, remote_sha):
                log_warn(
                    f"Local branch is BEHIND '{remote_label}' ({remote_sha[:7]}). Run: git pull origin {branch}"
                )
            else:
                log_warn(
                    f"Remote '{remote_label}' is at {remote_sha[:7]} while local HEAD is {local_sha[:7]} (behind or diverged, e.g. after a history rewrite). Check with 'git fetch origin && git status'; to align cleanly without local commits: 'git reset --hard {remote_label}'."
                )
        else:
            log_warn(f"Could not query remote '{remote_label}' via git ls-remote.")

        email_res = subprocess.run(
            ["git", "config", "--get", "user.email"],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        configured_email = email_res.stdout.strip() if email_res.returncode == 0 else ""
        if configured_email:
            if configured_email.endswith("@users.noreply.github.com"):
                log_pass("Git user.email uses a GitHub noreply address.")
            else:
                log_warn(
                    "Git user.email is not a GitHub noreply address. Recommended: git config --global user.email '<id>+<user>@users.noreply.github.com'"
                )
        else:
            log_warn("Git user.email is not configured in git config.")
        return True
    except Exception as e:
        log_warn(f"Could not fully verify git remote: {e}")
        return True


def run_tests() -> bool:
    print(f"\n{BOLD}[6/6] Automated Test Suite Execution{RESET}")
    result = subprocess.run(
        ["pytest", "-v"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    if result.returncode == 0:
        log_pass("All automated pytest test suites passed successfully.")
        return True
    else:
        log_fail("Pytest test suite failed! Details below:")
        print(result.stdout)
        print(result.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chromaflow Environment & Readiness Doctor")
    parser.add_argument(
        "--versions",
        action="store_true",
        help="Check only Python version and required package versions (fast, offline, no tests).",
    )
    args = parser.parse_args(argv)

    if args.versions:
        print(f"{BLUE}{BOLD}=== Chromaflow Version & Dependency Check ==={RESET}")
        checks = [
            check_python_version(),
            check_dependencies(),
        ]
        print(f"\n{BOLD}=== Zusammenfassung ==={RESET}")
        if all(checks):
            print(f"{GREEN}{BOLD}✔ Python- und Paketversionen sind vollständig.{RESET}\n")
            return 0
        print(f"{RED}{BOLD}✖ Python-Version oder Pflichtpakete fehlerhaft.{RESET}\n")
        return 1

    print(f"{BLUE}{BOLD}=== Chromaflow Environment & Readiness Doctor ==={RESET}")
    checks = [
        check_os(),
        check_python_version(),
        check_dependencies(),
        check_port_8000(),
        check_git_status(),
        run_tests(),
    ]

    print(f"\n{BOLD}=== Zusammenfassung ==={RESET}")
    if all(checks):
        print(f"{GREEN}{BOLD}✔ Alles bereit! Dein System ist voll einsatzfähig für Chromaflow.{RESET}\n")
        return 0
    else:
        print(f"{RED}{BOLD}✖ Es wurden Probleme gefunden. Bitte behebe die oben markierten Fehler.{RESET}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
