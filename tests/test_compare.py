"""Tests for the PNG codec, the compare command and the C4/C5 records."""

from __future__ import annotations

import hashlib
import json
import os
import re
import runpy
import struct
import subprocess
import sys
import zlib
from collections.abc import Callable
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from ue_capture_toolset import adapter, cli, mcp
from ue_capture_toolset.core import compare as compare_mod
from ue_capture_toolset.core import png as png_mod
from ue_capture_toolset.core.c4 import (
    build_capture_record,
    c4_path_for,
    package_version,
    write_capture_record,
)
from ue_capture_toolset.core.compare import load_limits, measure, run_compare
from ue_capture_toolset.core.errors import CaptureError
from ue_capture_toolset.core.png import Image, decode_png, encode_png
from ue_capture_toolset.core.sidecar import Sidecar, write_sidecar

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "compare"
SIGNATURE = bytes.fromhex("89504e470d0a1a0a")


# ---------------------------------------------------------------- schema checking


def _type_ok(value: Any, name: str) -> bool:
    numeric = isinstance(value, int | float) and not isinstance(value, bool)
    checks = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "boolean": isinstance(value, bool),
        "null": value is None,
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": numeric,
    }
    return checks[name]


def validate(value: Any, schema: dict[str, Any], where: str = "$") -> None:
    """Tiny JSON Schema checker for the keywords the shipped schemas use."""
    if "type" in schema:
        kinds = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        assert any(_type_ok(value, k) for k in kinds), f"{where}: wrong type"
    if "const" in schema:
        assert value == schema["const"], f"{where}: const"
    if "enum" in schema:
        assert value in schema["enum"], f"{where}: enum"
    if isinstance(value, str):
        if "pattern" in schema:
            assert re.search(schema["pattern"], value), f"{where}: pattern"
        assert len(value) >= schema.get("minLength", 0), f"{where}: too short"
        assert len(value) <= schema.get("maxLength", 10**9), f"{where}: too long"
    if isinstance(value, int | float) and not isinstance(value, bool):
        assert value >= schema.get("minimum", value), f"{where}: below minimum"
        assert value <= schema.get("maximum", value), f"{where}: above maximum"
    if isinstance(value, dict):
        for key in schema.get("required", []):
            assert key in value, f"{where}: missing {key}"
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            assert set(value) <= set(props), f"{where}: extra keys {set(value) - set(props)}"
        for key, sub in props.items():
            if key in value:
                validate(value[key], sub, f"{where}.{key}")
    if isinstance(value, list):
        assert len(value) >= schema.get("minItems", 0), f"{where}: too few items"
        assert len(value) <= schema.get("maxItems", 10**9), f"{where}: too many items"
        for i, item in enumerate(value):
            if "items" in schema:
                validate(item, schema["items"], f"{where}[{i}]")


def schema(name: str) -> dict[str, Any]:
    loaded = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


# ---------------------------------------------------------------- image helpers


def base(x: int, y: int) -> tuple[int, int, int]:
    return (x % 100, y % 100, (x + y) % 100)


def rgb_png(w: int, h: int, fn: Callable[[int, int], tuple[int, int, int]]) -> bytes:
    data = bytearray()
    for y in range(h):
        for x in range(w):
            data.extend(fn(x, y))
    return encode_png(w, h, 3, bytes(data))


def bumped(
    delta: int, pred: Callable[[int, int], bool]
) -> Callable[[int, int], tuple[int, int, int]]:
    def fn(x: int, y: int) -> tuple[int, int, int]:
        r, g, b = base(x, y)
        return (r + delta, g + delta, b + delta) if pred(x, y) else (r, g, b)

    return fn


