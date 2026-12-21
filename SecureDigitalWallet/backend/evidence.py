"""Owner-only forensic review, downloadable evidence, and simulated consent."""
import json
import uuid
from datetime import datetime, timezone
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, StrictBool

from backend.audit import append_audit_record, verify_audit_chain
from backend.auth import get_current_user
from backend.config import settings
from backend.database import db_session
from backend.fingerprint import compute_sha256
from backend.integrity import check_original
from backend.storage import decrypt_envelope, encrypt_original
from evidence_engine.pdf_report import render_evidence
from forensic_engine.metadata import inspect_image
from mpi_engine.sources import resolve_candidate


router = APIRouter(prefix="/api/evidence", tags=["evidence"])
NCCIA_PORTAL = "https://complaint.nccia.gov.pk/"
REVIEW_MARGIN_PERCENTAGE_POINTS = 5
MAX_PACKAGE_IMAGE_BYTES = 32 * 1024 * 1024
TRUSTED_CLASSIFIER_SOURCES = {"kaggle_hmac_v1", "automatic_provider"}


def latest_classifier(conn, scan_id):
    return conn.execute(
        """SELECT g.gpu_device, d.telemetry_json FROM gpu_jobs g JOIN gpu_job_details d ON d.job_id = g.id
           WHERE g.scan_id = ? AND g.status = 'completed'
           AND json_extract(d.telemetry_json, '$.reference_check') IS NULL
           ORDER BY g.completed_at DESC, g.id DESC LIMIT 1""", (scan_id,),
    ).fetchone()


