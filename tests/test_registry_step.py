"""Tests for the smoke registry step, recorder, commit discovery and evidence sanitizing."""

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import smoke_support as ss

TOOLSETS = ["AssetIntakeToolset", "CaptureToolset", "RenderProfilesToolset", "PerfProbeToolset"]


def fake_unreal(data: Any, raw: Any = None) -> Any:
    payload = raw if raw is not None else json.dumps(data)
    return SimpleNamespace(
        ToolsetRegistry=SimpleNamespace(get_all_toolset_json_schemas=lambda: payload)
    )


def registry(without: str = "", drop_toolset: str = "") -> list[dict[str, Any]]:
    out = []
    for i, name in enumerate(TOOLSETS):
        if name == drop_toolset:
            continue
        fns = list(ss.CAPTURE_FUNCTIONS) if name == "CaptureToolset" else ["other"]
        fns = [f for f in fns if f != without]
        qualified = f"mod{i}.{name}" if i % 2 else f"pkg.toolsets.mod{i}.{name}"
        out.append(
            {
                "name": qualified,
                "tools": [{"name": f"{qualified}.{f}", "description": "x"} for f in fns],
            }
        )
    return out


def test_all_present_passes() -> None:
    result = ss.registry_step(fake_unreal(registry()))
    assert result["ok"] is True
    assert "error" not in result
    assert result["missing"] == []


def test_removed_function_fails_and_names_it() -> None:
    result = ss.registry_step(fake_unreal(registry(without="capture_pair")))
    assert result["ok"] is False
    assert "capture_pair" in result["error"]


def test_missing_toolset_names_it() -> None:
    result = ss.registry_step(fake_unreal(registry(drop_toolset="PerfProbeToolset")))
    assert result["ok"] is False
    assert "PerfProbeToolset" in result["error"]


def test_missing_capture_toolset_names_all_functions() -> None:
    result = ss.registry_step(fake_unreal(registry(drop_toolset="CaptureToolset")))
    assert result["ok"] is False
    assert "toolset CaptureToolset" in result["error"]
    assert "CaptureToolset.list_captures" in result["error"]


def test_string_tools_and_bad_entries() -> None:
    data: list[Any] = [
        {"name": "a.CaptureToolset", "tools": list(ss.CAPTURE_FUNCTIONS)},
        "junk",
        {"name": 3},
        {"name": "AssetIntakeToolset", "tools": "notalist"},
        {"name": "x.RenderProfilesToolset", "tools": [1, {"name": 2}]},
        {"name": "PerfProbeToolset"},
    ]
    assert ss.registry_step(fake_unreal(data))["ok"] is True


def test_unreadable_registry() -> None:
    assert ss.registry_step(fake_unreal(None, raw="not json"))["ok"] is False
    assert "array" in ss.registry_step(fake_unreal({"a": 1}))["error"]
    assert ss.registry_step(SimpleNamespace())["ok"] is False


def test_recorder_registry_is_first_and_failure_continues(tmp_path: Path) -> None:
    rec = ss.Recorder("repo", "5.8.4", tmp_path, None, "2025-01-02", clock=lambda: 1.0)
    rec.step("registry", lambda: ss.registry_step(fake_unreal(registry(without="capture_bug"))))
    rec.step("next", lambda: {"fine": 1})
    rec.step("json string", lambda: json.dumps({"error": "boom"}))
    rec.step("raises", lambda: 1 / 0)
    report = json.loads((tmp_path / "Smoke" / "repo.json").read_text(encoding="utf-8"))
    assert next(s["step"] for s in report["steps"]) == "registry"
    assert [s["ok"] for s in report["steps"]] == [False, True, False, False]
    assert report["passed"] == 1 and report["total"] == 4 and report["finished"] is False
    assert "capture_bug" in report["steps"][0]["result"]["error"]
    assert rec.write(True)["finished"] is True


