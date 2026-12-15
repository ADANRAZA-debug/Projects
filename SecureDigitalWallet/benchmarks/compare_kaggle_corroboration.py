"""Compare unchanged GenD decisions and DINOv3 corroboration on identical CUDA inputs."""
import argparse
from collections import Counter
import json
from pathlib import Path

from forensic_engine.detector_spec import GEND_MULTIVIEW_CUTOFF, corroborated_gend_score


def decision(truth, score):
    if score is None:
        return "unscored"
    if score >= GEND_MULTIVIEW_CUTOFF:
        return "TP" if truth == "swap" else "FP"
    return "FN" if truth == "swap" else "TN"


def compare(report, prior=None):
    assert report["references_supplied"] is False and report["threshold"] == GEND_MULTIVIEW_CUTOFF
    assert report["detector"] == "gend_rescue" and report["images"] == len(report["rows"])
    assert report["telemetry"]["runtime_evidence"]["device"] == "Tesla T4"
    earlier = {row["sha256"]: row for row in prior["rows"]} if prior else None
    results = []
    for row in sorted(report["rows"], key=lambda item: item["file"]):
        before_score = row["gend_score"]
        after_score = corroborated_gend_score(before_score, row.get("view_scores"), row.get("dino_view_scores"))
        assert after_score == row["score"]
        before, after = decision(row["truth"], before_score), decision(row["truth"], after_score)
        assert after == row["outcome"]
        if earlier is not None:
            previous = earlier.pop(row["sha256"])
            assert previous["truth"] == row["truth"] and previous["outcome"] == before
            assert previous["score"] == before_score or abs(previous["score"] - before_score) < .01
        results.append({**row, "before": before, "after": after})
    assert not earlier
    counts = {name: dict(Counter(row[name] for row in results)) for name in ("before", "after")}
    for totals in counts.values():
        for category in ("TP", "TN", "FP", "FN", "unscored"):
            totals.setdefault(category, 0)
    return {**report, "counts": counts, "rows": results,
            "new_false_alarms": [r["file"] for r in results if r["before"] == "TN" and r["after"] == "FP"],
            "recovered_swaps": [r["file"] for r in results if r["before"] == "FN" and r["after"] == "TP"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("same", "fresh", "prior", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    same = compare(json.loads(args.same.read_text()), json.loads(args.prior.read_text()))
    fresh = compare(json.loads(args.fresh.read_text()))
    assert not {r["sha256"] for r in same["rows"]} & {r["sha256"] for r in fresh["rows"]}
    args.output.write_text(json.dumps({"same": same, "fresh": fresh}, indent=2) + "\n", encoding="utf-8")
    for name, result in (("same", same), ("fresh", fresh)):
        print(name, result["counts"], "recovered", result["recovered_swaps"], "new false alarms", result["new_false_alarms"])


if __name__ == "__main__":
    main()