def gather_evidence(scan_id, owner):
    with db_session() as conn:
        scan = conn.execute("SELECT * FROM scans WHERE id = ? AND user_id = ?", (scan_id, owner)).fetchone()
        if not scan:
            raise HTTPException(404, "Scan not found.")
        image = conn.execute("SELECT * FROM images WHERE id = ?", (scan["image_id"],)).fetchone()
        image_verification = check_original(image, conn)
        details = conn.execute("SELECT details_json FROM scan_details WHERE scan_id = ?", (scan_id,)).fetchone()
        rows = conn.execute("SELECT * FROM scan_matches WHERE scan_id = ? ORDER BY source_category, source_ref", (scan_id,)).fetchall()
        gpu = latest_classifier(conn, scan_id)
        reference_job = conn.execute(
            """SELECT g.gpu_device, d.telemetry_json FROM gpu_jobs g JOIN gpu_job_details d ON d.job_id = g.id
               WHERE g.scan_id = ? AND g.status = 'completed'
               AND json_extract(d.telemetry_json, '$.reference_check') IS NOT NULL
               ORDER BY g.completed_at DESC, g.id DESC LIMIT 1""",
            (scan_id,),
        ).fetchone()
        audit = conn.execute(
            """SELECT id, event_type, prev_hash, curr_hash, created_at FROM audit_logs
               WHERE json_extract(CASE WHEN json_valid(payload_json) THEN payload_json END, '$.user_id') = ? AND
                 (json_extract(CASE WHEN json_valid(payload_json) THEN payload_json END, '$.scan_id') = ?
                  OR json_extract(CASE WHEN json_valid(payload_json) THEN payload_json END, '$.image_id') = ?)
               ORDER BY id""",
            (owner, scan_id, image["id"]),
        ).fetchall()

    integrity = image_verification["receipt"]["status"]
    if not image_verification["intact"] and integrity in ("SEALED", "LEGACY_UNSEALED"):
        integrity = "MODIFIED"

    sources = json.loads(details["details_json"])["source_statuses"] if details else []
    gpu_telemetry = json.loads(gpu["telemetry_json"] or "{}") if gpu else {}
    threshold = gpu_telemetry.get("threshold")
    recovered_candidates = set(gpu_telemetry.get("recovered_candidates", []))
    reference_check = json.loads(reference_job["telemetry_json"])["reference_check"] if reference_job else None
    candidates, thumbnails = [], {}
    for row in rows:
        match = json.loads(row["metadata_json"] or "{}")
        digest = match.get("candidate_sha256")
        verified = False
        if digest:
            try:
                _, candidate_bytes = resolve_candidate(row["source_category"], row["source_ref"], owner)
                verified = compute_sha256(candidate_bytes) == digest
            except (OSError, ValueError, InvalidTag):
                pass
        metadata = {"status": "pending GPU analysis", "flags": []}
        reference_result = reference_check["scores"].get(row["id"]) if reference_check else None
        if (gpu and row["deepfake_model"]) or reference_result:
            metadata = inspect_image(candidate_bytes) if verified else {
                "status": "unverified candidate", "flags": ["Candidate bytes could not be verified against the scan."],
            }
            if verified:
                thumbnails[row["id"]] = candidate_bytes
        score = row["deepfake_score"]
        recovered_alignment = row["id"] in recovered_candidates
        review_recommended = recovered_alignment or (
            score is not None and threshold is not None
            and abs(score - threshold) <= REVIEW_MARGIN_PERCENTAGE_POINTS
        )
        reference = None
        if reference_result:
            cosine = reference_result["cosine"]
            if not image_verification["intact"] or reference_check["sha256"] != image["sha256"] or not verified:
                cosine, label = None, "Evidence integrity could not be verified"
            elif reference_result["status"] == "scene_unverified":
                label = "Same scene unverified · face comparison skipped"
            elif cosine is None:
                label = "Unreadable image" if reference_result["status"] == "unreadable" else "No supported face pair"
            else:
                label = "Face mismatch · manual review" if cosine < reference_check["threshold"] else "Faces consistent"
            reference = {"cosine": cosine, "label": label, "threshold": reference_check["threshold"],
                         "model": reference_check["model"], "device": reference_job["gpu_device"]}
        candidates.append({
            "id": row["id"], "source_category": row["source_category"], "source_ref": row["source_ref"],
            "source_url": match.get("source_url"), "is_simulated": match.get("is_simulated", True),
            "collected_at": match.get("collected_at", row["created_at"]), "sha256": digest,
            "similarity": row["similarity_score"], "exact": bool(row["is_exact_match"]), "rank": row["mpi_rank"],
            "score": score, "label": row["deepfake_label"], "model": row["deepfake_model"],
            "review_recommended": review_recommended, "reference": reference,
            "recovered_alignment": recovered_alignment,
            "forensics": metadata, "verified": verified,
        })

    outcome = "Candidates matched" if candidates else "No qualifying match in the available sources"
    if sources and not any(source["available"] for source in sources):
        outcome = "All selected sources inaccessible"
    return {
        "scan_id": scan_id, "mode": scan["mode"], "created_at": scan["created_at"], "outcome": outcome,
        "image": {**{key: image[key] for key in ("filename", "sha256", "phash")}, "integrity": integrity},
        "gpu_state": "Worker-reported GPU: " + (gpu or reference_job)["gpu_device"] if gpu or reference_job else (
            "Awaiting GPU results" if candidates else "No candidates for GPU analysis"),
        "threshold": threshold, "sources": sources, "candidates": candidates,
        "classifier_provenance": gpu_telemetry.get("result_provenance", "legacy_unverified") if gpu else None,
        "audit_status": verify_audit_chain()["status"], "audit_events": [dict(row) for row in audit],
    }, thumbnails


@router.get("/scans/{scan_id}/review")
def review_scan(scan_id: str, current_user: dict = Depends(get_current_user)):
    return gather_evidence(scan_id, current_user["id"])[0]


def evidence_intact(snapshot):
    return (snapshot["image"]["integrity"] in ("SEALED", "LEGACY_UNSEALED")
            and snapshot["audit_status"] == "VALID"
            and all(candidate["verified"] for candidate in snapshot["candidates"]))