CASES: dict[str, tuple[int, int, int, Callable[[int, int], bool]]] = {
    "equal": (32, 32, 0, lambda x, y: False),
    "global_light": (32, 32, 13, lambda x, y: True),
    "only_percent": (100, 100, 100, lambda x, y: y == 0 and x % 3 == 0 and x <= 30),
    "only_region": (400, 200, 100, lambda x, y: x < 13 and y < 5),
    "only_mean": (100, 100, 1, lambda x, y: True),
    "eq_percent": (100, 100, 100, lambda x, y: y == 0 and x % 3 == 0 and x <= 27),
    "eq_region": (400, 200, 100, lambda x, y: x < 8 and y < 8),
    "eq_mean": (100, 100, 1, lambda x, y: x % 2 == 0),
}


def case_images(name: str) -> tuple[bytes, bytes]:
    w, h, delta, pred = CASES[name]
    return rgb_png(w, h, base), rgb_png(w, h, bumped(delta, pred))


def run_cli(tmp: Path, ref: bytes, cand: bytes, *extra: str) -> tuple[int, Path]:
    (tmp / "ref.png").write_bytes(ref)
    (tmp / "cand.png").write_bytes(cand)
    out = tmp / "out"
    code = cli.main(
        ["compare", str(tmp / "ref.png"), str(tmp / "cand.png"), "--out", str(out), *extra]
    )
    return code, out


def read(out: Path, name: str) -> Any:
    return json.loads((out / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- fixtures

EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))["cases"]


def test_fixture_folder_is_tests_fixtures_compare() -> None:
    assert FIXTURES.as_posix().endswith("tests/fixtures/compare")
    assert (FIXTURES / "expected.json").is_file()
    assert (ROOT / "tests/fixtures/compare/" / "expected.json").is_file()


def fixture_pair(name: str) -> tuple[bytes, bytes]:
    """Read the committed PNG pair; materialise it from the generator when absent."""
    folder = FIXTURES / name
    if not (folder / "ref.png").is_file() or not (folder / "cand.png").is_file():
        folder.mkdir(parents=True, exist_ok=True)
        ref, cand = case_images(name)
        (folder / "ref.png").write_bytes(ref)
        (folder / "cand.png").write_bytes(cand)
    return (folder / "ref.png").read_bytes(), (folder / "cand.png").read_bytes()


@pytest.mark.parametrize("name", sorted(CASES))
def test_committed_fixtures_equal_generator(name: str) -> None:
    assert fixture_pair(name) == case_images(name)


def test_expected_covers_every_case() -> None:
    assert set(EXPECTED) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_fixture_case_matches_expected(name: str, tmp_path: Path) -> None:
    expected = EXPECTED[name]
    code, out = run_cli(tmp_path, *fixture_pair(name))
    diff = read(out, "capture-diff.json")
    report = read(out, "tool-report.json")
    assert code == expected["exit_code"]
    assert diff["verdict"] == expected["verdict"] == report["verdict"]
    for key in compare_mod.MEASURES:
        assert diff["measures"][key]["value"] == expected[key]
    assert diff["measures"]["percent_over_tolerance"]["limit"] == 0.1
    assert diff["measures"]["largest_region_px"]["limit"] == 64
    assert diff["measures"]["largest_region_px"]["neighbours"] == 8
    assert diff["measures"]["mean_difference"]["limit"] == 0.5
    assert diff["tolerance"] == 8
    assert diff["excluded_zones"] == []
    failing = sorted(f["subject"] for f in report["findings"] if f["severity"] == "error")
    assert failing == expected["failing"]
    validate(diff, schema("c4-capture-diff.v1.schema.json"))
    validate(report, schema("c5-tool-report.v1.schema.json"))


def test_equal_images_pass_with_zero_measures(tmp_path: Path) -> None:
    code, out = run_cli(tmp_path, *case_images("equal"))
    diff = read(out, "capture-diff.json")
    assert code == 0
    assert diff["verdict"] == "pass"
    assert [diff["measures"][k]["value"] for k in compare_mod.MEASURES] == [0, 0, 0]


