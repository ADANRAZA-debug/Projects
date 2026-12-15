"""Verify the revised GenD policy against the preceding policy on the same CUDA evidence."""
import argparse
from collections import Counter
import json
from pathlib import Path

from benchmarks.compare_kaggle_corroboration import decision
from forensic_engine.detector_spec import (
    GEND_MULTIVIEW_CUTOFF, corroborated_gend_score, deepguard_corroborated_score, reviewed_gend_score,
)


def compare(report, prior=()):
    assert report["references_supplied"] is False and report["threshold"] == GEND_MULTIVIEW_CUTOFF
    assert report["detector"] in ("gend_review", "gend_deepguard", "gend_context") and report["images"] == len(report["rows"])
    assert report["telemetry"]["runtime_evidence"]["device"] == "Tesla T4"
    earlier = {row["sha256"]: row for row in prior}
    results = []
    for row in sorted(report["rows"], key=lambda item: item["file"]):
        inputs = (row["gend_score"], row.get("view_scores"), row.get("dino_view_scores"))
        grace = row.get("grace_logit")
        review = reviewed_gend_score(*inputs, grace)
        if report["detector"] == "gend_context":
            deepguard = row.get("deepguard_views")
            old_score = deepguard_corroborated_score(*inputs, grace, deepguard)
            new_score = deepguard_corroborated_score(*inputs, grace, deepguard, context_review=True)
        elif report["detector"] == "gend_deepguard":
            old_score = review
            new_score = deepguard_corroborated_score(*inputs, grace, row.get("deepguard_views"))
        else:
            old_score = corroborated_gend_score(*inputs)
            new_score = review
        assert row["score"] == new_score
        before, after = decision(row["truth"], old_score), decision(row["truth"], new_score)
        assert row["outcome"] == after
        if prior:
            previous = earlier.pop(row["sha256"])
            assert previous["truth"] == row["truth"] and previous["after"] == before
            assert previous["score"] == old_score or abs(previous["score"] - old_score) < .01
        results.append({**row, "before_score": old_score, "before": before, "after": after})
    assert not earlier
    return {**report, "rows": results}


def summarize(rows):
    labels = ("TP", "TN", "FP", "FN", "unscored")
    counts = {mode: Counter(row[mode] for row in rows) for mode in ("before", "after")}
    return {"counts": {mode: {label: values[label] for label in labels} for mode, values in counts.items()},
            "changed": [{"file": row["file"], "before": row["before"], "after": row["after"]}
                        for row in rows if row["before"] != row["after"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("same_k", "same_f", "fresh", "prior", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--same-g", type=Path)
    parser.add_argument("--same-h", type=Path)
    args = parser.parse_args()
    prior = json.loads(args.prior.read_text(encoding="utf-8"))
    if args.same_h:
        previous_k, previous_f, previous_g = prior["same_36"]["batches"]
        previous_h, = prior["fresh"]["batches"]
    elif args.same_g:
        previous_k, previous_f = prior["same_24"]["batches"]
        previous_g, = prior["fresh"]["batches"]
    else:
        previous_k, previous_f = prior["same"], prior["fresh"]
    k = compare(json.loads(args.same_k.read_text(encoding="utf-8")), previous_k["rows"])
    f = compare(json.loads(args.same_f.read_text(encoding="utf-8")), previous_f["rows"])
    retests = [k, f]
    if args.same_g:
        retests.append(compare(json.loads(args.same_g.read_text(encoding="utf-8")), previous_g["rows"]))
    if args.same_h:
        assert args.same_g
        retests.append(compare(json.loads(args.same_h.read_text(encoding="utf-8")), previous_h["rows"]))
    fresh = compare(json.loads(args.fresh.read_text(encoding="utf-8")))
    seen = [row for batch in retests for row in batch["rows"]]
    assert len({row["sha256"] for row in seen + fresh["rows"]}) == len(seen) + len(fresh["rows"])
    result = {f"same_{len(seen)}": {**summarize(seen), "batches": retests},
              "fresh": {**summarize(fresh["rows"]), "batches": [fresh]}}
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, cohort in result.items():
        print(name, cohort["counts"], cohort["changed"])


if __name__ == "__main__":
    main()
