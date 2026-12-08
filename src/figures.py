"""I-4: the README figures, drawn from result summaries only (never hand-drawn).

    python src/figures.py        # writes results/divergence.png and results/escalation.png

Divergence plot (README §2): teacher-forced step agreement on x, free-running task
success on y, diagonal reference. Students are only compared with episodes from
the same simulator, so there is one panel per simulator epoch:
  - epoch 1 (v1 simulator): the SFT ladder, one line per catalog across sizes;
  - epoch 2 (Nemotron 3.5): Stage I, 3B SFT -> GRPO per catalog.
DPO has no free-running cells (stopped at its kill gate, E4-3), so it cannot be
placed on this plot.

Failure taxonomy (README §4): the five buckets of wrong tool-call steps (plan §3),
SFT students by size and catalog, as a share of all tool-call steps.

Escalation curve (README §5): share of turns sent to the teacher on x, task
success on y, Stage D thresholds annotated, from student only to teacher only.

Inputs (all in results/): forced-c{16,40,80}.json and compare-grpo-vs-sft.json
(step agreement), free_summary.json and free-nemotron35_summary.json (`stats.py
free`), baseline*_summary.json (`stats.py baseline`).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

CATALOGS = (16, 40, 80)
SIZES = ("qwen05b", "qwen15b", "qwen3b")
SIZE_NAME = {"qwen05b": "0.5B", "qwen15b": "1.5B", "qwen3b": "3B"}
CATALOG_COLOR = {16: "#4c72b0", 40: "#dd8452", 80: "#55a868"}


def _load(path: Path) -> Any:
    return json.loads(path.read_text())


def step_agreement(results_dir: Path) -> dict[tuple[str, int], float]:
    """(label, catalog) -> teacher-forced step agreement."""
    out: dict[tuple[str, int], float] = {}
    for c in CATALOGS:
        for label, row in _load(results_dir / f"forced-c{c}.json")["labels"].items():
            out[(label, c)] = row["step_agreement"]
    for pair in _load(results_dir / "compare-grpo-vs-sft.json"):
        rate = pair["rates"]["step_agreement"]
        out.setdefault((pair["base"], pair["catalog"]), rate["base"])
        out[(pair["new"], pair["catalog"])] = rate["new"]
    return out


def _complete_rows(path: Path) -> list[dict[str, Any]]:
    return [r for r in _load(path) if r["complete"]]


def divergence_points(results_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Points per epoch: size, method, catalog, step agreement x, success y (+CI)."""
    sa = step_agreement(results_dir)
    epochs = {"epoch1": "free_summary.json", "epoch2": "free-nemotron35_summary.json"}
    points: dict[str, list[dict[str, Any]]] = {}
    for epoch, fname in epochs.items():
        pts = []
        for row in _complete_rows(results_dir / fname):
            if row["threshold"] is not None:
                continue
            label = row["label"].replace("-nemotron35", "")
            size, method = label.split("-", 1)
            forced = f"{size}-grpo-mlx" if method == "grpo" else label
            x = sa.get((forced, row["catalog"]))
            if x is None:
                continue
            ts = row["task_success"]
            pts.append(
                {
                    "size": size,
                    "method": method,
                    "catalog": row["catalog"],
                    "x": x,
                    "y": ts["mean"],
                    "lo": ts["ci95_low"],
                    "hi": ts["ci95_high"],
                }
            )
        points[epoch] = pts
    return points


def escalation_points(results_dir: Path) -> list[dict[str, Any]]:
    """Stage D at c80, from student only (threshold None) to teacher only."""
    rows = [
        r
        for r in _complete_rows(results_dir / "free-nemotron35_summary.json")
        if r["label"] == "qwen3b-nemotron35-sft" and r["catalog"] == 80
    ]
    pts = [
        {
            "name": "student only" if r["threshold"] is None else f"{r['threshold']:.2f}",
            "x": r["escalation_rate"] or 0.0,
            "y": r["task_success"]["mean"],
            "lo": r["task_success"]["ci95_low"],
            "hi": r["task_success"]["ci95_high"],
        }
        for r in rows
    ]
    teacher = _load(results_dir / "baseline-nemotron35-c80_summary.json")["task_success"]
    pts.append(
        {
            "name": "teacher only",
            "x": 1.0,
            "y": teacher["mean"],
            "lo": teacher["ci95_low"],
            "hi": teacher["ci95_high"],
        }
    )
    return sorted(pts, key=lambda p: p["x"])


def _teacher(results_dir: Path) -> dict[str, dict[int, float]]:
    e1 = {
        16: "baseline_summary.json",
        40: "baseline-c40_summary.json",
        80: "baseline-c80_summary.json",
    }
    out: dict[str, dict[int, float]] = {"epoch1": {}, "epoch2": {}}
    for c, f in e1.items():
        if (results_dir / f).exists():
            out["epoch1"][c] = _load(results_dir / f)["task_success"]["mean"]
    out["epoch2"][80] = _load(results_dir / "baseline-nemotron35-c80_summary.json")["task_success"][
        "mean"
    ]
    return out


def _yerr(pts: list[dict[str, Any]]) -> list[list[float]]:
    return [[max(p["y"] - p["lo"], 0.0) for p in pts], [p["hi"] - p["y"] for p in pts]]


