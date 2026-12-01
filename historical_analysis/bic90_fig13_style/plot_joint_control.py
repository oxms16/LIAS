"""Plot measured B/I/C latency traces with the manuscript's line-plot style."""

from __future__ import annotations

import argparse
import csv
from contextlib import ExitStack
import hashlib
import json
import math
import tarfile
from pathlib import Path, PurePosixPath

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, FuncFormatter
import numpy as np

from audit_panel_alignment import require_matplotlib_panel_alignment


APPS = ("xapian", "moses", "img-dnn")
NAMES = {"xapian": "Xapian", "moses": "Moses", "img-dnn": "Img-dnn"}
INPUTS = ("qps", "qps_cpu", "qps_cache", "qps_memory")
TITLES = ("QPS only", "QPS + CPU", "QPS + cache", "QPS + memory")
MODES = ("B", "I", "C")
COLORS = {"B": "#fc8d62", "I": "#8da0cb", "C": "#55b99d"}
MARKERS = {"B": "^", "I": "D", "C": "s"}


def read_inputs(archives, summary):
    reference = json.loads(summary.read_text(encoding="utf-8"))
    indexed = {r["case"]: r for r in reference["runs"]}
    runs = []
    raw_rows = []
    manifest = []
    with ExitStack() as stack:
        opened = [stack.enter_context(tarfile.open(a, "r:gz")) for a in archives]
        members = {}
        for tf in opened:
            for member in tf.getmembers():
                if member.isfile():
                    assert member.name not in members, member.name
                    members[member.name] = (tf, member)
        names = sorted(n for n in members if PurePosixPath(n).name == "reports.json")
        assert len(names) == len(indexed), (len(names), len(indexed))
        for name in names:
            folder = str(PurePosixPath(name).parent)
            blobs = {}
            for fn in ("reports.json", "summary.json", "driver_events.json"):
                full = folder + "/" + fn
                source, member = members[full]
                blob = source.extractfile(member).read()
                blobs[fn] = json.loads(blob)
                manifest.append({"member": full, "sha256": hashlib.sha256(blob).hexdigest()})
            s = blobs["summary.json"]
            case = PurePosixPath(folder).name
            r = indexed[case]
            assert s["status"] == "passed", case
            assert s["requests"] == r["requests"], case
            assert s["latency_sha256"] == r["latency_sha256"], case
            start, end = float(s["roi_seconds"]), float(s["LC_exit_seconds"])
            reports = [v for v in blobs["reports.json"]
                       if start <= float(v["observed_seconds"]) <= end
                       and math.isfinite(float(v["p99_ms"])) and float(v["p99_ms"]) > 0]
            expected = r["periods"]["all_roi"]
            assert len(reports) == expected["count"], (case, len(reports), expected["count"])
            violation = sum(float(v["p99_ms"]) > 10 for v in reports) / len(reports)
            assert abs(violation - expected["violation_fraction"]) < 1e-12, case
            times = np.array([float(v["observed_seconds"]) - start for v in reports])
            latencies = np.array([float(v["p99_ms"]) for v in reports])
            assert np.all(np.diff(times) > 0), case
            event_rows = [{"role": e["role"],
                           "time_s": float(e["observed_seconds"]) - start}
                          for e in blobs["driver_events.json"]]
            nominal = int(s["case"]["nominal_roi_seconds"])
            runs.append({"case": case, "application": r["application"], "input": r["input"],
                         "mode": r["mode"], "seed": r["seed"], "times": times,
                         "latencies": latencies, "events": event_rows,
                         "nominal_seconds": nominal, "roi_end_s": end - start})
            raw_rows.extend({"case": case, "application": r["application"], "input": r["input"],
                             "mode": r["mode"], "seed": r["seed"], "time_s": float(t),
                             "periodic_p99_ms": float(y)} for t, y in zip(times, latencies))
    assert {r["case"] for r in runs} == set(indexed)
    return reference, runs, raw_rows, manifest


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def aggregate(selected):
    """Use measured reports in one-second bins; never interpolate missing bins."""
    assert len(selected) == 3
    bins = int(math.ceil(max(r["roi_end_s"] for r in selected))) + 1
    matrix = np.full((3, bins), np.nan)
    for row, r in enumerate(sorted(selected, key=lambda x: x["seed"])):
        b = np.floor(r["times"]).astype(int)
        for i in np.unique(b):
            matrix[row, i] = np.median(r["latencies"][b == i])
    n = np.sum(np.isfinite(matrix), axis=0)
    center = np.full(bins, np.nan)
    lower = np.full(bins, np.nan)
    upper = np.full(bins, np.nan)
    complete = n == 3
    center[complete] = np.median(matrix[:, complete], axis=0)
    lower[complete] = np.min(matrix[:, complete], axis=0)
    upper[complete] = np.max(matrix[:, complete], axis=0)
    # Bin centers mark the time interval, rather than shifting a report backward.
    return np.arange(bins) + 0.5, center, lower, upper, n


