# Root documentation update (copy by hand)

The root `README.md`, `llms.txt` and `AGENTS.md` are outside the allowed paths of this change. The
maintainer copies the text below into them.

## Status line for README.md and llms.txt

Not tested inside Unreal yet. The pytest suite covers the Python package; the in-editor smoke test
`tests/ue_smoke.py` has not produced saved evidence. Until a JSON file exists in `evidence/`, make
no claim about an engine run.

## Smoke test paragraph for README.md

Run `py "<repo>/tests/ue_smoke.py"` in the Unreal Output Log with the four plugins installed in one
project: AssetIntakeToolset, CaptureToolset, RenderProfilesToolset and PerfProbeToolset. The first
step, `registry`, reads the Toolset Registry and fails, naming what is missing, unless all four
toolsets are registered and CaptureToolset exposes `capture_viewport`, `capture_status`,
`capture_pair`, `capture_series`, `capture_bug`, `list_captures` and `build_contact_sheet_md`. The
script writes `Saved/Smoke/evidence-<date>.json` (repo, commit, engine, date, passed, total, steps)
with no machine paths. Copy that file into `evidence/`; never write it by hand.

## Line for AGENTS.md

- `tests/ue_smoke.py` runs only inside the editor. Only its output may be copied into `evidence/`.
  Docs may state an engine result only when a file in `evidence/` shows it; `tests/test_docs_match_evidence.py`
  enforces this.

## After an all-green evidence file exists

Replace the status line with one that states the evidence `engine`, its `date` and what was not
tested (for example Play In Editor captures or engine versions other than the one recorded). If the
evidence has a failed step, keep the status line above and do not claim a successful run.
