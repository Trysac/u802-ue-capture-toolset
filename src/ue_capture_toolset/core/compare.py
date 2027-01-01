"""Compare two captures: C4 capture-diff.v1, C5 tool-report.v1 and a difference image."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any

from . import png as _png
from .c4 import package_version
from .errors import CaptureError

__all__ = [
    "DEFAULT_LIMITS",
    "DEFAULT_TOLERANCE",
    "EXIT_CODES",
    "MEASURES",
    "Limits",
    "Measures",
    "Outcome",
    "load_limits",
    "measure",
    "run_compare",
]

DEFAULT_TOLERANCE = 8
DEFAULT_LIMITS: dict[str, Any] = {
    "tolerance": 8,
    "percent_over_tolerance": "0.1",
    "largest_region_px": 64,
    "mean_difference": "0.5",
}
MAX_LIMITS_BYTES = 65_536
MEASURES = ("percent_over_tolerance", "largest_region_px", "mean_difference")
EXIT_CODES = {"pass": 0, "advisory": 0, "fail": 1, "not_measured": 3}
TOOL_NAME = "ue-capture-toolset compare"


@dataclass(frozen=True)
class Limits:
    """Tolerance and the three limits; a limit is None when the limits file lacks it."""

    tolerance: int
    limits: dict[str, Fraction | None]


@dataclass(frozen=True)
class Measures:
    """The three measures, the over-tolerance mask and the alpha state."""

    percent: Fraction
    region: int
    mean: Fraction
    mask: bytes
    alpha_opaque: bool
    width: int
    height: int


@dataclass(frozen=True)
class Outcome:
    """Result of ``run_compare``. ``diff`` is None when the images cannot be measured."""

    exit_code: int
    verdict: str
    summary: str
    diff: dict[str, Any] | None
    report: dict[str, Any]
    findings: tuple[dict[str, Any], ...]


def _read_bytes(path: str | Path, cap: int, what: str) -> bytes:
    target = Path(path)
    try:
        if target.stat().st_size > cap:
            raise CaptureError("file_too_large", f"{what} is too large")
        return target.read_bytes()
    except OSError as exc:
        raise CaptureError("io_error", f"cannot read {what}") from exc


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _number(name: str, value: Any, integer: bool) -> Fraction:
    bad = CaptureError("invalid_limits", f"{name} must be a non-negative number")
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise bad
    try:
        number = Fraction(str(value).strip())
    except (ValueError, ZeroDivisionError) as exc:
        raise bad from exc
    if number < 0 or (integer and number.denominator != 1):
        raise bad
    return number


def load_limits(path: str | Path | None) -> tuple[Limits, str]:
    """Read the optional limits file; returns the limits and the SHA-256 of the configuration.

    Without a file the defaults apply and the hash is that of their canonical JSON. With a file,
    a measure limit it does not name is None (reported as ``no-limit``).

    Raises:
        CaptureError: ``invalid_limits``, ``io_error`` or ``file_too_large``.
    """
    if path is None:
        raw = json.dumps(DEFAULT_LIMITS, sort_keys=True).encode("utf-8")
        data: dict[str, Any] = dict(DEFAULT_LIMITS)
    else:
        raw = _read_bytes(path, MAX_LIMITS_BYTES, "limits file")
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise CaptureError("invalid_limits", "limits file is not valid JSON") from exc
        if not isinstance(parsed, dict):
            raise CaptureError("invalid_limits", "limits file must be a JSON object")
        unknown = sorted(set(parsed) - set(DEFAULT_LIMITS))
        if unknown:
            raise CaptureError("invalid_limits", f"unknown limit key {unknown[0][:60]!r}")
        data = parsed
    tolerance = _number("tolerance", data.get("tolerance", DEFAULT_TOLERANCE), True)
    if tolerance > 255:
        raise CaptureError("invalid_limits", "tolerance must be between 0 and 255")
    limits = {
        name: _number(name, data[name], name == "largest_region_px") if name in data else None
        for name in MEASURES
    }
    return Limits(int(tolerance), limits), _sha(raw)


def _round4(numerator: int, denominator: int) -> Fraction:
    quotient, remainder = divmod(numerator * 10000, denominator)
    if 2 * remainder >= denominator:
        quotient += 1
    return Fraction(quotient, 10000)


def _largest_region(mask: bytearray, width: int, height: int) -> int:
    seen = bytearray(len(mask))
    best = 0
    for start in range(len(mask)):
        if not mask[start] or seen[start]:
            continue
        seen[start] = 1
        stack = [start]
        size = 0
        while stack:
            p = stack.pop()
            size += 1
            y, x = divmod(p, width)
            for ny in range(max(0, y - 1), min(height, y + 2)):
                for nx in range(max(0, x - 1), min(width, x + 2)):
                    q = ny * width + nx
                    if mask[q] and not seen[q]:
                        seen[q] = 1
                        stack.append(q)
        best = max(best, size)
    return best


def measure(reference: _png.Image, candidate: _png.Image, tolerance: int) -> Measures:
    """Measure two images of the same size (channel difference; alpha ignored).

    Raises:
        CaptureError: ``size_mismatch`` when the sizes differ.
    """
    width, height = reference.width, reference.height
    if (width, height) != (candidate.width, candidate.height):
        raise CaptureError("size_mismatch", "images must have the same size")
    a = reference.to_rgba()
    b = candidate.to_rgba()
    total = width * height
    mask = bytearray(total)
    over = 0
    summed = 0
    opaque = True
    for i in range(total):
        o = 4 * i
        d = max(abs(a[o] - b[o]), abs(a[o + 1] - b[o + 1]), abs(a[o + 2] - b[o + 2]))
        summed += d
        if d > tolerance:
            mask[i] = 1
            over += 1
        if a[o + 3] != 255 or b[o + 3] != 255:
            opaque = False
    return Measures(
        percent=_round4(over * 100, total),
        region=_largest_region(mask, width, height),
        mean=_round4(summed, total),
        mask=bytes(mask),
        alpha_opaque=opaque,
        width=width,
        height=height,
    )


def _diff_image(result: Measures) -> bytes:
    data = bytearray(result.width * result.height * 3)
    for i, flag in enumerate(result.mask):
        if flag:
            data[3 * i] = 255
    return _png.encode_png(result.width, result.height, 3, bytes(data))


def _json_number(name: str, value: Fraction) -> int | float:
    return int(value) if name == "largest_region_px" else float(value)


def _evaluate(
    result: Measures, limits: Limits, ref_sha: str, cand_sha: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    values = {
        "percent_over_tolerance": result.percent,
        "largest_region_px": Fraction(result.region),
        "mean_difference": result.mean,
    }
    measures: dict[str, Any] = {}
    findings: list[dict[str, Any]] = []
    for name in MEASURES:
        value = _json_number(name, values[name])
        limit = limits.limits[name]
        row: dict[str, Any] = {"value": value, "limit": 0}
        if limit is None:
            findings.append(
                {
                    "rule": "no-limit",
                    "severity": "error",
                    "subject": name,
                    "value": value,
                    "limit": None,
                    "message": f"no limit configured for {name}",
                }
            )
        else:
            shown = _json_number(name, limit)
            row["limit"] = shown
            ok = values[name] <= limit
            findings.append(
                {
                    "rule": name,
                    "severity": "info" if ok else "error",
                    "subject": name,
                    "value": value,
                    "limit": shown,
                    "message": f"{name} {value} "
                    + ("is within the limit" if ok else "exceeds the limit")
                    + f" {shown}",
                }
            )
        if name == "largest_region_px":
            row["neighbours"] = 8
        measures[name] = row
    diff: dict[str, Any] = {
        "reference": ref_sha,
        "candidate": cand_sha,
        "tolerance": limits.tolerance,
        "measures": measures,
        "excluded_zones": [],
        "alpha_opaque": result.alpha_opaque,
        "alpha_ignored": not result.alpha_opaque,
    }
    return diff, findings


def _write(folder: Path, name: str, content: bytes) -> None:
    try:
        (folder / name).write_bytes(content)
    except OSError as exc:
        raise CaptureError("io_error", f"cannot write {name}") from exc


def _json_bytes(document: dict[str, Any]) -> bytes:
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _remove_stale_diff(folder: Path, inputs: tuple[Path, Path]) -> None:
    """Delete an earlier run's diff files, never one of the compared images."""
    keep = {path.resolve() for path in inputs}
    for name in ("diff.png", "capture-diff.json"):
        target = folder / name
        if target.resolve() in keep:
            continue
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            raise CaptureError("io_error", f"cannot remove the earlier {name}") from exc