def median_event(runs, role):
    values = [e["time_s"] for r in runs for e in r["events"] if e["role"] == role]
    return float(np.median(values)) if values else None


def log_tick(value, position):
    exponent = int(round(math.log10(value)))
    if exponent == -1:
        return "0.1"
    if exponent == 0:
        return "1"
    if exponent == 1:
        return "10"
    return f"1e{exponent}"


def draw_panel(ax, panel_runs, ylim, end, rows, app, kind):
    ax.set_xlim(0, end)
    ax.set_ylim(*ylim)
    ax.set_yscale("log")
    low_exp = int(round(math.log10(ylim[0])))
    high_exp = int(math.floor(math.log10(ylim[1])))
    ax.yaxis.set_major_locator(FixedLocator(10.0 ** np.arange(low_exp, high_exp + 1, 2)))
    ax.yaxis.set_major_formatter(FuncFormatter(log_tick))
    ax.set_xticks([0, 120, 240] if end >= 240 else [0, 100, 200])
    ax.tick_params(length=2.0, width=0.55, pad=1.5)
    if not panel_runs:
        ax.set_facecolor("#fafafa")
        ax.text(0.5, 0.5, "Pending data", transform=ax.transAxes,
                ha="center", va="center", color="#888888", fontsize=5.2)
        return
    on = median_event(panel_runs, "external_on")
    off = median_event(panel_runs, "external_off")
    if on is not None and off is not None:
        ax.axvspan(on, off, color="#aaaaaa", alpha=0.16, linewidth=0, zorder=0)
        pressure = {"qps_cpu": "CPU", "cpu": "CPU", "qps_cache": "Cache",
                    "qps_memory": "Memory"}[kind]
        ax.text((on + off) / 2, 0.965, f"{pressure} {on:.0f}-{off:.0f}s",
                transform=ax.get_xaxis_transform(), ha="center", va="top",
                fontsize=5.2, color="#333333", zorder=6)
    for role in ("traffic_up", "traffic_down"):
        when = median_event(panel_runs, role)
        if when is not None:
            ax.axvline(when, ymax=0.62 if kind == "qps" else 0.78,
                       color="#777777", ls="--", lw=0.5, alpha=0.8, zorder=1)
            if kind == "qps":
                event_label = "QPS+" if role == "traffic_up" else "QPS-"
                ax.text(when, 0.965, f"{event_label}\n{when:.0f}s",
                        transform=ax.get_xaxis_transform(), ha="center", va="top",
                        fontsize=5.2, linespacing=1.3, color="#555555", zorder=6)
    ax.axhline(10, color="#e05a63", ls="--", lw=0.65, zorder=2)
    for mode in MODES:
        selected = [r for r in panel_runs if r["mode"] == mode]
        x, y, lo, hi, n = aggregate(selected)
        ax.fill_between(x, lo, hi, color=COLORS[mode], alpha=0.10, linewidth=0, zorder=2)
        ax.plot(x, y, color=COLORS[mode], marker=MARKERS[mode], markevery=30,
                markersize=1.7, markeredgewidth=0.25, linewidth=0.65,
                label=mode, zorder=4 if mode == "C" else 3)
        for t, c, a, b, count in zip(x, y, lo, hi, n):
            rows.append({"application": app, "input": kind, "mode": mode,
                         "bin_center_s": t, "n_seeds": int(count),
                         "median_periodic_p99_ms": c, "min_periodic_p99_ms": a,
                         "max_periodic_p99_ms": b})


def legend(fig, y):
    handles = [Line2D([], [], color=COLORS[m], marker=MARKERS[m], lw=0.8, ms=2.2, label=m)
               for m in MODES]
    handles.append(Line2D([], [], color="#e05a63", ls="--", lw=0.65, label="QoS"))
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, y),
               ncol=4, frameon=True, fancybox=False, edgecolor="#cccccc",
               borderpad=0.25, handlelength=1.6, columnspacing=1.3, fontsize=6.2)