@router.post("/scans/{scan_id}/reports", status_code=201)
def prepare_report(scan_id: str, current_user: dict = Depends(get_current_user)):
    owner = current_user["id"]
    snapshot_started_at = datetime.now(timezone.utc).isoformat()
    snapshot, thumbnails = gather_evidence(scan_id, owner)
    report_id = str(uuid.uuid4())
    pdf = render_evidence(snapshot, thumbnails)
    digest = compute_sha256(pdf)
    if not evidence_intact(snapshot):
        status = "preview_integrity_failed"
    elif any(not candidate["model"] for candidate in snapshot["candidates"]):
        status = "preview_pending_gpu"
    elif snapshot["candidates"] and snapshot["classifier_provenance"] not in TRUSTED_CLASSIFIER_SOURCES:
        status = "preview_unverified_gpu"
    elif snapshot["candidates"] and all(candidate["score"] is None for candidate in snapshot["candidates"]):
        status = "preview_unscored_gpu"
    else:
        status = "ready_for_review"
    with db_session() as conn:
        conn.execute(
            "INSERT INTO nccia_reports VALUES (?, ?, ?, 0, ?, ?, ?)",
            (report_id, scan_id, owner, f"database:{report_id}", status, snapshot_started_at),
        )
        conn.execute("INSERT INTO report_documents VALUES (?, ?, ?)", (report_id, encrypt_original(report_id, pdf), digest))
        append_audit_record("EVIDENCE_PREPARED", {
            "user_id": owner, "scan_id": scan_id, "report_id": report_id, "pdf_sha256": digest,
        }, conn=conn)
    return {"report_id": report_id, "pdf_sha256": digest, "ready_for_review": status == "ready_for_review",
            "status": status, "package_path": f"/api/evidence/reports/{report_id}/package",
            "download_path": f"/api/evidence/reports/{report_id}/pdf"}


@router.get("/reports/{report_id}/pdf")
def download_pdf(report_id: str, current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        row = conn.execute(
            """SELECT d.* FROM report_documents d JOIN nccia_reports r ON r.id = d.report_id
               WHERE r.id = ? AND r.user_id = ?""", (report_id, current_user["id"]),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Report not found.")
    try:
        pdf = decrypt_envelope(report_id, row["encrypted_pdf"])
    except (ValueError, InvalidTag) as exc:
        raise HTTPException(409, "Evidence integrity check failed.") from exc
    if compute_sha256(pdf) != row["sha256"]:
        raise HTTPException(409, "Evidence integrity check failed.")
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="evidence-{report_id}.pdf"',
        "Cache-Control": "no-store",
    })


@router.get("/reports/{report_id}/package")
def download_package(report_id: str, current_user: dict = Depends(get_current_user)):
    owner = current_user["id"]
    pdf = download_pdf(report_id, current_user).body
    with db_session() as conn:
        report = conn.execute("SELECT scan_id, created_at FROM nccia_reports WHERE id = ? AND user_id = ?",
                              (report_id, owner)).fetchone()
        if report is None:
            raise HTTPException(404, "Report not found.")
        if conn.execute("SELECT 1 FROM gpu_jobs WHERE scan_id = ? AND status = 'completed' AND completed_at > ?",
                        (report["scan_id"], report["created_at"])).fetchone():
            raise HTTPException(409, "GPU evidence changed. Prepare a fresh PDF before downloading the package.")
    snapshot, candidates = gather_evidence(report["scan_id"], owner)
    if not evidence_intact(snapshot):
        raise HTTPException(409, "Evidence integrity must pass before downloading the package.")
    buffer = SpooledTemporaryFile(max_size=1024 * 1024, dir=settings.PRIVATE_EVIDENCE_DIR)
    try:
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            archive.writestr("evidence.pdf", pdf)
            entries = []
            total_image_bytes = 0
            for index, candidate in enumerate(snapshot["candidates"], start=1):
                if candidate["id"] not in candidates:
                    continue
                kind, payload = resolve_candidate(candidate["source_category"], candidate["source_ref"], owner)
                if compute_sha256(payload) != candidate["sha256"]:
                    raise HTTPException(409, "A candidate changed while preparing the package.")
                total_image_bytes += len(payload)
                if total_image_bytes > MAX_PACKAGE_IMAGE_BYTES:
                    raise HTTPException(413, "Full-resolution evidence exceeds 32 MiB. Download the PDF or narrow the scan.")
                path = f"candidates/{index}.{kind}"
                archive.writestr(path, payload)
                entries.append({"file": path, "sha256": candidate["sha256"], "source_ref": candidate["source_ref"]})
            archive.writestr("manifest.json", json.dumps({"pdf_sha256": compute_sha256(pdf), "candidates": entries}, indent=2))
        with db_session() as conn:
            if conn.execute("SELECT 1 FROM gpu_jobs WHERE scan_id = ? AND status = 'completed' AND completed_at > ?",
                            (report["scan_id"], report["created_at"])).fetchone():
                raise HTTPException(409, "GPU evidence changed. Prepare a fresh PDF before downloading the package.")
        buffer.seek(0)
    except (OSError, ValueError, InvalidTag) as exc:
        buffer.close()
        raise HTTPException(409, "A candidate is unavailable. Review the current evidence.") from exc
    except BaseException:
        buffer.close()
        raise

    def chunks():
        with buffer:
            yield from iter(lambda: buffer.read(64 * 1024), b"")

    return StreamingResponse(chunks(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="evidence-{report_id}.zip"', "Cache-Control": "no-store",
    })


