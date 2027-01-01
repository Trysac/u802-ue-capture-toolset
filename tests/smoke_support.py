"""Helpers for tests/ue_smoke.py, importable without Unreal (so pytest can test them).

Holds the Toolset Registry check, the step recorder, commit discovery and the path-free
evidence copy. Nothing here imports ``unreal``; the module is passed in by the caller.
"""

from __future__ import annotations

import json
import os
import re
import time
import traceback
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

EXPECTED_TOOLSETS = (
    "AssetIntakeToolset",
    "CaptureToolset",
    "RenderProfilesToolset",
    "PerfProbeToolset",
)
CAPTURE_FUNCTIONS = (
    "capture_viewport",
    "capture_status",
    "capture_pair",
    "capture_series",
    "capture_bug",
    "list_captures",
    "build_contact_sheet_md",
)

# Paths may hold spaces: a quoted path ends at its quote, a bare one at its last folder and name.
_START = r"(?:\b[A-Za-z]:/|(?<![:\w/])//|/(?:Users|home)/)"
_QUOTED = re.compile(r"(?<=[\"'])" + _START + r"[^\"'\n]*")
_BARE = re.compile(_START + r"(?:[^/<>\"'\n]*/)*[^\s<>\"']*")
_CONTROL = re.compile(r"[\x00-\x1f]")
_HEX = re.compile(r"^[0-9a-f]{7,40}$")


def last_segment(name: str) -> str:
    """Return the last dot-separated segment of a qualified registry name."""
    return name.rsplit(".", 1)[-1]


def _tool_names(tools: Any) -> set[str]:
    names: set[str] = set()
    if isinstance(tools, list):
        for tool in tools:
            if isinstance(tool, str):
                names.add(last_segment(tool))
            elif isinstance(tool, dict) and isinstance(tool.get("name"), str):
                names.add(last_segment(tool["name"]))
    return names


def registry_step(unreal: Any) -> dict[str, Any]:
    """Check the Toolset Registry. Returns a dict with ``ok``; failures carry ``error``."""
    try:
        data = json.loads(unreal.ToolsetRegistry.get_all_toolset_json_schemas())
    except Exception as exc:  # any failure reading the registry is a failed step
        return {"ok": False, "error": f"registry unreadable: {type(exc).__name__}: {exc}"[:300]}
    if not isinstance(data, list):
        return {"ok": False, "error": "registry unreadable: expected a JSON array"}
    registered: dict[str, set[str]] = {}
    for entry in data:
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            registered.setdefault(last_segment(entry["name"]), set()).update(
                _tool_names(entry.get("tools"))
            )
    missing: list[str] = [f"toolset {n}" for n in EXPECTED_TOOLSETS if n not in registered]
    have = registered.get("CaptureToolset", set())
    missing += [f"function CaptureToolset.{f}" for f in CAPTURE_FUNCTIONS if f not in have]
    result: dict[str, Any] = {
        "ok": not missing,
        "registered_toolsets": sorted(registered),
        "capture_functions": sorted(have),
        "missing": missing,
    }
    if missing:
        result["error"] = "missing from registry: " + ", ".join(missing)
    return result


def read_commit(repo_root: Path, env: Mapping[str, str] | None = None) -> str | None:
    """Commit from GIT_COMMIT / GITHUB_SHA or the .git files; None when unknown."""
    env = os.environ if env is None else env
    for key in ("GIT_COMMIT", "GITHUB_SHA"):
        value = env.get(key, "").strip().lower()
        if _HEX.match(value):
            return value
    git = repo_root / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head[4:].strip()
            ref_file = git / ref
            if ref_file.is_file():
                head = ref_file.read_text(encoding="utf-8").strip()
            else:
                head = ""
                packed = git / "packed-refs"
                if packed.is_file():
                    for line in packed.read_text(encoding="utf-8").splitlines():
                        parts = line.split()
                        if len(parts) == 2 and parts[1] == ref:
                            head = parts[0]
                            break
    except (OSError, UnicodeDecodeError):
        return None
    head = head.lower()
    return head if _HEX.match(head) else None


def sanitize_text(text: str) -> str:
    """Remove machine paths, backslashes, double quotes and control characters."""
    text = text.replace("\\", "/")
    text = _BARE.sub("<path>", _QUOTED.sub("<path>", text)).replace('"', "'")
    text = text.replace("\r", "").replace("\n", " | ")
    return _CONTROL.sub(" ", text)


def sanitize_value(value: Any) -> Any:
    """Recursively sanitize every string (keys included) of a JSON-like value."""
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, dict):
        return {sanitize_text(str(k)): sanitize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_value(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return sanitize_text(str(value))


def build_evidence(report: Mapping[str, Any], commit: str | None, date: str) -> dict[str, Any]:
    """Path-free evidence copy of a smoke report."""
    return {
        "repo": sanitize_text(str(report.get("repo", ""))),
        "commit": commit,
        "engine": sanitize_text(str(report.get("engine", ""))),
        "date": date,
        "finished": bool(report.get("finished", False)),
        "passed": report.get("passed", 0),
        "total": report.get("total", 0),
        "steps": sanitize_value(list(report.get("steps", []))),
    }


class Recorder:
    """Collects smoke steps and rewrites the report and the evidence copy after each one."""

    def __init__(
        self,
        repo: str,
        engine: str,
        saved_dir: Path,
        commit: str | None,
        date: str,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.repo = repo
        self.engine = engine
        self.saved_dir = saved_dir
        self.commit = commit
        self.date = date
        self.clock = clock
        self.results: list[dict[str, Any]] = []
        self.out_dir = saved_dir / "Smoke"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.target = self.out_dir / f"{repo}.json"
        self.evidence_path = self.out_dir / f"evidence-{date}.json"

    def report(self, finished: bool) -> dict[str, Any]:
        """The smoke report, with the historical shape."""
        return {
            "repo": self.repo,
            "engine": self.engine,
            "saved_dir": str(self.saved_dir),
            "finished": finished,
            "passed": sum(1 for r in self.results if r["ok"]),
            "total": len(self.results),
            "steps": self.results,
        }

    def write(self, finished: bool) -> dict[str, Any]:
        """Write both JSON files and return the report."""
        report = self.report(finished)
        self.target.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        evidence = build_evidence(report, self.commit, self.date)
        self.evidence_path.write_text(
            json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return report

    def add(self, name: str, ok: bool, **extra: Any) -> None:
        """Append a step entry and persist."""
        self.results.append({"step": name, "ok": ok, **extra})
        self.write(False)

    def step(self, name: str, fn: Callable[[], Any]) -> Any:
        """Run fn, record the outcome and never raise."""
        started = self.clock()
        parsed: Any = None
        try:
            value = fn()
            parsed = json.loads(value) if isinstance(value, str) else value
            failed = isinstance(parsed, dict) and ("error" in parsed or parsed.get("ok") is False)
            self.results.append({"step": name, "ok": not failed, "result": parsed})
        except Exception:  # the smoke test records every failure instead of stopping
            parsed = None
            self.results.append(
                {"step": name, "ok": False, "error": traceback.format_exc()[-2000:]}
            )
        self.results[-1]["seconds"] = round(self.clock() - started, 3)
        self.write(False)
        return parsed
