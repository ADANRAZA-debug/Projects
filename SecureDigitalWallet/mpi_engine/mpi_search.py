"""
Genuine MPI Distributed Image Search using mpi4py and Open MPI.
- Rank 0 coordinates, broadcasts query via MPI_Bcast, scatters batches, gathers results.
- All ranks compute candidate matching using backend.fingerprint.evaluate_candidate_match.
- Uses MPI.Wtime() for wall-clock timing.
"""
import argparse
import json
from collections import Counter
from io import BytesIO
from typing import List
from cryptography.exceptions import InvalidTag
from mpi4py import MPI

from backend.fingerprint import PHASH_SIMILARITY_THRESHOLD, compute_phash, compute_sha256, evaluate_candidate_match
from mpi_engine.sources import VALID_CATEGORIES, VALID_SOURCE_IDS, get_authorized_sources, resolve_candidate


def run_mpi_search(
    query_sha256: str,
    query_phash: str,
    categories: List[str],
    candidates_per_category: int = 25,
    threshold: float = PHASH_SIMILARITY_THRESHOLD,
    owner: int | None = None,
) -> dict | None:
    comm = MPI.COMM_WORLD
    rank = comm.Get_rank()
    size = comm.Get_size()

    comm.Barrier()
    t_start = MPI.Wtime()

    if rank == 0:
        candidates, source_statuses = get_authorized_sources(
            selected_categories=categories,
            candidates_per_category=candidates_per_category,
            owner=owner,
        )
        query_payload = {
            "query_sha256": query_sha256,
            "query_phash": query_phash,
            "threshold": threshold,
        }
        # Partition candidates evenly across all MPI ranks
        chunks = [json.dumps(candidates[i::size]).encode() for i in range(size)]
        counts = [len(chunk) for chunk in chunks]
        offsets = [sum(counts[:index]) for index in range(size)]
        send = [b"".join(chunks), counts, offsets, MPI.BYTE]
    else:
        source_statuses = None
        query_payload = None
        counts = send = None

    # 1. Broadcast query fingerprint & threshold (MPI_Bcast)
    communication_start = MPI.Wtime()
    query_payload = comm.bcast(query_payload, root=0)

    # 2. Scatter candidate batches to ranks
    received = bytearray(comm.scatter(counts, root=0))
    comm.Scatterv(send, [received, MPI.BYTE], root=0)
    distribute_ms = (MPI.Wtime() - communication_start) * 1000
    local_candidates = json.loads(received)

    # 3. Each rank evaluates its assigned candidates
    w_start = MPI.Wtime()
    local_matches = []
    skipped = Counter()
    for cand in local_candidates:
        started = MPI.Wtime()
        try:
            extension, image_bytes = resolve_candidate(cand["source_category"], cand["dataset_id"], owner)
            sha256 = compute_sha256(image_bytes)
            if cand.get("expected_sha256", sha256) != sha256:
                raise ValueError("Candidate bytes changed")
            phash = compute_phash(BytesIO(image_bytes))
        except (OSError, ValueError, InvalidTag):
            skipped[cand["source_id"]] += 1
            continue
        res = evaluate_candidate_match(
            query_sha256=query_payload["query_sha256"],
            query_phash=query_payload["query_phash"],
            cand_sha256=sha256,
            cand_phash=phash,
            threshold=query_payload["threshold"],
        )
        if res["qualified"]:
            local_matches.append(
                {
                    "candidate_id": cand["candidate_id"],
                    "source_category": cand["source_category"],
                    "source_name": cand["source_name"],
                    "source_id": cand["source_id"],
                    "source_url": cand.get("source_url"),
                    "dataset_id": cand["dataset_id"],
                    "candidate_sha256": sha256,
                    "candidate_phash": phash,
                    "extension": extension,
                    "processing_time_ms": (MPI.Wtime() - started) * 1000,
                    "exact_sha256_match": res["exact_sha256_match"],
                    "hamming_distance": res["hamming_distance"],
                    "similarity_score": res["phash_similarity"],
                    "qualification_reason": res["reason"],
                    "collected_at": cand["collected_at"],
                    "mpi_rank": rank,
                    "is_simulated": cand["is_simulated"],
                }
            )
    w_end = MPI.Wtime()

    local_report = {
        "rank": rank,
        "processed_count": len(local_candidates) - sum(skipped.values()),
        "skipped": skipped,
        "qualified_count": len(local_matches),
        "worker_time_ms": round((w_end - w_start) * 1000.0, 4),
        "matches": local_matches,
    }

    # 4. Gather all worker results at Rank 0 (MPI_Gather)
    comm.Barrier()
    gather_started = MPI.Wtime()
    gathered = comm.gather(local_report, root=0)

    if rank == 0:
        seen_keys = set()
        deduped_matches = []
        rank_stats = []
        total_candidates = 0
        skipped_by_source = Counter()

        for rep in gathered:
            total_candidates += rep["processed_count"]
            skipped_by_source.update(rep["skipped"])
            rank_stats.append(
                {
                    "rank": rep["rank"],
                    "processed_count": rep["processed_count"],
                    "qualified_count": rep["qualified_count"],
                    "worker_time_ms": rep["worker_time_ms"],
                }
            )
            for m in rep["matches"]:
                key = (m["source_id"], m["source_url"], m["candidate_sha256"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    deduped_matches.append(m)

        for source in source_statuses:
            skipped_count = skipped_by_source[source["source_id"]]
            source["skipped_count"] = skipped_count
            if skipped_count and skipped_count == source["candidate_count"]:
                source["available"] = False

        return {
            "mpi_ranks": size,
            "wall_time_ms": round((MPI.Wtime() - t_start) * 1000.0, 4),
            "distribution_ms": round(distribute_ms, 4),
            "gather_and_merge_ms": round((MPI.Wtime() - gather_started) * 1000.0, 4),
            "total_candidates": total_candidates,
            "qualified_matches_count": len(deduped_matches),
            "source_statuses": source_statuses,
            "rank_stats": rank_stats,
            "matches": deduped_matches,
        }
    return None


def main():
    parser = argparse.ArgumentParser(description="MPI Distributed Image Search")
    parser.add_argument("--sha256", required=True, help="Query SHA-256")
    parser.add_argument("--phash", required=True, help="Query 64-bit pHash")
    parser.add_argument(
        "--categories",
        nargs="+",
        default=list(VALID_CATEGORIES),
        choices=VALID_SOURCE_IDS,
        help="Authorized source categories",
    )
    parser.add_argument("--per-cat", type=int, default=25, help="Candidates per category")
    parser.add_argument("--owner", type=int, help="Local owner ID for authorized imports")
    parser.add_argument("--output", type=str, default="", help="Optional JSON output path")
    args = parser.parse_args()

    result = run_mpi_search(
        query_sha256=args.sha256,
        query_phash=args.phash,
        categories=args.categories,
        candidates_per_category=args.per_cat,
        owner=args.owner,
    )
    if result is not None:
        out_str = json.dumps(result, indent=2)
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(out_str)
        else:
            print(out_str)


if __name__ == "__main__":
    main()