class Consent(BaseModel):
    reviewed: StrictBool
    consent: StrictBool
    pdf_sha256: str


@router.post("/reports/{report_id}/consent")
def record_consent(report_id: str, request: Consent, current_user: dict = Depends(get_current_user)):
    owner = current_user["id"]
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """SELECT r.*, d.sha256, d.encrypted_pdf FROM nccia_reports r JOIN report_documents d ON d.report_id = r.id
               WHERE r.id = ? AND r.user_id = ?""", (report_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Report not found.")
        if row["status"] == "preview_integrity_failed":
            raise HTTPException(409, "Evidence integrity must pass before handoff.")
        if row["status"] not in {"ready_for_review", "simulated_handoff"}:
            raise HTTPException(409, "Run automatic GPU classification and prepare a new PDF before handoff.")
        if not request.reviewed or not request.consent or request.pdf_sha256 != row["sha256"]:
            raise HTTPException(400, "Review the matching PDF and explicitly confirm simulated handoff.")
        if not row["consent_given"]:
            newer_result = conn.execute(
                "SELECT 1 FROM gpu_jobs WHERE scan_id = ? AND status = 'completed' AND completed_at > ? LIMIT 1",
                (row["scan_id"], row["created_at"]),
            ).fetchone()
            if newer_result:
                raise HTTPException(409, "GPU evidence changed. Prepare and review a new PDF before handoff.")
            matches = conn.execute("SELECT deepfake_score FROM scan_matches WHERE scan_id = ?",
                                   (row["scan_id"],)).fetchall()
            if matches:
                classifier = latest_classifier(conn, row["scan_id"])
                provenance = json.loads(classifier["telemetry_json"] or "{}").get("result_provenance") if classifier else None
                if provenance not in TRUSTED_CLASSIFIER_SOURCES or all(match["deepfake_score"] is None for match in matches):
                    raise HTTPException(409, "Authenticated classifier scores are required for handoff.")
            try:
                pdf = decrypt_envelope(report_id, row["encrypted_pdf"])
            except (ValueError, InvalidTag) as exc:
                raise HTTPException(409, "Evidence integrity check failed.") from exc
            if compute_sha256(pdf) != row["sha256"] or not evidence_intact(gather_evidence(row["scan_id"], owner)[0]):
                raise HTTPException(409, "Evidence integrity check failed.")
            conn.execute(
                "UPDATE nccia_reports SET consent_given = 1, status = 'simulated_handoff' WHERE id = ?",
                (report_id,),
            )
            append_audit_record("NCCIA_SIMULATED_HANDOFF", {
                "user_id": owner, "report_id": report_id, "scan_id": row["scan_id"], "pdf_sha256": row["sha256"],
            }, conn=conn)
    return {"status": "simulated_handoff", "official_portal": NCCIA_PORTAL}