def test_global_light_change_fails_through_mean(tmp_path: Path) -> None:
    w, h = 32, 32
    ref = rgb_png(w, h, base)
    light = rgb_png(w, h, lambda x, y: tuple(v + 13 for v in base(x, y)))  # type: ignore[arg-type,return-value]
    code, out = run_cli(tmp_path, ref, light)
    diff = read(out, "capture-diff.json")
    assert code == 1
    assert diff["verdict"] == "fail"
    assert diff["measures"]["mean_difference"]["value"] == 13
    assert (
        diff["measures"]["mean_difference"]["value"] > diff["measures"]["mean_difference"]["limit"]
    )


def test_report_has_inputs_and_hashes(tmp_path: Path) -> None:
    ref, cand = case_images("global_light")
    when = datetime(2024, 5, 1, 12, 0, 0, tzinfo=timezone.utc)
    (tmp_path / "ref.png").write_bytes(ref)
    (tmp_path / "cand.png").write_bytes(cand)
    outcome = run_compare(
        tmp_path / "ref.png", tmp_path / "cand.png", tmp_path / "o", now=lambda: when
    )
    report = read(tmp_path / "o", "tool-report.json")
    assert report == outcome.report
    assert report["date"] == "2024-05-01T12:00:00+00:00"
    assert report["inputs"][0]["sha256"] == hashlib.sha256(ref).hexdigest()
    assert report["inputs"][1]["sha256"] == hashlib.sha256(cand).hexdigest()
    diff = read(tmp_path / "o", "capture-diff.json")
    assert diff["reference"] == report["inputs"][0]["sha256"]
    assert report["tool_version"] == package_version()
    assert len(report["summary"]) <= 200


# ---------------------------------------------------------------- alpha and diff image


def test_non_opaque_alpha_is_ignored_and_reported(tmp_path: Path) -> None:
    w, h = 10, 10
    px = [base(x, y) for y in range(h) for x in range(w)]
    opaque = b"".join(bytes((*p, 255)) for p in px)
    translucent = b"".join(bytes((*p, 128)) for p in px)
    changed = b"".join(bytes((p[0] + 20, p[1], p[2], 10)) for p in px)
    code, out = run_cli(tmp_path, encode_png(w, h, 4, opaque), encode_png(w, h, 4, translucent))
    diff = read(out, "capture-diff.json")
    assert code == 0
    assert diff["alpha_opaque"] is False
    assert diff["alpha_ignored"] is True
    assert [diff["measures"][k]["value"] for k in compare_mod.MEASURES] == [0, 0, 0]
    rgb = b"".join(bytes(p) for p in px)
    rgb_diff = measure(
        decode_png(encode_png(w, h, 3, rgb)), decode_png(encode_png(w, h, 4, changed)), 8
    )
    rgba_diff = measure(
        decode_png(encode_png(w, h, 4, opaque)), decode_png(encode_png(w, h, 4, changed)), 8
    )
    assert rgb_diff.percent == rgba_diff.percent == 100
    assert rgb_diff.mean == rgba_diff.mean == 20
    validate(diff, schema("c4-capture-diff.v1.schema.json"))


def test_opaque_images_report_alpha_opaque(tmp_path: Path) -> None:
    _, out = run_cli(tmp_path, *case_images("equal"))
    diff = read(out, "capture-diff.json")
    assert diff["alpha_opaque"] is True
    assert diff["alpha_ignored"] is False


def test_diff_image_marks_pixels_over_tolerance(tmp_path: Path) -> None:
    _, out = run_cli(tmp_path, *case_images("only_percent"))
    image = decode_png((out / "diff.png").read_bytes())
    assert (image.width, image.height, image.channels) == (100, 100, 3)
    red = bytes([255, 0, 0])
    black = bytes(3)
    for x in range(100):
        assert image.data[3 * x : 3 * x + 3] == (red if x % 3 == 0 and x <= 30 else black)
    assert image.data[3 * 100 : 3 * 100 + 3] == black


