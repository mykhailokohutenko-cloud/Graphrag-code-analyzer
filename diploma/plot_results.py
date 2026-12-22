"""Dynamic plotting script for diploma benchmark results (zero hardcoded numbers)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def plot_benchmark(input_json: Path, out_dir: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    data = json.loads(input_json.read_text(encoding="utf-8"))
    scenarios = data["scenarios"]
    labels = [f"{s['target']}\nq{(i % 2) + 1}" for i, s in enumerate(scenarios)]
    cos_r = [s["cosine_top8"]["recall"] for s in scenarios]
    rag_r = [s["graphrag_v2"]["recall"] for s in scenarios]
    cmp_ratios = [s["graphrag_v2"]["compression_ratio"] for s in scenarios]

    x = np.arange(len(labels))
    w = 0.35

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=300)
    ax1.bar(x - w / 2, cos_r, w, label="Top-8 Cosine", color="#78909C")
    ax1.bar(x + w / 2, rag_r, w, label="GraphRAG v2", color="#1E88E5")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels)
    ax1.set_ylim(0, 1.1)
    ax1.set_ylabel("Recall@8")
    ax1.set_title(f"Recall@8 ({data['model_key']})")
    ax1.legend()
    ax1.grid(axis="y", linestyle="--", alpha=0.4)

    ax2.bar(x, cmp_ratios, width=0.5, color="#43A047")
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels)
    ax2.set_ylabel("Compression Ratio (x)")
    ax2.set_title("Context Compression (v2 Class Skeletons)")
    ax2.grid(axis="y", linestyle="--", alpha=0.4)

    out_dir.mkdir(parents=True, exist_ok=True)
    png = out_dir / "benchmark_v2_summary.png"
    svg = out_dir / "benchmark_v2_summary.svg"
    fig.tight_layout()
    fig.savefig(png, dpi=300)
    fig.savefig(svg, format="svg")
    plt.close(fig)
    return [png, svg]


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate figures dynamically from benchmark JSON.")
    parser.add_argument("--input", type=Path, default=Path("diploma/results/benchmark_v2.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("diploma/results/figures"))
    args = parser.parse_args()
    paths = plot_benchmark(args.input, args.out_dir)
    for p in paths:
        print(f"Saved: {p.resolve()}")


if __name__ == "__main__":
    main()
