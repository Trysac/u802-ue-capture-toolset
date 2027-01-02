# Compare each function with the official Unreal toolsets

Status: proposed (nothing is removed until the maintainer approves it)

## Context

Unreal Engine 5.8 ships its own toolsets for the experimental MCP server. A function that repeats an official one costs maintenance and confuses an agent that sees both. On 2027-01-02 the Toolset Registry of Unreal Editor `5.8.4-58902052+++UE5+Release-5.8` on Windows was read with `unreal.ToolsetRegistry.get_all_toolset_json_schemas()`: 61 toolsets and 899 functions, this one included. The comparison reads names, descriptions and parameters. The official functions were not run.

## Decision

Proposal: keep the seven functions.

| Function | Official equivalent in 5.8.4 | Proposal | Reason |
|---|---|---|---|
| `capture_viewport` | `EditorAppToolset.CaptureViewport` | keep | The official function returns an image to the agent, with optional annotations, and takes no output file or resolution. This one writes a file at a chosen resolution with its C4 record. Use the official one to look at the scene now. |
| `capture_status` | none | keep | Needed to wait for the file of a capture. |
| `capture_pair` | none | keep | No official before and after capture. |
| `capture_series` | none | keep | No official series of cameras. |
| `capture_bug` | none | keep | No official bug evidence. |
| `list_captures` | none | keep | No official list of captures. |
| `build_contact_sheet_md` | none | keep | No official contact sheet. |

`CaptureEditorImage` and `CaptureAssetImage` are also official. They cover the editor window and asset previews, which this toolset does not capture.

## Consequences

The toolset stays as it is for now. The comparison must be repeated when the engine version changes, because the official toolsets are experimental.
