from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.serving_report import cost_inputs, latency_markdown, load_runs, main, reliability


def _level(c: int, p50_ms: float, rps: float, errors: float = 0.0) -> dict:
    m = lambda v: {"mean": v, "sd": 0.0}  # noqa: E731
    return {
        "concurrency": c,
        "p50_ms": m(p50_ms),
        "p99_ms": m(2 * p50_ms),
        "requests_per_s": m(rps),
        "tokens_per_s": m(10.0),
        "errors": m(errors),
    }


def _write(d: Path, label: str, catalog: int, levels: list[dict]) -> None:
    report = {
        "label": label,
        "catalog": catalog,
        "gpu": "Tesla T4",
        "vllm": "0.30.0",
        "levels": levels,
    }
    (d / f"serve-bench-{label}.json").write_text(json.dumps(report))


def test_runs_in_display_order_and_table(tmp_path: Path) -> None:
    _write(tmp_path, "f4-qwen3b-sft-gptq-c16", 16, [_level(1, 1600, 0.25)])
    _write(
        tmp_path, "f6-qwen3b-sft-c16", 16, [_level(1, 4100, 0.085), _level(32, 193000, 0.143, 1)]
    )
    runs = load_runs(tmp_path)
    assert [n for n, _ in runs] == ["Prefix caching on (F6)", "GPTQ, merged (F4)"]
    md = latency_markdown(runs)
    assert "| Prefix caching on (F6) | 16 | 4.1 / 0.085 | 193 / 0.143 | 1.0 |" in md
    assert "| GPTQ, merged (F4) | 16 | 1.6 / 0.250 |  | 0.0 |" in md  # no c=32 level: blank cell


def test_cost_is_inverse_throughput(tmp_path: Path) -> None:
    _write(tmp_path, "f6-qwen3b-sft-c16", 16, [_level(1, 4100, 0.08)])
    (row,) = cost_inputs(load_runs(tmp_path))
    assert row["levels"][0]["gpu_seconds_per_request"] == 12.5


def test_reliability_bins_and_ece() -> None:
    rel = reliability([0.05, 0.05, 0.95, 0.95, 1.0], [False, True, True, True, True])
    assert [b["bin"] for b in rel["bins"]] == [0, 9]  # 1.0 lands in the top bin
    low, high = rel["bins"]
    assert low == {"bin": 0, "n": 2, "confidence": 0.05, "right": 0.5}
    assert high["n"] == 3 and high["right"] == 1.0
    # ECE = 2/5 * |0.05 - 0.5| + 3/5 * |0.9667 - 1.0|
    assert rel["ece"] == pytest.approx(2 / 5 * 0.45 + 3 / 5 * (1 - 2.9 / 3), abs=1e-4)


def test_main_without_reports_is_a_no_op(tmp_path: Path) -> None:
    assert main(["--results-dir", str(tmp_path)]) == 0
    assert not (tmp_path / "serving-cost-inputs.json").exists()