def plot_divergence(results_dir: Path, out_path: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    points = divergence_points(results_dir)
    teacher = _teacher(results_dir)
    fig, axes = plt.subplots(1, 2, figsize=(11, 5), sharey=True)
    titles = {
        "epoch1": "SFT ladder (simulator epoch 1)",
        "epoch2": "Stage I: 3B SFT vs GRPO (simulator epoch 2)",
    }
    for ax, epoch in zip(axes, ("epoch1", "epoch2"), strict=True):
        ax.plot([0, 1], [0, 1], ls="--", color="grey", lw=1, label="success = step agreement")
        for c in CATALOGS:
            color = CATALOG_COLOR[c]
            for method, marker, ls in (("sft", "o", "-"), ("grpo", "s", ":")):
                pts = sorted(
                    (p for p in points[epoch] if p["catalog"] == c and p["method"] == method),
                    key=lambda p: SIZES.index(p["size"]),
                )
                if not pts:
                    continue
                ax.errorbar(
                    [p["x"] for p in pts],
                    [p["y"] for p in pts],
                    yerr=_yerr(pts),
                    color=color,
                    marker=marker,
                    ls=ls if epoch == "epoch1" else "none",
                    capsize=3,
                    label=f"{method.upper()} c{c}",
                )
                for p in pts:
                    if epoch == "epoch1":  # c80 labels below the line, others above
                        text, offset = SIZE_NAME[p["size"]], (4, -12 if c == 80 else 5)
                    else:  # SFT right, GRPO left of its point
                        text, offset = method.upper(), (6, -3) if method == "sft" else (-34, -3)
                    ax.annotate(
                        text,
                        (p["x"], p["y"]),
                        textcoords="offset points",
                        xytext=offset,
                        fontsize=8,
                    )
            if c in teacher[epoch]:
                ax.scatter([1.0], [teacher[epoch][c]], marker="*", s=140, color=color, zorder=3)
            if epoch == "epoch2":
                sft = [p for p in points[epoch] if p["catalog"] == c and p["method"] == "sft"]
                grpo = [p for p in points[epoch] if p["catalog"] == c and p["method"] == "grpo"]
                if sft and grpo:
                    ax.annotate(
                        "",
                        xy=(grpo[0]["x"], grpo[0]["y"]),
                        xytext=(sft[0]["x"], sft[0]["y"]),
                        arrowprops={"arrowstyle": "->", "color": color, "lw": 1},
                    )
        ax.set_xlim(0, 1.05)
        ax.set_ylim(-0.02, 0.7)
        ax.set_xlabel("teacher-forced step agreement")
        ax.set_title(titles[epoch], fontsize=10)
        ax.legend(fontsize=8, loc="upper left")
    axes[0].set_ylabel("free-running task success (5 seeds, 95% CI)")
    fig.text(0.5, 0.005, "stars: teacher (step agreement 1 by definition)", ha="center", fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


BUCKETS = (
    "hallucinated_tool",
    "wrong_tool_neighbor",
    "wrong_tool_unrelated",
    "right_tool_wrong_args",
    "premature_termination",
)


def taxonomy_rows(results_dir: Path) -> list[dict[str, Any]]:
    """SFT bucket rates (share of tool-call steps) per size and catalog, from the
    SFT side of compare-grpo-vs-sft.json, in size then catalog order."""
    rows = [
        {
            "size": pair["base"].split("-")[0],
            "catalog": pair["catalog"],
            **{b: pair["rates"][b]["base"] for b in BUCKETS},
        }
        for pair in _load(results_dir / "compare-grpo-vs-sft.json")
    ]
    return sorted(rows, key=lambda r: (SIZES.index(r["size"]), r["catalog"]))


def plot_taxonomy(results_dir: Path, out_path: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = taxonomy_rows(results_dir)
    names = [f"{SIZE_NAME[r['size']]}\nc{r['catalog']}" for r in rows]
    fig, ax = plt.subplots(figsize=(9, 4.5))
    bottom = [0.0] * len(rows)
    for bucket in BUCKETS:
        vals = [r[bucket] for r in rows]
        ax.bar(names, vals, bottom=bottom, label=bucket.replace("_", " "))
        bottom = [b + v for b, v in zip(bottom, vals, strict=True)]
    ax.set_ylabel("share of tool-call steps (teacher-forced)")
    ax.set_ylim(0, 0.95)
    ax.set_title("Wrong tool-call steps by failure bucket, SFT students", fontsize=10)
    ax.legend(fontsize=8, loc="upper center", ncol=3)
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def plot_escalation(results_dir: Path, out_path: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    pts = escalation_points(results_dir)
    fig, ax = plt.subplots(figsize=(6, 4.5))
    ax.plot(
        [pts[0]["x"], pts[-1]["x"]],
        [pts[0]["y"], pts[-1]["y"]],
        ls="--",
        color="grey",
        lw=1,
        label="straight line, student only to teacher only",
    )
    ax.errorbar(
        [p["x"] for p in pts],
        [p["y"] for p in pts],
        yerr=_yerr(pts),
        marker="o",
        color="#4c72b0",
        capsize=3,
        label="3B SFT + escalation, c80",
    )
    for p in pts:
        ax.annotate(
            p["name"], (p["x"], p["y"]), textcoords="offset points", xytext=(6, -10), fontsize=8
        )
    ax.set_xlim(-0.03, 1.08)
    ax.set_ylim(-0.02, 0.7)
    ax.set_xlabel("share of turns sent to the teacher")
    ax.set_ylabel("task success (5 seeds, 95% CI)")
    ax.set_title("Escalation sweep (Stage D, catalog 80)", fontsize=10)
    ax.legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="README figures (I-4)")
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    args = parser.parse_args(argv)
    for path in (
        plot_divergence(args.results_dir, args.results_dir / "divergence.png"),
        plot_taxonomy(args.results_dir, args.results_dir / "taxonomy.png"),
        plot_escalation(args.results_dir, args.results_dir / "escalation.png"),
    ):
        print(f"[figures] wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