# ---------------------------------------------------------------- errors and exit codes


def test_different_sizes_fail_with_exit_1(tmp_path: Path) -> None:
    small = rgb_png(4, 4, base)
    large = rgb_png(5, 4, base)
    code, out = run_cli(tmp_path, small, large)
    report = read(out, "tool-report.json")
    assert code == 1
    assert report["verdict"] == "fail"
    assert report["findings"][0]["rule"] == "size-mismatch"
    assert report["findings"][0]["severity"] == "error"
    assert not (out / "capture-diff.json").exists()
    validate(report, schema("c5-tool-report.v1.schema.json"))


def test_different_sizes_remove_an_earlier_diff(tmp_path: Path) -> None:
    small = rgb_png(4, 4, base)
    code, out = run_cli(tmp_path, small, small)
    assert code == 0
    assert (out / "capture-diff.json").exists()
    code, out = run_cli(tmp_path, small, rgb_png(5, 4, base))
    assert code == 1
    assert not (out / "capture-diff.json").exists()
    assert not (out / "diff.png").exists()


def test_different_sizes_never_remove_an_input(tmp_path: Path) -> None:
    (tmp_path / "ref.png").write_bytes(rgb_png(4, 4, base))
    (tmp_path / "diff.png").write_bytes(rgb_png(5, 4, base))
    outcome = run_compare(tmp_path / "ref.png", tmp_path / "diff.png", tmp_path)
    assert outcome.verdict == "fail"
    assert (tmp_path / "diff.png").exists()


@pytest.mark.parametrize(
    ("name", "digest"),
    [
        (
            "c4-capture-diff.v1.schema.json",
            "a292dc610bcfce3a9afbd44ac595b838fad72adb1785b44d687a7aaa09f7163b",
        ),
        (
            "c4-capture.v1.schema.json",
            "4fa5f454b7b32e9f02d1581c01241b1b8435d3e9632bb4f5b515bd185c7de94d",
        ),
        (
            "c5-tool-report.v1.schema.json",
            "f02112787ac614e62a795cd60e159a6399c6a4866e74eb1d4458455fc00cd3a2",
        ),
    ],
)
def test_contract_schemas_are_the_shared_originals(name: str, digest: str) -> None:
    text = (ROOT / "schemas" / name).read_text(encoding="utf-8")
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == digest


def test_unreadable_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = run_cli(tmp_path, b"not a png", rgb_png(2, 2, base))
    assert code == 2
    assert "error: invalid_png" in capsys.readouterr().err


def test_missing_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(
        ["compare", str(tmp_path / "a.png"), str(tmp_path / "b.png"), "--out", str(tmp_path)]
    )
    assert code == 2
    assert "io_error" in capsys.readouterr().err


def test_sixteen_bit_png_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    deep = raw_png(1, 1, 16, 2, raw=bytes(7))
    code, _ = run_cli(tmp_path, deep, deep)
    assert code == 2
    assert "unsupported_png" in capsys.readouterr().err


def test_usage_error_exits_2() -> None:
    with pytest.raises(SystemExit) as info:
        cli.main(["compare", "only-one.png"])
    assert info.value.code == 2


