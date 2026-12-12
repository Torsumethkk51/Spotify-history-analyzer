"""Compare the running environment with the team standard (requirements.txt)."""
from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path

SUPPORTED_PYTHON = ((3, 11), (3, 12))


def parse_requirements(path: str | Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[name.strip()] = version.strip()
    return pins


def check_environment(requirements_path: str | Path) -> list[str]:
    """Return human-readable problems (empty list = environment matches)."""
    if getattr(sys, "frozen", False):
        return []
    issues: list[str] = []
    if sys.version_info[:2] not in SUPPORTED_PYTHON:
        issues.append(
            f"Python {sys.version_info.major}.{sys.version_info.minor} is not supported; "
            "the team standard is Python 3.11.x or 3.12.x."
        )
    try:
        pins = parse_requirements(requirements_path)
    except OSError:
        return issues + ["requirements.txt could not be read."]
    for name, wanted in pins.items():
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            issues.append(f"{name} is not installed (required {wanted}).")
            continue
        if installed != wanted:
            issues.append(f"{name} {installed} is installed but {wanted} is required.")
    return issues
