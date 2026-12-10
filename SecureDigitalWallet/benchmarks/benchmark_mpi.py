"""Measure rank scaling on one fixed, authorized corpus and record each trial."""
import csv
import json
import platform
import statistics
from io import BytesIO
from pathlib import Path

from backend.fingerprint import compute_phash, compute_sha256
from mpi_engine.launcher import launch_search
from mpi_engine.sources import VALID_CATEGORIES, demo_probe


OUTPUT = Path(__file__).resolve().parent


def main():
    probe = demo_probe()
    sha256, phash = compute_sha256(probe), compute_phash(BytesIO(probe))
    configurations = []
    baseline = None
    expected = None
    for ranks in (1, 2, 4):
        trials = [launch_search(sha256, phash, VALID_CATEGORIES, ranks, 25) for _ in range(3)]
        for run in trials:
            matches = {(item["dataset_id"], item["candidate_sha256"]) for item in run["matches"]}
            if expected is None:
                expected = matches
            assert matches == expected, "The match set changed between MPI trials."
        median = statistics.median(item["wall_time_ms"] for item in trials)
        baseline = median if baseline is None else baseline
        speedup = baseline / median
        configurations.append({
            "ranks": ranks, "total_candidates": trials[0]["total_candidates"],
            "median_wall_time_ms": round(median, 4), "speedup": round(speedup, 4),
            "efficiency_pct": round(speedup / ranks * 100, 2),
            "median_distribution_ms": statistics.median(item["distribution_ms"] for item in trials),
            "median_gather_and_merge_ms": statistics.median(item["gather_and_merge_ms"] for item in trials),
            "rank_load_per_trial": [item["rank_stats"] for item in trials],
            "trials_ms": [item["wall_time_ms"] for item in trials],
        })
    custom = launch_search(sha256, phash, ["dark_web"], 2, 25)
    assert all(source["source_category"] == "dark_web" for source in custom["source_statuses"])
    assert not custom["matches"]
    payload = {
        "python": platform.python_version(), "platform": platform.platform(),
        "query_sha256": sha256, "query_phash": phash, "matched_references": sorted(expected),
        "configurations": configurations,
        "custom_scope": {"sources": custom["source_statuses"], "matches": custom["qualified_matches_count"]},
    }
    (OUTPUT / "mpi_benchmark_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    fields = ["ranks", "total_candidates", "median_wall_time_ms", "speedup", "efficiency_pct",
              "median_distribution_ms", "median_gather_and_merge_ms"]
    with (OUTPUT / "mpi_benchmark_results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(configurations)
    print(json.dumps([{key: item[key] for key in fields} for item in configurations], indent=2))


if __name__ == "__main__":
    main()
