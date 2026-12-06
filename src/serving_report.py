"""Stage F report (plan F-7): serving table, cost-model inputs, calibration plot.

Reads what the Kaggle serve-bench runs and `make score-f` already wrote; runs
nothing on a GPU.

  latency     results/serve-bench-<label>.json (F2-F6), one row per run with
              p50 / p99 / TTFT p50 / req/s at each concurrency level
  cost        GPU-seconds per request = 1 / req/s on the one T4 that served it.
              The plan's cost model is "GPU seconds x rate + frontier tokens x
              price"; no rate is chosen yet, so this writes the GPU-seconds only.
  calibration the F3 question: does guided decoding change what the step
              confidence means? A reliability diagram (confidence bin vs the
              share of steps that were right) for guided and unguided 3B c80,
              plus ECE, from the same inputs escalation_sim uses.

    python src/serving_report.py                # tables + cost JSON
    python src/serving_report.py --calibration  # also the plot (loads a tokenizer)

Accuracy deltas with intervals come from compare.py (paired bootstrap), e.g.
`python src/compare.py --catalog 80 --base qwen3b-sft --new qwen3b-sft-gptq`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Display order and names for the F2-F6 runs kaggle_serve_bench.ipynb makes.
RUNS = [
    ("f6-qwen3b-sft-c16", "Prefix caching on (F6)"),
    ("f6-qwen3b-sft-c40", "Prefix caching on (F6)"),
    ("f6-qwen3b-sft-c80", "Prefix caching on (F6)"),
    ("f5-qwen3b-sft-noprefix-c16", "Prefix caching off (F5)"),
    ("f5-qwen3b-sft-noprefix-c40", "Prefix caching off (F5)"),
    ("f5-qwen3b-sft-noprefix-c80", "Prefix caching off (F5)"),
    ("f2-qwen3b-3lora-single-c16", "3 adapters loaded, one used (F2)"),
    ("f2-qwen3b-3lora-mix-c16", "3 adapters, round-robin (F2)"),
    ("f3-qwen3b-sft-guided-c16", "Guided (F3)"),
    ("f3-qwen3b-sft-guided-c80", "Guided (F3)"),
    ("f4-qwen3b-sft-gptq-c16", "GPTQ, merged (F4)"),
    ("f4-qwen15b-sft-c16", "1.5B + LoRA, fp16 (F4, memory-matched)"),
]

# Guided vs unguided 3B c80, the pair `make score-f` scores with log-probs.
CALIBRATION = {
    "unguided": ("completions-qwen3b-sft-c80-logprobs.jsonl", "forced-qwen3b-sft-lp-c80.jsonl"),
    "guided": ("completions-qwen3b-sft-guided-c80.jsonl", "forced-qwen3b-sft-guided-c80.jsonl"),
}
N_BINS = 10


def load_runs(results_dir: Path) -> list[tuple[str, dict[str, Any]]]:
    """(display name, report) for each RUNS entry on disk, in RUNS order."""
    out = []
    for label, name in RUNS:
        path = results_dir / f"serve-bench-{label}.json"
        if path.exists():
            out.append((name, json.loads(path.read_text())))
    return out


def _m(level: Mapping[str, Any], key: str) -> float:
    return float(level[key]["mean"])


def latency_markdown(runs: Sequence[tuple[str, Mapping[str, Any]]]) -> str:
    levels = sorted({lv["concurrency"] for _, r in runs for lv in r["levels"]})
    head = " | ".join(f"c={c}" for c in levels)
    lines = [
        "p50 seconds / requests per second, mean of the repeats",
        "",
        f"| Run | Catalog | {head} | Errors / repeat |",
        "|---|---:|" + "---:|" * len(levels) + "---:|",
    ]
    for name, r in runs:
        by = {lv["concurrency"]: lv for lv in r["levels"]}
        cells = []
        for c in levels:
            lv = by.get(c)
            if lv is None:
                cells.append("")
                continue
            p50 = _m(lv, "p50_ms") / 1000
            p50_s = f"{p50:.1f}" if p50 < 100 else f"{p50:.0f}"
            cells.append(f"{p50_s} / {_m(lv, 'requests_per_s'):.3f}")
        errors = sum(_m(lv, "errors") for lv in r["levels"])
        lines.append(f"| {name} | {r['catalog']} | {' | '.join(cells)} | {errors:.1f} |")
    return "\n".join(lines)


def cost_inputs(runs: Sequence[tuple[str, Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """GPU-seconds per request at each concurrency (one T4 per server)."""
    out = []
    for name, r in runs:
        out.append(
            {
                "label": r["label"],
                "name": name,
                "catalog": r["catalog"],
                "gpu": r.get("gpu"),
                "vllm": r.get("vllm"),
                "levels": [
                    {
                        "concurrency": lv["concurrency"],
                        "gpu_seconds_per_request": round(1 / _m(lv, "requests_per_s"), 2),
                        "p99_s": round(_m(lv, "p99_ms") / 1000, 1),
                        "tokens_per_s": _m(lv, "tokens_per_s"),
                    }
                    for lv in r["levels"]
                ],
            }
        )
    return out


def reliability(
    conf: Sequence[float], right: Sequence[bool], n_bins: int = N_BINS
) -> dict[str, Any]:
    """Equal-width bins over [0, 1]: count, mean confidence, share right; ECE is
    the count-weighted |confidence - share right|."""
    bins: list[list[int]] = [[] for _ in range(n_bins)]
    for i, c in enumerate(conf):
        bins[min(int(c * n_bins), n_bins - 1)].append(i)
    rows, ece, n = [], 0.0, len(conf)
    for b, idx in enumerate(bins):
        if not idx:
            continue
        mc = sum(conf[i] for i in idx) / len(idx)
        acc = sum(right[i] for i in idx) / len(idx)
        ece += len(idx) / n * abs(mc - acc)
        rows.append({"bin": b, "n": len(idx), "confidence": round(mc, 4), "right": round(acc, 4)})
    return {"n_steps": n, "ece": round(ece, 4), "bins": rows}


def calibration(results_dir: Path, base_model: str) -> dict[str, Any]:
    """Step-signal reliability for each CALIBRATION entry. Unparsed steps (no
    confidence) are left out and counted, as in escalation_sim."""
    from transformers import AutoTokenizer

    from src.escalation_sim import load_confidences, signal, step_right
    from src.logprobs import TOOL_CALL_TOKEN, hf_decoder
    from src.taxonomy import forced_rows

    tok = AutoTokenizer.from_pretrained(base_model)
    call_id = tok.convert_tokens_to_ids(TOOL_CALL_TOKEN)
    out = {}
    for name, (comp, res) in CALIBRATION.items():
        confs = load_confidences(results_dir / comp, hf_decoder(tok), call_id, limit=None)
        rows = {r["step_id"]: r for r in forced_rows(results_dir / res)}
        ids = sorted(set(confs) & set(rows))
        measured = [
            (s, step_right(rows[i])) for i in ids if (s := signal(confs[i], "step")) is not None
        ]
        rel = reliability([s for s, _ in measured], [r for _, r in measured])
        rel["unmeasured_steps"] = len(ids) - len(measured)
        out[name] = rel
    return out


def calibration_figure(cal: Mapping[str, Any], out_path: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], color="#999999", linestyle="--", linewidth=1, label="perfect")
    for (name, rel), color in zip(cal.items(), ("#4c72b0", "#dd8452"), strict=False):
        xs = [b["confidence"] for b in rel["bins"]]
        ys = [b["right"] for b in rel["bins"]]
        ax.plot(xs, ys, marker="o", color=color, label=f"{name} (ECE {rel['ece']:.3f})")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_xlabel("step confidence (bin mean)")
    ax.set_ylabel("share of steps right")
    ax.set_title("3B SFT, catalog 80: guided vs unguided")
    ax.legend(loc="upper left")
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Stage F serving report (F-7)")
    p.add_argument("--results-dir", type=Path, default=Path("results"))
    p.add_argument("--calibration", action="store_true", help="also the F3 reliability plot")
    p.add_argument("--base-model", default="Qwen/Qwen2.5-3B-Instruct")
    args = p.parse_args(argv)

    runs = load_runs(args.results_dir)
    if not runs:
        print(f"[serving_report] no serve-bench reports in {args.results_dir}; nothing to do")
        return 0
    print(latency_markdown(runs))
    out = args.results_dir / "serving-cost-inputs.json"
    out.write_text(json.dumps(cost_inputs(runs), indent=2) + "\n")
    print(f"\n[serving_report] wrote {out}")

    if args.calibration:
        cal = calibration(args.results_dir, args.base_model)
        for name, rel in cal.items():
            print(
                f"[{name}] {rel['n_steps']} steps, ECE {rel['ece']}, unmeasured {rel['unmeasured_steps']}"
            )
        (args.results_dir / "calibration-f3-qwen3b-c80.json").write_text(
            json.dumps(cal, indent=2) + "\n"
        )
        fig = calibration_figure(cal, args.results_dir / "calibration-f3-qwen3b-c80.png")
        print(f"[serving_report] wrote {fig}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
