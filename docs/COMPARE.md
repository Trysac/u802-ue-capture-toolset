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

## Before capturing

Hold the scene still, or two captures of the same scene will differ. These console variables made
equal captures pass and a 5 % light change fail, with the default limits, on UE 5.8.4:

```text
r.VolumetricCloud 0
r.EyeAdaptationQuality 0
r.AntiAliasingMethod 0
r.Tonemapper.GrainQuantization 0
r.FilmGrain 0
```

Measured on 2027-01-01 with 1920x1080 editor viewport captures of the engine map `Template_Default`
(`evidence/compare/m5-2027-01-01.json`). "Light +5 %" multiplies the intensity of every light by 1.05.

| Scene | Pair | Result | Percent | Largest region | Mean |
|---|---|---|---|---|---|
| As opened (moving clouds) | equal | fail | 14.7785 | 49939 | 4.6269 |
| Clouds off | equal | fail | 0.2772 | 28 | 1.2210 |
| Clouds off | light +5 % | fail | 0.3509 | 1624 | 1.2838 |
| Clouds and automatic exposure off | equal | fail | 0.1448 | 64 | 0.7046 |
| All five variables | equal | pass | 0.0 | 0 | 0.2708 |
| All five variables | light +5 % | fail | 0.0 | 0 | 4.3090 |
| All five variables | light restored | pass | 0.0 | 0 | 0.2708 |

- Automatic exposure hides a light change: with it on, the mean barely moves (1.2210 to 1.2838).
- Only the mean difference detects the small global light change; no pixel exceeds the tolerance.
- Which of the last three variables is needed was not isolated.
- Editor viewport captures include editor icons and the axis gizmo.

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
`schemas/c5-tool-report.v1.schema.json` are exact copies of the shared contracts. SHA-256 with LF line
endings: `a292dc610bcfce3a9afbd44ac595b838fad72adb1785b44d687a7aaa09f7163b` (capture diff),
`4fa5f454b7b32e9f02d1581c01241b1b8435d3e9632bb4f5b515bd185c7de94d` (capture) and
`f02112787ac614e62a795cd60e159a6399c6a4866e74eb1d4458455fc00cd3a2` (tool report). Every capture also writes `NAME.c4.json`
(`capture.v1`) next to its sidecar.