def export(fig, stem):
    fig.canvas.draw()
    require_matplotlib_panel_alignment(fig, json_out=str(stem) + ".alignment.json",
                                       overlay_svg=str(stem) + ".alignment.svg",
                                       tolerance_pt=1.5, gutter_tolerance_pt=1.5, strict=True)
    fig.savefig(str(stem) + ".pdf")
    fig.savefig(str(stem) + ".svg")
    fig.savefig(str(stem) + ".png", dpi=300)
    fig.savefig(str(stem) + ".tiff", dpi=600)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--archive", type=Path, action="append", required=True)
    p.add_argument("--summary", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    ref, runs, raw, manifest = read_inputs(args.archive, args.summary)
    mpl.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"],
                         "font.size": 5.5, "axes.titlesize": 5.8, "axes.labelsize": 6,
                         "xtick.labelsize": 5.2, "ytick.labelsize": 5.2,
                         "axes.linewidth": 0.55, "pdf.fonttype": 42, "ps.fonttype": 42,
                         "svg.fonttype": "none", "savefig.facecolor": "white"})
    plot_rows = []
    limits = {}
    ends = {}
    for app in APPS:
        rr = [r for r in runs if r["application"] == app]
        positive = np.concatenate([r["latencies"] for r in rr])
        assert np.all(positive > 0), "Logarithmic latency axes require positive measurements"
        lower = 10 ** math.floor(math.log10(float(np.min(positive))))
        data_upper = 10 ** math.ceil(math.log10(float(np.max(positive))))
        # Reserve an empty header above every observed value for event labels.
        upper = 10 ** (math.log10(lower) + (math.log10(data_upper) - math.log10(lower)) / 0.78)
        limits[app] = (lower, upper)
        ends[app] = int(math.ceil(max(r["roi_end_s"] for r in rr) / 10) * 10)
    fig, axes = plt.subplots(3, 4, figsize=(3.5, 3.1))
    fig.subplots_adjust(left=0.15, right=0.97, bottom=0.12, top=0.84, wspace=0.24, hspace=0.35)
    legend(fig, 0.99)
    for row, app in enumerate(APPS):
        for col, (kind, title) in enumerate(zip(INPUTS, TITLES)):
            ax = axes[row, col]
            rr = [r for r in runs if r["application"] == app and r["input"] == kind]
            draw_panel(ax, rr, limits[app], ends[app], plot_rows, app, kind)
            if row == 0:
                ax.set_title(title, pad=4)
            if col == 0:
                ax.set_ylabel(NAMES[app] + "\nP99 (ms)", labelpad=2)
            else:
                ax.tick_params(labelleft=False)
            if row == 2:
                ax.set_xlabel("Time (s)", labelpad=2)
    export(fig, args.out / "joint_control_fig13_style")
    fig, axes = plt.subplots(1, 2, figsize=(3.5, 1.8))
    fig.subplots_adjust(left=0.14, right=0.97, bottom=0.25, top=0.68, wspace=0.30)
    legend(fig, 0.99)
    for ax, app in zip(axes, ("moses", "img-dnn")):
        rr = [r for r in runs if r["application"] == app and r["input"] == "cpu"]
        draw_panel(ax, rr, limits[app], ends[app], plot_rows, app, "cpu")
        ax.set_title(NAMES[app] + " - CPU only", pad=4)
        ax.set_xlabel("Time (s)")
        ax.set_ylabel("P99 (ms)", labelpad=2)
    export(fig, args.out / "joint_control_cpu_only")
    write_csv(args.out / "periodic_reports_source.csv", raw)
    write_csv(args.out / "binned_latency_source.csv", plot_rows)
    audit = {"runs": len(runs), "reports": len(raw),
             "requests": sum(r["requests"] for r in ref["runs"]),
             "all_latency_hashes_match": True, "all_period_counts_and_violation_rates_match": True,
             "primary_runs": sum(r["input"] in INPUTS for r in runs),
             "supplementary_cpu_only_runs": sum(r["input"] == "cpu" for r in runs),
             "pending_panels": [[a, k] for a in APPS for k in INPUTS
                                if not any(r["application"] == a and r["input"] == k for r in runs)],
             "binning": "One-second ROI bins. Median within each run/bin, then median and min/max across all three seeds. Bins lacking any seed are gaps; no interpolation.",
             "time_scope": "Entire measured ROI including request decreases. Events shaded at the median observed event time across the nine matched runs.",
             "physical_size_mm": [88.9, 78.74],
             "event_labels": "Pressure type and median observed active interval, rounded to whole seconds; QPS+ and QPS- labeled in the first column. Vertical event lines stop below the annotation header.",
             "source_manifest": manifest,
             "y_limits_ms": limits, "x_limits_seconds": ends}
    (args.out / "data_verification.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in audit.items() if k != "source_manifest"}, indent=2))


if __name__ == "__main__":
    main()
