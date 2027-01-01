"""The docs may only claim what the JSON files in evidence/ prove."""

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
NOT_TESTED = "Not tested inside Unreal yet"
CLAIM = re.compile(
    r"tested successfully|tested (?:in|inside|on) (?:unreal|ue)|smoke[- ]test(?:ed)? passed"
    r"|verified in (?:unreal|ue)|all steps passed",
    re.IGNORECASE,
)


def is_green(evidence: dict[str, Any]) -> bool:
    steps = evidence.get("steps") or []
    return (
        bool(steps)
        and steps[0].get("step") == "registry"
        and all(s.get("ok") is True for s in steps)
        and evidence.get("passed") == evidence.get("total") == len(steps)
    )


def check_docs(docs_dir: Path, evidence_dir: Path) -> list[str]:
    """Return the problems found between docs and evidence (empty when consistent)."""
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(docs_dir.rglob("*.md")))
    stripped = re.sub(re.escape(NOT_TESTED), "", text, flags=re.IGNORECASE)
    evidence = []
    if evidence_dir.is_dir():
        for path in sorted(evidence_dir.glob("*.json")):
            evidence.append(json.loads(path.read_text(encoding="utf-8")))
    problems: list[str] = []
    if not evidence:
        if NOT_TESTED.lower() not in text.lower() and CLAIM.search(stripped):
            problems.append("docs claim an engine run but evidence/ is empty")
        return problems
    newest = max(evidence, key=lambda e: str(e.get("date", "")))
    if not is_green(newest):
        if CLAIM.search(stripped):
            problems.append("docs claim success but the evidence has a failed step")
        return problems
    update = docs_dir / "root-docs-update.md"
    body = update.read_text(encoding="utf-8") if update.is_file() else ""
    for key in ("engine", "date"):
        if str(newest.get(key, "")) not in body or not newest.get(key):
            problems.append(f"root-docs-update.md must state the evidence {key}")
    if not re.search(r"not tested", re.sub(re.escape(NOT_TESTED), "", body, flags=re.I), re.I):
        problems.append("root-docs-update.md must state what was not tested")
    return problems


def write_evidence(directory: Path, name: str, steps: list[bool], date: str = "2025-03-04") -> None:
    directory.mkdir(exist_ok=True)
    data = {
        "repo": "r",
        "commit": None,
        "engine": "5.8.4",
        "date": date,
        "passed": sum(steps),
        "total": len(steps),
        "steps": [{"step": f"s{i}" if i else "registry", "ok": ok} for i, ok in enumerate(steps)],
    }
    (directory / name).write_text(json.dumps(data), encoding="utf-8")


def test_repository_docs_match_evidence() -> None:
    assert check_docs(ROOT / "docs", ROOT / "evidence") == []


def test_no_evidence_accepts_not_tested_phrase(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text(f"{NOT_TESTED}. Tested successfully later.", encoding="utf-8")
    assert check_docs(docs, tmp_path / "evidence") == []


def test_no_evidence_rejects_claim_without_phrase(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("The toolset was tested successfully.", encoding="utf-8")
    assert check_docs(docs, tmp_path / "evidence")
    (docs / "a.md").write_text("No engine statement here.", encoding="utf-8")
    assert check_docs(docs, tmp_path / "evidence") == []


def test_failed_evidence_rejects_claims(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    write_evidence(tmp_path / "evidence", "evidence-x.json", [True, False])
    (docs / "a.md").write_text("Tested in Unreal Engine 5.8.", encoding="utf-8")
    assert check_docs(docs, tmp_path / "evidence")
    (docs / "a.md").write_text(f"{NOT_TESTED}.", encoding="utf-8")
    assert check_docs(docs, tmp_path / "evidence") == []


def test_green_evidence_requires_engine_date_and_untested(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    write_evidence(tmp_path / "evidence", "evidence-x.json", [True, True])
    assert len(check_docs(docs, tmp_path / "evidence")) == 3
    (docs / "root-docs-update.md").write_text(
        "Engine 5.8.4, date 2025-03-04. What was not tested: PIE.", encoding="utf-8"
    )
    assert check_docs(docs, tmp_path / "evidence") == []


def test_empty_steps_are_not_green() -> None:
    assert not is_green({"steps": [], "passed": 0, "total": 0})
    assert not is_green({"steps": [{"ok": True}], "passed": 0, "total": 1})


def test_registry_must_be_the_first_step() -> None:
    steps = [{"step": "capture", "ok": True}, {"step": "registry", "ok": True}]
    assert not is_green({"steps": steps, "passed": 2, "total": 2})
    assert is_green({"steps": steps[::-1], "passed": 2, "total": 2})