def test_output_folder_error_exits_2(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    ref, cand = case_images("equal")
    (tmp_path / "r.png").write_bytes(ref)
    (tmp_path / "c.png").write_bytes(cand)
    with pytest.raises(CaptureError) as info:
        run_compare(tmp_path / "r.png", tmp_path / "c.png", blocker / "sub")
    assert info.value.code == "io_error"


def test_write_error_is_typed(tmp_path: Path) -> None:
    ref, cand = case_images("equal")
    (tmp_path / "r.png").write_bytes(ref)
    (tmp_path / "c.png").write_bytes(cand)
    out = tmp_path / "out"
    (out / "diff.png").mkdir(parents=True)
    with pytest.raises(CaptureError) as info:
        run_compare(tmp_path / "r.png", tmp_path / "c.png", out)
    assert info.value.code == "io_error"


def test_oversized_input_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ref, cand = case_images("equal")
    (tmp_path / "r.png").write_bytes(ref)
    (tmp_path / "c.png").write_bytes(cand)
    monkeypatch.setattr(png_mod, "MAX_FILE_BYTES", 10)
    with pytest.raises(CaptureError) as info:
        run_compare(tmp_path / "r.png", tmp_path / "c.png", tmp_path / "o")
    assert info.value.code == "file_too_large"


def test_exit_code_table() -> None:
    assert compare_mod.EXIT_CODES == {"pass": 0, "advisory": 0, "fail": 1, "not_measured": 3}


# ---------------------------------------------------------------- limits file


def test_defaults_without_limits_file() -> None:
    limits, digest = load_limits(None)
    assert limits.tolerance == 8
    assert limits.limits == {
        "percent_over_tolerance": Fraction("0.1"),
        "largest_region_px": Fraction(64),
        "mean_difference": Fraction("0.5"),
    }
    assert re.fullmatch("[0-9a-f]{64}", digest)


def test_limits_file_overrides_and_is_hashed(tmp_path: Path) -> None:
    raw = b'{"tolerance": 20, "percent_over_tolerance": 0, "largest_region_px": 0, "mean_difference": 20}'
    path = tmp_path / "limits.json"
    path.write_bytes(raw)
    ref, cand = case_images("global_light")
    code, out = run_cli(tmp_path, ref, cand, "--limits", str(path))
    report = read(out, "tool-report.json")
    assert code == 0
    assert report["config_sha256"] == hashlib.sha256(raw).hexdigest()
    assert read(out, "capture-diff.json")["tolerance"] == 20


def test_missing_limit_is_no_limit_and_fails(tmp_path: Path) -> None:
    path = tmp_path / "limits.json"
    path.write_text('{"tolerance": 8, "mean_difference": 0.5}', encoding="utf-8")
    code, out = run_cli(tmp_path, *case_images("equal"), "--limits", str(path))
    report = read(out, "tool-report.json")
    rules = sorted(f["rule"] for f in report["findings"] if f["severity"] == "error")
    assert code == 1
    assert rules == ["no-limit", "no-limit"]
    assert all(f["limit"] is None for f in report["findings"] if f["rule"] == "no-limit")
    validate(report, schema("c5-tool-report.v1.schema.json"))
    validate(read(out, "capture-diff.json"), schema("c4-capture-diff.v1.schema.json"))


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"bogus": 1}',
        '{"tolerance": 300}',
        '{"tolerance": true}',
        '{"largest_region_px": 1.5}',
        '{"mean_difference": -1}',
        '{"mean_difference": "abc"}',
        '{"percent_over_tolerance": "1/0"}',
        '{"mean_difference": null}',
    ],
)
def test_invalid_limits_files(text: str, tmp_path: Path) -> None:
    path = tmp_path / "limits.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(CaptureError) as info:
        load_limits(path)
    assert info.value.code == "invalid_limits"


def test_limits_file_not_utf8_and_missing_and_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "limits.json"
    path.write_bytes(bytes([255, 254]))
    with pytest.raises(CaptureError) as info:
        load_limits(path)
    assert info.value.code == "invalid_limits"
    with pytest.raises(CaptureError) as missing:
        load_limits(tmp_path / "nope.json")
    assert missing.value.code == "io_error"
    path.write_text('{"tolerance": 8}', encoding="utf-8")
    monkeypatch.setattr(compare_mod, "MAX_LIMITS_BYTES", 5)
    with pytest.raises(CaptureError) as big:
        load_limits(path)
    assert big.value.code == "file_too_large"


# ---------------------------------------------------------------- measures


