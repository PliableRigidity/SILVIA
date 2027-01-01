"""Regenerate docs/assets/benchmark_harness_hardening.png.

Data: OPENCODE_HARNESS_COMPARISON.md §5 (headline table and the
"after the chat-testing fixes" table), 2026-12-30/31. 36 tasks x 2 repeats,
temperature 0, worker served with -c 16384. Orchestrator "final" values are
from the headline table (the later column was measured one revision earlier).
Run: python docs/assets/make_benchmark_plot.py
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

groups = ["Worker\nLFM2.5-8B-A1B", "Orchestrator\nOrnith 1.5 35B-A3B"]
passed = {"baseline": [60, 72], "after hardening": [70, 72]}       # task runs passed, of 72
latency = {"baseline": [10.95, 7.20], "after hardening": [4.19, 8.79]}  # avg seconds per task

fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), dpi=150)
colors = {"baseline": "#8a8f98", "after hardening": "#c9a227"}
w = 0.36
for ax, data, title, unit in ((axes[0], passed, "Benchmark task runs passed (of 72)", ""),
                              (axes[1], latency, "Average latency per task", " s")):
    for i, (label, vals) in enumerate(data.items()):
        xs = [x + (i - 0.5) * w for x in range(len(groups))]
        bars = ax.bar(xs, vals, w, label=label, color=colors[label])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height(), f"{v:g}{unit}",
                    ha="center", va="bottom", fontsize=9)
    ax.set_xticks(range(len(groups)), groups)
    ax.set_title(title, fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
axes[0].set_ylim(0, 80)
axes[1].set_ylim(0, 13)
fig.suptitle("SILVIA harness hardening, 2026-12-30/31 (36 tasks x 2 repeats, temperature 0)", fontsize=11)
handles, labels = axes[0].get_legend_handles_labels()
fig.legend(handles, labels, loc="lower center", ncol=2, frameon=False, fontsize=9)
fig.tight_layout(rect=(0, 0.07, 1, 1))
out = Path(__file__).with_name("benchmark_harness_hardening.png")
fig.savefig(out)
print("saved", out)