def test_evidence_has_no_machine_paths(tmp_path: Path) -> None:
    rec = ss.Recorder("repo", "5.8.4-C:\\Users\\bob", tmp_path, "a" * 40, "2025-01-02")

    def boom() -> None:
        raise RuntimeError('File "C:\\Users\\bob\\x.py" in /home/al/y and /Users/zed/z \\\\srv\\s')

    rec.step("boom", boom)
    rec.step("paths", lambda: {"p": "D:/work/a.py", "n": [1, None, True, 2.5], "k\\x": object})
    rec.write(True)
    path = tmp_path / "Smoke" / "evidence-2025-01-02.json"
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["commit"] == "a" * 40
    assert data["date"] == "2025-01-02" and data["repo"] == "repo"
    assert {"engine", "passed", "total", "steps"} <= set(data)
    assert "\\" not in text
    assert "/Users/" not in text and "/home/" not in text
    assert not re.search(r"[A-Za-z]:[\\/]", text)
    assert "saved_dir" not in data


def test_sanitize_paths_with_spaces() -> None:
    for sample in (
        'File "C:\\Users\\Bob Lee\\my game\\x y.py", line 3',
        "cannot open C:/Users/Bob Lee/my game/x.py",
        "cannot open /home/bob lee/my game/x.py",
        "cannot open \\\\server\\Bob Lee\\x.py",
    ):
        out = ss.sanitize_text(sample)
        assert "<path>" in out
        for leaked in ("Bob", "bob", "Lee", "lee", "game", "server", "x.py", "y.py"):
            assert leaked not in out, out


def test_sanitize_neighbours() -> None:
    assert ss.sanitize_text("http://example.test/a") == "http://example.test/a"
    assert ss.sanitize_text("/Game/Maps/Main") == "/Game/Maps/Main"
    assert ss.sanitize_text("a\r\nb\tc") == "a | b c"
    assert ss.sanitize_value(("x", 1)) == ["x", 1]


def test_read_commit_variants(tmp_path: Path) -> None:
    sha = "b" * 40
    assert ss.read_commit(tmp_path, {"GIT_COMMIT": sha.upper()}) == sha
    assert ss.read_commit(tmp_path, {"GITHUB_SHA": sha}) == sha
    assert ss.read_commit(tmp_path, {"GIT_COMMIT": "zzz"}) is None
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    assert ss.read_commit(tmp_path, {}) is None
    (git / "packed-refs").write_text(f"# x\n{sha} refs/heads/main\n", encoding="utf-8")
    assert ss.read_commit(tmp_path, {}) == sha
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "refs" / "heads" / "main").write_text("c" * 40 + "\n", encoding="utf-8")
    assert ss.read_commit(tmp_path, {}) == "c" * 40
    (git / "HEAD").write_text("d" * 40, encoding="utf-8")
    assert ss.read_commit(tmp_path, {}) == "d" * 40
    (git / "HEAD").write_text("garbage", encoding="utf-8")
    assert ss.read_commit(tmp_path, {}) is None
    (git / "HEAD").unlink()
    assert ss.read_commit(tmp_path, {}) is None


def test_read_commit_default_env() -> None:
    value = ss.read_commit(Path("/nonexistent-dir-for-test"))
    assert value is None or re.match(r"^[0-9a-f]{7,40}$", value)


def test_acceptance_files_exist() -> None:
    root = Path(__file__).resolve().parent.parent
    for name in ("tests/test_registry_step.py", "tests/test_docs_match_evidence.py", "uv.lock"):
        assert (root / name).is_file(), name


def test_smoke_script_runs_registry_before_importing_toolset() -> None:
    source = (Path(__file__).resolve().parent / "ue_smoke.py").read_text(encoding="utf-8")
    registry_at = source.index('rec.step("registry"')
    assert registry_at < source.index("from ue_capture_toolset import")
    assert registry_at < source.index('__import__("capture_toolset_mcp")')