def solid(w: int, h: int, value: tuple[int, int, int]) -> Image:
    return Image(w, h, 3, bytes(value) * (w * h))


def test_tolerance_boundary_is_inclusive() -> None:
    ref = Image(2, 1, 3, bytes(6))
    cand = Image(2, 1, 3, bytes([8, 0, 0, 9, 0, 0]))
    result = measure(ref, cand, 8)
    assert result.mask == bytes([0, 1])
    assert result.percent == 50


def test_diff_is_largest_channel_difference() -> None:
    ref = Image(1, 1, 3, bytes([10, 10, 10]))
    cand = Image(1, 1, 3, bytes([10, 30, 5]))
    assert measure(ref, cand, 0).mean == 20


def test_diagonal_pixels_form_one_region() -> None:
    w = 5
    data = bytearray(w * w * 3)
    for i in range(3):
        data[(i * w + i) * 3] = 200
    result = measure(solid(w, w, (0, 0, 0)), Image(w, w, 3, bytes(data)), 8)
    assert result.region == 3


def test_separate_regions_take_the_largest() -> None:
    data = bytearray(6 * 6 * 3)
    for x, y in [(0, 0), (1, 0), (4, 4), (4, 5), (5, 5)]:
        data[(y * 6 + x) * 3] = 200
    assert measure(solid(6, 6, (0, 0, 0)), Image(6, 6, 3, bytes(data)), 8).region == 3


def test_percent_rounds_half_up() -> None:
    ref = solid(160, 100, (0, 0, 0))
    data = bytearray(160 * 100 * 3)
    data[0] = 100
    result = measure(ref, Image(160, 100, 3, bytes(data)), 8)
    assert result.percent == Fraction(63, 10000)


def test_gray_and_gray_alpha_compare_like_rgb() -> None:
    gray = Image(2, 1, 1, bytes([10, 50]))
    rgb = Image(2, 1, 3, bytes([10, 10, 10, 50, 50, 50]))
    gray_alpha = Image(2, 1, 2, bytes([10, 255, 50, 0]))
    assert measure(gray, rgb, 0).mean == 0
    alpha = measure(gray_alpha, rgb, 0)
    assert alpha.mean == 0
    assert alpha.alpha_opaque is False


def test_measure_rejects_size_mismatch() -> None:
    with pytest.raises(CaptureError) as info:
        measure(solid(1, 1, (0, 0, 0)), solid(2, 1, (0, 0, 0)), 8)
    assert info.value.code == "size_mismatch"


