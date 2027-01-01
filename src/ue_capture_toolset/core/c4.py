"""C4 ``capture.v1`` record written next to every capture."""

from __future__ import annotations

import json
from importlib import metadata
from pathlib import Path
from typing import Any

from .sidecar import Sidecar

__all__ = ["build_capture_record", "c4_path_for", "package_version", "write_capture_record"]


def package_version() -> str:
    """Return the installed package version, or ``0.0.0`` when not installed."""
    try:
        return metadata.version("trysac-ue-capture-toolset")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def c4_path_for(image: str | Path) -> Path:
    """Return the ``.c4.json`` path next to an image path."""
    path = Path(image)
    return path.with_name(path.stem + ".c4.json")


def build_capture_record(sidecar: Sidecar, version: str | None = None) -> dict[str, Any]:
    """Build the ``capture.v1`` object for a sidecar (no ``sha256``: the image is not there yet)."""
    width, height = sidecar.resolution
    return {
        "captured_at": sidecar.captured_at,
        "scene": (sidecar.map or "unknown")[:200],
        "camera": (sidecar.camera or "unknown")[:120],
        "position": list(sidecar.location),
        "resolution": {"width": width, "height": height},
        "state": "",
        "seed": "",
        "version": (version or package_version())[:60],
        "profile": "",
    }


def write_capture_record(image: str | Path, sidecar: Sidecar) -> Path:
    """Write the ``.c4.json`` record for ``image`` and return its path."""
    target = c4_path_for(image)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(build_capture_record(sidecar), indent=2, sort_keys=True)
    target.write_text(text + "\n", "utf-8")
    return target
