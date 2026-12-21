"""Compare three fixed decision rules on the same candidate-only T4 outputs."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

from forensic_engine.detector_spec import deepguard_corroborated_score

ROOT = Path(__file__).resolve().parents[1] / "artifacts/gpu-automation"
POLICIES = {"v4-default": {}, "v5-agreement": {"require_view_consensus": True},
            "v6-paired": {"paired_review": True}}


def compare(batch):
    if (batch["references_supplied"] or batch["threshold"] != 59 or batch["detector"] != "gend_paired"
            or batch["telemetry"]["runtime_evidence"]["device"] != "Tesla T4"
            or batch["telemetry"]["result_provenance"] != "kaggle_hmac_v1"
            or batch["workflow"]["mpi_exact_matches"] != 12
            or Counter(r["truth"] for r in batch["rows"]) != {"real": 6, "swap": 6}):
        raise ValueError("Unexpected run metadata or labels")
    output = []
    for row in sorted(batch["rows"], key=lambda x: x["file"]):
        result = {k: row[k] for k in ("file", "truth", "sha256")}
        for name, options in POLICIES.items():
            value = deepguard_corroborated_score(row["gend_score"], row["view_scores"], row["dino_view_scores"],
                                                row["grace_logit"], row["deepguard_views"],
                                                context_review=True, **options)
            if value is None:
                decision = "unscored"
            elif row["truth"] == "swap":
                decision = "TP" if value >= 59 else "FN"
            else:
                decision = "FP" if value >= 59 else "TN"
            result[name] = {"score": value, "decision": decision}
        if (decision != row["outcome"] or (value is None) != (row["score"] is None)
                or (value is not None and not math.isclose(value, row["score"], abs_tol=1e-6))):
            raise ValueError("Imported score mismatch")
        output.append(result)
    return output


def summarize(rows):
    totals = {}
    for name in POLICIES:
        c = Counter(r[name]["decision"] for r in rows)
        totals[name] = {k: c[k] for k in ("TP", "TN", "FP", "FN", "unscored")}
        print(name, f"{c['TP']+c['TN']}/{len(rows)} correct", totals[name])
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-result", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    results = {}
    seen = set()
    for group, indices in ([("rerun", [None])] if args.live_result else
                           [("development", range(8)), ("holdout", [8])]):
        print(group)
        rows = []
        for i in indices:
            path = args.live_result or ROOT / f"kaggle-paired-{i}.json"
            batch = json.loads(path.read_text(encoding="utf8"))
            for row in compare(batch):
                if row["sha256"] in seen:
                    raise ValueError("Repeated input")
                seen.add(row["sha256"])
                rows.append({"batch": i, **row})
                if group != "development" or row["v5-agreement"]["decision"] != row["v6-paired"]["decision"]:
                    print(i if i is not None else "live", row["file"], *(f"{row[k]['decision']} {row[k]['score']:.2f}" if row[k]["score"] is not None
                                           else "unscored" for k in POLICIES))
        results[group] = {"totals": summarize(rows), "rows": rows}
    if args.save:
        args.save.write_text(json.dumps(results, indent=2) + "\n", encoding="utf8")