# ---------------------------------------------------------------- PNG codec


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def raw_png(
    w: int,
    h: int,
    depth: int,
    color: int,
    interlace: int = 0,
    method: int = 0,
    raw: bytes = b"",
) -> bytes:
    header = struct.pack(">IIBBBBB", w, h, depth, color, method, 0, interlace)
    return (
        SIGNATURE
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


@pytest.mark.parametrize("channels", [1, 2, 3, 4])
@pytest.mark.parametrize("filter_type", [0, 1, 2, 3, 4])
def test_png_round_trip(channels: int, filter_type: int) -> None:
    w, h = 5, 4
    data = bytes((i * 37 + 11) % 256 for i in range(w * h * channels))
    image = decode_png(encode_png(w, h, channels, data, filter_type))
    assert image == Image(w, h, channels, data)


def test_to_rgba_per_channel_count() -> None:
    assert Image(1, 1, 1, bytes([7])).to_rgba() == bytes([7, 7, 7, 255])
    assert Image(1, 1, 2, bytes([7, 9])).to_rgba() == bytes([7, 7, 7, 9])
    assert Image(1, 1, 3, bytes([1, 2, 3])).to_rgba() == bytes([1, 2, 3, 255])
    assert Image(1, 1, 4, bytes([1, 2, 3, 4])).to_rgba() == bytes([1, 2, 3, 4])


def test_unknown_chunks_are_ignored() -> None:
    good = encode_png(1, 1, 1, bytes([5]))
    extra = chunk(b"tEXt", bytes([97, 0, 98]))
    assert decode_png(good[:33] + extra + good[33:]).data == bytes([5])


def damaged() -> list[tuple[bytes, str]]:
    good = encode_png(2, 2, 1, bytes(4))
    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return [
        (b"not a png", "invalid_png"),
        (SIGNATURE, "invalid_png"),
        (good[:-1] + bytes([good[-1] ^ 1]), "invalid_png"),
        (good[:20], "invalid_png"),
        (good[:-3], "invalid_png"),
        (SIGNATURE + chunk(b"IDAT", b"x"), "invalid_png"),
        (SIGNATURE + chunk(b"IHDR", header) * 2, "invalid_png"),
        (SIGNATURE + chunk(b"IHDR", b"x"), "invalid_png"),
        (SIGNATURE + chunk(b"IHDR", header) + chunk(b"IEND", b""), "invalid_png"),
        (raw_png(0, 1, 8, 0, raw=b""), "invalid_png"),
        (raw_png(40000, 1, 8, 0, raw=b""), "invalid_png"),
        (raw_png(30000, 30000, 8, 0, raw=b""), "invalid_png"),
        (raw_png(1, 1, 8, 0, method=1, raw=bytes(2)), "invalid_png"),
        (raw_png(1, 1, 8, 0, raw=bytes(5)), "invalid_png"),
        (raw_png(1, 1, 8, 0, raw=bytes(1)), "invalid_png"),
        (raw_png(1, 1, 8, 0, raw=bytes([9, 0])), "invalid_png"),
        (SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", b"garbage"), "invalid_png"),
        (raw_png(1, 1, 16, 0, raw=bytes(3)), "unsupported_png"),
        (raw_png(1, 1, 8, 3, raw=bytes(2)), "unsupported_png"),
        (raw_png(1, 1, 8, 0, interlace=1, raw=bytes(2)), "unsupported_png"),
    ]


@pytest.mark.parametrize(("data", "code"), damaged())
def test_decode_rejects(data: bytes, code: str) -> None:
    with pytest.raises(CaptureError) as info:
        decode_png(data)
    assert info.value.code == code


def test_decode_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(png_mod, "MAX_FILE_BYTES", 10)
    with pytest.raises(CaptureError) as info:
        decode_png(bytes(11))
    assert info.value.code == "invalid_png"


@pytest.mark.parametrize(
    ("args", "data"),
    [
        ((1, 1, 5), bytes(5)),
        (
            (
                1,
                1,
                1,
            ),
            bytes(2),
        ),
        ((0, 1, 1), b""),
    ],
)
def test_encode_rejects_bad_arguments(args: tuple[int, ...], data: bytes) -> None:
    with pytest.raises(CaptureError):
        encode_png(args[0], args[1], args[2], data)


def test_encode_rejects_bad_filter() -> None:
    with pytest.raises(CaptureError):
        encode_png(1, 1, 1, bytes(1), 7)


# ---------------------------------------------------------------- C4 capture record


def make_sidecar(**changes: Any) -> Sidecar:
    fields: dict[str, Any] = {
        "image": "Captures/2024-05-01/a.png",
        "label": "a",
        "map": "/Game/Maps/Demo",
        "camera": "viewport",
        "location": (1.0, 2.0, 3.5),
        "rotation": (0.0, 90.0, 0.0),
        "resolution": (1920, 1080),
        "quality": {},
        "git_commit": None,
        "captured_at": "2024-05-01T12:00:00",
    }
    fields.update(changes)
    return Sidecar(**fields)


def test_capture_record_is_valid_capture_v1(tmp_path: Path) -> None:
    image = tmp_path / "Captures" / "day" / "a.png"
    sidecar = make_sidecar()
    sidecar_file = image.with_suffix(".json")
    write_sidecar(sidecar_file, sidecar)
    before = sidecar_file.read_bytes()
    target = write_capture_record(image, sidecar)
    assert target.name == "a.c4.json"
    assert target == c4_path_for(image)
    record = json.loads(target.read_text(encoding="utf-8"))
    validate(record, schema("c4-capture.v1.schema.json"))
    assert record["position"] == [1.0, 2.0, 3.5]
    assert record["resolution"] == {"width": 1920, "height": 1080}
    assert sidecar_file.read_bytes() == before


def test_capture_record_truncates_and_fills_names() -> None:
    record = build_capture_record(make_sidecar(map="m" * 300, camera=""), version="v" * 90)
    assert len(record["scene"]) == 200
    assert record["camera"] == "unknown"
    assert len(record["version"]) == 60
    validate(record, schema("c4-capture.v1.schema.json"))
    assert build_capture_record(make_sidecar(map=""))["scene"] == "unknown"


def test_list_captures_ignores_c4_records(tmp_path: Path) -> None:
    image = tmp_path / "Captures" / "day" / "a.png"
    sidecar = make_sidecar()
    write_sidecar(image.with_suffix(".json"), sidecar)
    write_capture_record(image, sidecar)
    listed = adapter.list_captures(None, tmp_path)
    assert len(listed.captures) == 1
    assert listed.skipped == 0


# ---------------------------------------------------------------- MCP and process level


def test_compare_command_returns_only_the_command() -> None:
    result = json.loads(mcp.compare_command(None, "a b.png", "b.png", "out"))
    assert next(iter(result)) == "summary"
    assert result["command"] == "python -m ue_capture_toolset compare --out out -- 'a b.png' b.png"
    with_limits = json.loads(mcp.compare_command(None, "a.png", "b.png", "out", "lim.json"))
    assert "--limits lim.json" in with_limits["command"]
    assert with_limits["argv"][-3:] == ["--", "a.png", "b.png"]


@pytest.mark.parametrize("bad", ["", "   ", "x\ny", "z" * 2000])
def test_compare_command_rejects_bad_paths(bad: str) -> None:
    result = json.loads(mcp.compare_command(None, bad, "b.png", "out"))
    assert result["error"]["code"] == "invalid_path"
    assert result["summary"].startswith("error:")


def test_command_runs_as_separate_process(tmp_path: Path) -> None:
    ref, cand = case_images("equal")
    (tmp_path / "r.png").write_bytes(ref)
    (tmp_path / "c.png").write_bytes(cand)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "ue_capture_toolset",
            "compare",
            str(tmp_path / "r.png"),
            str(tmp_path / "c.png"),
            "--out",
            str(tmp_path / "out"),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert done.returncode == 0
    assert "compare pass" in done.stdout
    assert (tmp_path / "out" / "diff.png").is_file()
    assert "unreal" not in sys.modules
    failed = subprocess.run(
        [
            sys.executable,
            "-m",
            "ue_capture_toolset",
            "compare",
            "missing.png",
            "missing.png",
            "--out",
            str(tmp_path / "o2"),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert failed.returncode == 2


def test_module_entry_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ref, cand = case_images("equal")
    (tmp_path / "r.png").write_bytes(ref)
    (tmp_path / "c.png").write_bytes(cand)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ue_capture_toolset",
            "compare",
            str(tmp_path / "r.png"),
            str(tmp_path / "c.png"),
            "--out",
            str(tmp_path / "out"),
        ],
    )
    with pytest.raises(SystemExit) as info:
        runpy.run_module("ue_capture_toolset", run_name="__main__")
    assert info.value.code == 0


def test_cli_prints_findings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = run_cli(tmp_path, *case_images("only_mean"))
    shown = capsys.readouterr().out
    assert code == 1
    assert "compare fail" in shown
    assert "[error] mean_difference" in shown
