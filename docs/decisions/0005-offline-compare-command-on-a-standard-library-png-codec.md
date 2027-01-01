# Offline compare command on a standard-library PNG codec

Status: accepted (generated, pending human review)

## Context

Captures must be compared outside the editor, with reports in the C4 and C5 contracts, and the package has no runtime dependency. Image libraries such as Pillow would add one, and the core already works with plain files.

## Decision

Implement a small 8-bit PNG reader and writer with zlib and struct, a pure comparison core (channel-maximum difference, integer rounding, 8-neighbour region search) and a thin argparse command `python -m ue_capture_toolset compare`. Reports are plain dictionaries written as JSON and checked against schemas shipped in schemas/. Captures additionally write a `.c4.json` record, and the MCP layer only returns the command line so that no image is read inside the editor.

## Consequences

No new dependency and no `unreal` import, at the price of slower pure-Python pixel loops and no support for palette, 16-bit or interlaced PNGs (exit code 2). Limits are starting values that real captures have not validated. A limit missing from the limits file fails as `no-limit`. Listing captures must skip `.c4.json` files.
