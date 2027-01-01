# The compare command

```
python -m ue_capture_toolset compare REFERENCE.png CANDIDATE.png --out DIR [--limits FILE]
```

It runs without the Unreal editor and never imports `unreal`. It writes `diff.png` (red marks the
pixels above the tolerance), `capture-diff.json` (`capture-diff.v1`) and `tool-report.json`
(`tool-report.v1`), and prints a readable summary.

## Rule

Both files must be 8-bit PNGs of the same size; different sizes are a `fail`. The difference of a
pixel is the largest difference of its channels; alpha is ignored and a non-opaque alpha is
reported (`alpha_opaque` false, `alpha_ignored` true). Three measures are computed:

| Measure | Default limit |
|---|---|
| `percent_over_tolerance`: pixels whose difference is above the tolerance | 0.1 |
| `largest_region_px`: largest region above the tolerance, 8 neighbours | 64 |
| `mean_difference`: mean difference over the whole image, no tolerance | 0.5 |

The tolerance defaults to 8 of 255. Percent and mean are computed with integers and rounded to 4
decimals, half up. A value equal to its limit passes.

## Limits file

An optional JSON object with `tolerance`, `percent_over_tolerance`, `largest_region_px` and
`mean_difference`. A limit the file does not name is reported as `no-limit` and counts as a fail
(in `capture-diff.json` its `limit` is written as 0 because the schema has no null). Without a file
the defaults apply and `config_sha256` is the hash of their canonical JSON.

## Exit codes

0 pass, 1 an error finding, 2 usage, unreadable input or bad configuration, 3 not measured.

When the sizes differ only `tool-report.json` is written, since no measure exists.

## Schemas

`schemas/c4-capture-diff.v1.schema.json`, `schemas/c4-capture.v1.schema.json` and
`schemas/c5-tool-report.v1.schema.json` are local copies that the maintainer replaces with the
originals and whose SHA-256 the maintainer records. Every capture also writes `NAME.c4.json`
(`capture.v1`) next to its sidecar.