def run_compare(
    reference: str | Path,
    candidate: str | Path,
    out_dir: str | Path,
    limits_path: str | Path | None = None,
    *,
    now: Callable[[], datetime] | None = None,
) -> Outcome:
    """Compare two PNG captures and write ``diff.png``, ``capture-diff.json``, ``tool-report.json``.

    Different sizes give a ``fail`` finding and no diff files besides the report; diff files left
    in the folder by an earlier run are removed, so they cannot be read as this run's result.

    Raises:
        CaptureError: unreadable or unsupported input, or an invalid limits file (exit code 2).
    """
    limits, config_sha = load_limits(limits_path)
    ref_raw = _read_bytes(reference, _png.MAX_FILE_BYTES, "reference")
    cand_raw = _read_bytes(candidate, _png.MAX_FILE_BYTES, "candidate")
    ref = _png.decode_png(ref_raw)
    cand = _png.decode_png(cand_raw)
    ref_sha = _sha(ref_raw)
    cand_sha = _sha(cand_raw)
    folder = Path(out_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CaptureError("io_error", "cannot create the output folder") from exc
    diff: dict[str, Any] | None = None
    if (ref.width, ref.height) != (cand.width, cand.height):
        _remove_stale_diff(folder, (Path(reference), Path(candidate)))
        findings = [
            {
                "rule": "size-mismatch",
                "severity": "error",
                "subject": "resolution",
                "value": f"{cand.width}x{cand.height}",
                "limit": f"{ref.width}x{ref.height}",
                "message": "the images have different sizes",
            }
        ]
        verdict = "fail"
        summary = (
            f"compare fail: sizes differ ({ref.width}x{ref.height} vs {cand.width}x{cand.height})"
        )
    else:
        result = measure(ref, cand, limits.tolerance)
        diff, findings = _evaluate(result, limits, ref_sha, cand_sha)
        verdict = "fail" if any(f["severity"] == "error" for f in findings) else "pass"
        diff["verdict"] = verdict
        _write(folder, "diff.png", _diff_image(result))
        _write(folder, "capture-diff.json", _json_bytes(diff))
        summary = (
            f"compare {verdict}: {float(result.percent)}% over tolerance {limits.tolerance}, "
            f"largest region {result.region} px, mean difference {float(result.mean)}"
        )
    when = now() if now is not None else datetime.now(timezone.utc)
    report: dict[str, Any] = {
        "tool": TOOL_NAME,
        "tool_version": package_version(),
        "date": when.isoformat(timespec="seconds"),
        "inputs": [
            {"path": str(reference), "sha256": ref_sha},
            {"path": str(candidate), "sha256": cand_sha},
        ],
        "config_sha256": config_sha,
        "verdict": verdict,
        "findings": findings,
        "summary": summary[:200],
    }
    _write(folder, "tool-report.json", _json_bytes(report))
    return Outcome(EXIT_CODES[verdict], verdict, summary[:200], diff, report, tuple(findings))
