# Smoke test records registry evidence and docs follow it

Status: accepted (generated, pending human review)

## Context

tests/ue_smoke.py ran inside the editor without first confirming that the toolsets were registered, and the docs could claim an engine run that no saved file showed.

## Decision

The smoke script starts with a 'registry' step that reads the Toolset Registry JSON, matches names by last dot-separated segment, and requires the four toolsets plus the 7 CaptureToolset functions. Logic lives in tests/smoke_support.py so pytest can test it with a fake unreal module. The script writes a path-sanitized evidence-<date>.json that a person copies into evidence/. A docs test compares the docs with the newest evidence file.

## Consequences

A missing toolset or function fails one step with a clear name and the run continues. Docs cannot claim an engine run unless evidence/ proves it, and green evidence forces the docs to state engine, date and what was not tested. The sanitizer drops quotes, newlines and backslashes from the evidence copy, so tracebacks are less readable there; the full report under Saved/Smoke keeps them.
