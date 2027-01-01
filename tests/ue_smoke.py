"""In-editor smoke test (NOT collected by pytest). Run inside Unreal Editor 5.8 with the plugin on.

Output Log > Cmd > Python:  py "<repo>/tests/ue_smoke.py"
It writes ``<Project>/Saved/Smoke/u802-ue-capture-toolset.json`` with one entry per step, and a
path-free copy ``Saved/Smoke/evidence-<date>.json`` (repo, commit, engine, date, passed, total,
steps) that a person copies into ``evidence/`` after the run. The first step, ``registry``,
confirms in the Toolset Registry that the four toolsets and the 7 CaptureToolset functions are
registered. Because HighResShot is asynchronous, capture steps run one at a time from a Slate
post-tick callback: each waits (without blocking the game thread) until the previous capture is
ready or timed out. The reports are rewritten after every step; ``finished`` is true at the end.
It only writes new files under Saved/Captures and Saved/Smoke and may leave one camera actor named
``Pair_smoke-after`` in the level (legacy path); it never deletes anything.
"""

import json
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import unreal

REPO = "u802-ue-capture-toolset"
TIMEOUT_S = 30.0

try:
    _HERE = Path(__file__).resolve().parent
except NameError:  # some editor versions exec the script without __file__
    _HERE = Path.cwd() / "tests"
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import smoke_support  # noqa: E402


def main() -> None:
    saved = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_saved_dir()))
    rec = smoke_support.Recorder(
        REPO,
        str(unreal.SystemLibrary.get_engine_version()),
        saved,
        smoke_support.read_commit(_HERE.parent),
        datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    )
    state = {"pending": None, "ids": [], "handle": None}
    results = rec.results

    # First step: the registry, before anything imports the toolset modules.
    rec.step("registry", lambda: smoke_support.registry_step(unreal))

    try:
        from ue_capture_toolset import compat, mcp
    except Exception:  # record the failure; the registry step is already saved
        rec.add("import ue_capture_toolset", False, error=traceback.format_exc()[-2000:])
        report = rec.write(True)
        unreal.log(f"[smoke] {REPO}: {report['passed']}/{report['total']} ok -> {rec.target}")
        return

    def step(name, fn):
        return rec.step(name, fn)

    def shot(name, fn):
        parsed = step(name, fn)
        if isinstance(parsed, dict):
            capture_id = parsed.get("capture_id")
            if capture_id is None and parsed.get("captures"):
                capture_id = parsed["captures"][0]["capture_id"]
            if capture_id:
                state["pending"] = capture_id
                state["ids"].append(capture_id)

    def first_id():
        return state["ids"][0] if state["ids"] else "Captures/missing.png"

    step("api: editor", lambda: {"api": type(compat.editor_api(unreal)).__name__})
    step("api: actors", lambda: {"api": type(compat.actor_api(unreal)).__name__})
    step("api: level", lambda: {"api": type(compat.level_api(unreal)).__name__})
    step(
        "api: set_level_viewport_camera_info",
        lambda: {
            "present": hasattr(
                unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem),
                "set_level_viewport_camera_info",
            )
        },
    )
    step("api: pie world (null outside PIE)", lambda: {"pie": str(compat.pie_world(unreal))})
    step("toolset module imports", lambda: {"module": __import__("capture_toolset_mcp").__name__})

    queue = [
        lambda: shot("capture_viewport", lambda: mcp.capture_viewport(unreal, "smoke viewport")),
        lambda: shot("capture_pair", lambda: mcp.capture_pair(unreal, first_id(), "smoke-after")),
        lambda: shot(
            "capture_bug", lambda: mcp.capture_bug(unreal, "Smoke bug", "low", "from ue_smoke.py")
        ),
        lambda: step("list_captures", lambda: mcp.list_captures(unreal, 10, label="smoke")),
        lambda: step(
            "build_contact_sheet_md",
            lambda: mcp.build_contact_sheet_md(unreal, json.dumps(state["ids"]), "Smoke"),
        ),
    ]

    def tick(_delta):
        try:
            if state["pending"] is not None:
                status = json.loads(mcp.capture_status(unreal, state["pending"], TIMEOUT_S))
                if status.get("pending"):
                    return
                ok = status.get("ready") == 1
                rec.add(f"ready: {state['pending']}", ok, result=status)
                state["pending"] = None
                return
            if queue:
                queue.pop(0)()
                return
        except Exception:  # never leave the callback registered on failure
            rec.add("tick", False, error=traceback.format_exc()[-2000:])
        unreal.unregister_slate_post_tick_callback(state["handle"])
        report = rec.write(True)
        unreal.log(f"[smoke] {REPO}: {report['passed']}/{report['total']} ok -> {rec.target}")

    rec.write(False)
    state["handle"] = unreal.register_slate_post_tick_callback(tick)
    _ = (results, time)


main()
