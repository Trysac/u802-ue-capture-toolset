# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Decision record 0006: function by function comparison with the official toolsets of Unreal Engine 5.8.4. It only proposes; no function changed.
- Add `python -m ue_capture_toolset compare` (difference image, `capture-diff.v1` and `tool-report.v1` reports, exit codes 0/1/2/3), a `capture.v1` `.c4.json` record next to every capture, the `compare_command` MCP function and `docs/LIMITATIONS.md`.
- Smoke test now starts with a Toolset Registry check of the four toolsets and the 7 CaptureTools functions, writes a path-free evidence JSON, and a docs test keeps engine claims in line with evidence/.

### Fixed

- The smoke test asserts the names the engine registry reports (class names, not plugin names).
- Docs state the smoke run of 2027-01-01 in Unreal Editor 5.8.4, with its JSON in `evidence/`.
- `docs/COMPARE.md` lists the console variables that make equal captures pass, with measurements.

## [0.2.0] - 2026-11-08

### Added

- Unreal plugin `plugin/CaptureToolset/` (Python only): `CaptureTools` toolset registered in the Toolset Registry with seven documented tools (`capture_viewport`, `capture_status`, `capture_pair`, `capture_series`, `capture_bug`, `list_captures`, `build_contact_sheet_md`).
- `mcp` module: flat parameters, JSON string results with `summary` first, errors returned as data, Saved folder taken from `unreal.Paths`, `capture_id` handles and a non-blocking `capture_status`.
- `compat` module: prefers `UnrealEditorSubsystem`, `EditorActorSubsystem` and `LevelEditorSubsystem`, falls back to `EditorLevelLibrary`; `capture_pair` uses `set_level_viewport_camera_info` when available.
- `capture_bug` records the mode (`editor` or `pie`); during Play In Editor it adds player 0's pawn location and rotation (`compat.pie_world` prefers `LevelEditorSubsystem.is_in_play_in_editor` and `UnrealEditorSubsystem.get_game_world`, falls back to `EditorLevelLibrary.get_game_world`; pawn via `GameplayStatics.get_player_pawn`).
- `hide_ui: bool = True` on `capture_viewport`, `capture_pair` and `capture_series`. HighResShot does not render editor UI, and no reliable console option to suppress show-flag overlays is known, so the flag is a documented no-op pending verification in UE 5.8.
- Adapter: `capture_viewport(camera=...)`, `capture_series(cursor=..., limit=...)` with `SeriesResult.cursor`, `cameras_with_tag`.
- `tools/build_plugin.py` (plugin zip with the vendored package), `tests/ue_smoke.py` (in-editor check), `skill/SKILL.md`, ADR 0003.

### Changed

- The pair camera fallback is spawned inside `ScopedEditorTransaction` when available (undoable).
- `docs/AGENT_USAGE.md` describes real `call_tool` usage; `docs/TESTING.md` lists the in-editor acceptance steps.

## [0.1.0] - 2026-11-08

### Added

- Add the pure capture core (resolution, paths, sidecars, git commit reader, log scan, Markdown reports and contact sheets) and a thin Unreal adapter with viewport, pair, series and bug captures.
- Initial project structure from the factory utility template.
