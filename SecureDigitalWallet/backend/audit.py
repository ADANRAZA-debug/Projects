"""Tamper-evident hash-linked audit log and verification service."""
import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Optional
from fastapi import APIRouter, Depends

from backend.auth import get_current_user
from backend.database import db_session

GENESIS_HASH = "0" * 64

router = APIRouter(prefix="/api/audit", tags=["audit"])


def _canonical_record_bytes(
    event_type: str, payload_json: str, created_at: str, prev_hash: str
) -> bytes:
    """Deterministic canonical serialization for audit record hashing."""
    canonical = json.dumps(
        {
            "event_type": event_type,
            "payload_json": payload_json,
            "created_at": created_at,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"{prev_hash}||{canonical}".encode("utf-8")


def compute_record_hash(
    event_type: str, payload_json: str, created_at: str, prev_hash: str
) -> str:
    return hashlib.sha256(
        _canonical_record_bytes(event_type, payload_json, created_at, prev_hash)
    ).hexdigest()


def append_audit_record(event_type: str, payload: dict[str, Any], conn=None) -> int:
    """Append a new record to the hash-linked audit_logs table."""
    payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    created_at = datetime.now(timezone.utc).isoformat()

    def _insert(c) -> int:
        last = c.execute(
            "SELECT curr_hash FROM audit_logs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev_hash = last["curr_hash"] if last else GENESIS_HASH
        curr_hash = compute_record_hash(event_type, payload_json, created_at, prev_hash)
        cur = c.execute(
            """
            INSERT INTO audit_logs (event_type, payload_json, prev_hash, curr_hash, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (event_type, payload_json, prev_hash, curr_hash, created_at),
        )
        return cur.lastrowid

    if conn is not None:
        return _insert(conn)

    with db_session() as c:
        c.execute("BEGIN IMMEDIATE")
        return _insert(c)


def verify_audit_chain() -> dict[str, Any]:
    """Verify genesis hash, prev_hash links, and recomputed SHA-256 for all audit records."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, event_type, payload_json, prev_hash, curr_hash, created_at FROM audit_logs ORDER BY id ASC"
        ).fetchall()

    expected_prev = GENESIS_HASH
    for idx, row in enumerate(rows):
        if row["prev_hash"] != expected_prev:
            return {
                "valid": False,
                "status": "TAMPERING DETECTED",
                "total_records": len(rows),
                "first_invalid_id": row["id"],
                "reason": (
                    f"Broken previous_hash link at record {row['id']} (index {idx}): "
                    f"expected {expected_prev[:12]}..., got {row['prev_hash'][:12]}..."
                ),
            }

        recomputed = compute_record_hash(
            row["event_type"],
            row["payload_json"],
            row["created_at"],
            row["prev_hash"],
        )
        if recomputed != row["curr_hash"]:
            return {
                "valid": False,
                "status": "TAMPERING DETECTED",
                "total_records": len(rows),
                "first_invalid_id": row["id"],
                "reason": f"Hash mismatch at record {row['id']}: record content or hash was modified.",
            }
        expected_prev = row["curr_hash"]

    return {
        "valid": True,
        "status": "VALID",
        "total_records": len(rows),
        "first_invalid_id": None,
        "reason": None,
    }


@router.get("/logs")
def get_audit_logs(current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        rows = conn.execute(
            """SELECT id, event_type, payload_json, prev_hash, curr_hash, created_at
               FROM audit_logs WHERE json_extract(CASE WHEN json_valid(payload_json) THEN payload_json END, '$.user_id') = ?
               ORDER BY id DESC LIMIT 100""",
            (current_user["id"],),
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/verify")
def verify_audit_endpoint(current_user: dict = Depends(get_current_user)):
    return verify_audit_chain()
