"""figures.py pairs forced and free numbers per epoch and orders the escalation curve."""

from __future__ import annotations

import json
from pathlib import Path

from src.figures import BUCKETS, divergence_points, escalation_points, taxonomy_rows


def _free(label, catalog, mean, threshold=None, rate=0.0, complete=True):
    row = {
        "label": label,
        "catalog": catalog,
        "threshold": threshold,
        "escalation_rate": rate,
        "complete": complete,
    }
    if complete:
        row["task_success"] = {"mean": mean, "ci95_low": mean - 0.01, "ci95_high": mean + 0.01}
    return row


def _write(d: Path, name: str, obj) -> None:
    (d / name).write_text(json.dumps(obj))


def _results(tmp_path: Path) -> Path:
    for c in (16, 40, 80):
        _write(tmp_path, f"forced-c{c}.json", {"labels": {"qwen15b-sft": {"step_agreement": 0.7}}})
    _write(
        tmp_path,
        "compare-grpo-vs-sft.json",
        [
            {
                "catalog": 80,
                "base": "qwen3b-sft",
                "new": "qwen3b-grpo-mlx",
                "rates": {"step_agreement": {"base": 0.57, "new": 0.56}},
            },
        ],
    )
    _write(
        tmp_path,
        "free_summary.json",
        [
            _free("qwen15b-sft", 80, 0.03),
            _free("qwen3b-sft", 16, 0.0, complete=False),  # still filling: left out
        ],
    )
    _write(
        tmp_path,
        "free-nemotron35_summary.json",
        [
            _free("qwen3b-nemotron35-sft", 80, 0.017),
            _free("qwen3b-nemotron35-grpo", 80, 0.010),
            _free("qwen3b-nemotron35-sft", 80, 0.27, threshold=0.7, rate=0.38),
            _free("qwen3b-nemotron35-sft", 80, 0.10, threshold=0.5, rate=0.13),
        ],
    )
    _write(
        tmp_path,
        "baseline-nemotron35-c80_summary.json",
        {"task_success": {"mean": 0.6, "ci95_low": 0.56, "ci95_high": 0.64}},
    )
    return tmp_path


def test_divergence_points_pair_each_free_cell_with_its_forced_label(tmp_path):
    pts = divergence_points(_results(tmp_path))
    assert [(p["size"], p["catalog"], p["x"]) for p in pts["epoch1"]] == [("qwen15b", 80, 0.7)]
    e2 = {p["method"]: p for p in pts["epoch2"]}
    assert set(e2) == {"sft", "grpo"}  # Stage D rows are not divergence points
    assert e2["grpo"]["x"] == 0.56 and e2["sft"]["x"] == 0.57


def test_escalation_runs_from_student_only_to_teacher_only(tmp_path):
    pts = escalation_points(_results(tmp_path))
    assert [p["name"] for p in pts] == ["student only", "0.50", "0.70", "teacher only"]
    assert pts[-1]["x"] == 1.0 and pts[-1]["y"] == 0.6


def test_taxonomy_rows_take_the_sft_side_in_size_then_catalog_order(tmp_path):
    rates = {b: {"base": 0.1, "new": 0.9} for b in BUCKETS}
    _write(
        tmp_path,
        "compare-grpo-vs-sft.json",
        [
            {"catalog": 16, "base": "qwen3b-sft", "new": "qwen3b-grpo-mlx", "rates": rates},
            {"catalog": 80, "base": "qwen05b-sft", "new": "qwen05b-grpo-mlx", "rates": rates},
            {"catalog": 16, "base": "qwen05b-sft", "new": "qwen05b-grpo-mlx", "rates": rates},
        ],
    )
    rows = taxonomy_rows(tmp_path)
    assert [(r["size"], r["catalog"]) for r in rows] == [
        ("qwen05b", 16),
        ("qwen05b", 80),
        ("qwen3b", 16),
    ]
    assert all(r[b] == 0.1 for r in rows for b in BUCKETS)
