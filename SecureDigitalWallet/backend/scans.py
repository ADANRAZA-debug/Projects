"""FastAPI router for General Scan and Custom Scan using the MPI search engine."""
import json
import subprocess
import uuid
from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from backend.audit import append_audit_record
from backend.auth import get_current_user
from backend.database import db_session
from backend.instagram import instagram_items
from backend.integrity import check_original
from mpi_engine.launcher import launch_search
from mpi_engine.sources import VALID_CATEGORIES, VALID_SOURCE_IDS

router = APIRouter(prefix="/api/scans", tags=["scans"])


class GeneralScanRequest(BaseModel):
    image_id: str
    mpi_ranks: int = 2


class CustomScanRequest(BaseModel):
    image_id: str
    categories: List[str]
    mpi_ranks: int = 2


def _execute_mpi_scan(
    user_id: int,
    image_id: str,
    mode: str,
    categories: List[str],
    mpi_ranks: int,
) -> dict:
    if mpi_ranks not in (1, 2, 4):
        raise HTTPException(status_code=400, detail="mpi_ranks must be 1, 2, or 4.")

    with db_session() as conn:
        img = conn.execute(
            "SELECT * FROM images WHERE id = ? AND user_id = ?",
            (image_id, user_id),
        ).fetchone()
        if not img:
            raise HTTPException(status_code=404, detail="Image not found.")
        if not check_original(img, conn)["intact"]:
            raise HTTPException(status_code=409, detail="The registered image failed its integrity check.")

    scan_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    try:
        mpi_result = launch_search(img["sha256"], img["phash"], categories, mpi_ranks, owner=user_id)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise HTTPException(
            status_code=503, detail="MPI search could not complete. Check the MPI runtime and launcher."
        ) from exc

    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO scans (id, user_id, image_id, mode, selected_sources_json, mpi_ranks, status, wall_time_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scan_id,
                user_id,
                image_id,
                mode,
                json.dumps(categories),
                mpi_ranks,
                "completed",
                mpi_result["wall_time_ms"],
                now,
            ),
        )
        details = {key: value for key, value in mpi_result.items() if key != "matches"}
        conn.execute("INSERT INTO scan_details VALUES (?, ?)", (scan_id, json.dumps(details)))
        for m in mpi_result["matches"]:
            conn.execute(
                """
                INSERT INTO scan_matches (
                    id, scan_id, source_category, source_ref, similarity_score,
                    is_exact_match, mpi_rank, processing_time_ms, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    scan_id,
                    m["source_category"],
                    m["dataset_id"],
                    m["similarity_score"],
                    1 if m["exact_sha256_match"] else 0,
                    m["mpi_rank"],
                    m["processing_time_ms"],
                    json.dumps(m),
                    now,
                ),
            )
        append_audit_record(
            "MPI_SCAN_COMPLETED",
            {
                "scan_id": scan_id,
                "user_id": user_id,
                "mode": mode,
                "categories": categories,
                "mpi_ranks": mpi_ranks,
                "matches": mpi_result["qualified_matches_count"],
            },
            conn=conn,
        )

    return {"scan_id": scan_id, "mode": mode, "categories": categories, **mpi_result}


@router.post("/general", status_code=status.HTTP_201_CREATED)
def start_general_scan(
    req: GeneralScanRequest, current_user: dict = Depends(get_current_user)
):
    sources = list(VALID_CATEGORIES)
    if instagram_items(current_user["id"]):
        sources.append("instagram")
    return _execute_mpi_scan(
        user_id=current_user["id"],
        image_id=req.image_id,
        mode="general",
        categories=sources,
        mpi_ranks=req.mpi_ranks,
    )


@router.post("/custom", status_code=status.HTTP_201_CREATED)
def start_custom_scan(
    req: CustomScanRequest, current_user: dict = Depends(get_current_user)
):
    if not req.categories:
        raise HTTPException(status_code=400, detail="Select at least one source category.")
    invalid = [c for c in req.categories if c not in VALID_SOURCE_IDS]
    if invalid:
        raise HTTPException(status_code=400, detail=f"Unsupported categories: {invalid}")

    return _execute_mpi_scan(
        user_id=current_user["id"],
        image_id=req.image_id,
        mode="custom",
        categories=list(dict.fromkeys(req.categories)),
        mpi_ranks=req.mpi_ranks,
    )


@router.get("/{scan_id}")
def get_scan(scan_id: str, current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        scan = conn.execute(
            "SELECT * FROM scans WHERE id = ? AND user_id = ?",
            (scan_id, current_user["id"]),
        ).fetchone()
        if not scan:
            raise HTTPException(status_code=404, detail="Scan not found.")
        matches = conn.execute(
            "SELECT * FROM scan_matches WHERE scan_id = ?", (scan_id,)
        ).fetchall()
        details = conn.execute("SELECT details_json FROM scan_details WHERE scan_id = ?", (scan_id,)).fetchone()
    return {"scan": dict(scan), "matches": [dict(m) for m in matches],
            "details": json.loads(details["details_json"]) if details else None}


@router.get("")
def list_scans(current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM scans WHERE user_id = ? ORDER BY created_at DESC", (current_user["id"],))
        return [dict(row) for row in rows]
