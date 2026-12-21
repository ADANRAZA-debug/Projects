"""Portable GPU jobs using authorized corpus candidates bound to their MPI fingerprints."""
import io
import json
import math
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import PurePosixPath
from threading import Lock
from typing import Literal
from cryptography.exceptions import InvalidTag

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StrictBool

from backend.audit import append_audit_record
from backend.auth import get_current_user
from backend import colab_gpu, colab_login, kaggle_gpu, local_gpu
from backend.database import db_session
from backend.fingerprint import compute_sha256
from backend.integrity import check_original
from backend.storage import read_original
from forensic_engine.detector_spec import (
    FACE_SWAP_MODEL, FACE_SWAP_REVISION, GEND_MODEL, GEND_MULTIVIEW_CONTEXTS, GEND_MULTIVIEW_CUTOFF,
    GEND_GRACE_VIDEO_CUTOFF, GEND_GRACE_VIDEO_POLICY, GEND_MULTIVIEW_POLICIES,
    GEND_RECOVERY_POLICY, GEND_REVISION, GRACE_REVISION, GRACE_WEIGHTS_SHA256,
    DINO_REVISION, DINO_WEIGHTS_SHA256, STILL_PHOTO_POLICY, GEND_DINO_RESCUE_POLICY, GEND_REVIEW_POLICY,
    GEND_DEEPGUARD_POLICY, FACE_SWAP_WEIGHTS_SHA256, deepguard_corroborated_score,
    GEND_DEEPGUARD_CONTEXT_POLICY, GEND_CONSENSUS_POLICY, GEND_PAIRED_POLICY,
    aggregate_gend_views, combine_still_photo_scores, combine_video_scores, corroborated_gend_score, reviewed_gend_score,
    LEGACY_MODEL, LEGACY_REVISION, REFERENCE_MODEL, REFERENCE_REVISION,
    REFERENCE_SCENE_CHECK, REFERENCE_SCENE_CUTOFF,
)
from mpi_engine.sources import resolve_candidate


router = APIRouter(prefix="/api/gpu-jobs", tags=["gpu-jobs"])
MODEL_NAME = LEGACY_MODEL
RESULTS_MEMBER = "gpu_results/results.json"
MAX_RESULTS_BYTES = 2 * 1024 * 1024
colab_slot = Lock()
connection_lock = Lock()
connection_snapshot = (0.0, {})
active_colab_job = None


class ExportJobRequest(BaseModel):
    scan_id: str
    detector: Literal["general", "face_swap", "gend", "gend_grace", "still_photo", "gend_rescue", "gend_review",
                      "gend_deepguard", "gend_context", "gend_consensus", "gend_paired", "reference"] = "general"
    include_original: StrictBool = False
    authorize_processing: StrictBool = False
    decision_threshold: float | None = Field(default=None, ge=0, le=100, strict=True, allow_inf_nan=False)


class AutomaticJobRequest(ExportJobRequest):
    operation_id: uuid.UUID | None = None
    public_research_inputs: StrictBool = False


@router.post("/export")
def export_gpu_job(req: ExportJobRequest, current_user: dict = Depends(get_current_user)):
    if req.detector in ("gend_rescue", "gend_review", "gend_deepguard", "gend_context", "gend_consensus", "gend_paired"):
        raise HTTPException(400, "Choose Run GPU Scan for corroborated GenD detection.")
    job_id, archive = build_gpu_job(req, current_user)
    return StreamingResponse(archive, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="gpu_job_{job_id}.zip"',
        "X-GPU-Job-Id": job_id,
    })


def build_gpu_job(req, current_user, *, remote=False, job_id=None):
    if req.detector == "reference" and req.decision_threshold is not None:
        raise HTTPException(400, "Face comparison uses its own fixed cosine cutoff.")
    reference = None
    with db_session() as conn:
        scan = conn.execute(
            "SELECT id, image_id FROM scans WHERE id = ? AND user_id = ?",
            (req.scan_id, current_user["id"]),
        ).fetchone()
        if not scan:
            raise HTTPException(404, "Scan not found.")
        matches = conn.execute(
            "SELECT * FROM scan_matches WHERE scan_id = ? ORDER BY source_category, source_ref", (req.scan_id,)
        ).fetchall()
        if req.detector == "reference":
            if not req.include_original:
                raise HTTPException(400, "Confirm that the reference export includes your original.")
            image = conn.execute("SELECT * FROM images WHERE id = ? AND user_id = ?",
                                 (scan["image_id"], current_user["id"])).fetchone()
            if not image or not check_original(image, conn)["intact"]:
                raise HTTPException(409, "The original must pass vault integrity verification.")
            try:
                reference = read_original(image)
            except (OSError, ValueError, InvalidTag) as exc:
                raise HTTPException(409, "The original is unavailable.") from exc
            if compute_sha256(reference) != image["sha256"]:
                raise HTTPException(409, "The original changed while exporting the job.")

    if not matches:
        raise HTTPException(400, "No qualifying candidates to export.")
    if not req.authorize_processing and any(
        not json.loads(match["metadata_json"] or "{}").get("is_simulated", True) for match in matches
    ):
        raise HTTPException(400, "Confirm that the archive will contain readable copies of authorized candidate images.")

    job_id = job_id or str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    manifest = {"job_id": job_id, "exported_at": now, "candidates": []}
    if req.decision_threshold is not None:
        manifest["decision_threshold"] = req.decision_threshold
    if not remote:
        manifest["scan_id"] = req.scan_id
    else:
        manifest["automatic_colab"] = True
        manifest["requested_detector"] = req.detector
    if req.detector == "general":
        manifest.update(model_name=LEGACY_MODEL, model_revision=LEGACY_REVISION)
    elif req.detector == "face_swap":
        manifest.update(model_name=FACE_SWAP_MODEL, model_revision=FACE_SWAP_REVISION)
    elif req.detector in ("gend", "gend_rescue", "gend_review", "gend_deepguard", "gend_context", "gend_consensus", "gend_paired"):
        manifest.update(model_name=GEND_MODEL, model_revision=GEND_REVISION, threshold=GEND_MULTIVIEW_CUTOFF,
                        gend_policy=GEND_RECOVERY_POLICY)
        if req.detector == "gend_rescue":
            manifest.update(gend_policy=GEND_DINO_RESCUE_POLICY, dino_revision=DINO_REVISION)
        elif req.detector == "gend_review":
            manifest.update(gend_policy=GEND_REVIEW_POLICY, dino_revision=DINO_REVISION, grace_revision=GRACE_REVISION)
        elif req.detector in ("gend_deepguard", "gend_context", "gend_consensus", "gend_paired"):
            policy = {"gend_deepguard": GEND_DEEPGUARD_POLICY, "gend_context": GEND_DEEPGUARD_CONTEXT_POLICY,
                      "gend_consensus": GEND_CONSENSUS_POLICY, "gend_paired": GEND_PAIRED_POLICY}[req.detector]
            manifest.update(gend_policy=policy, dino_revision=DINO_REVISION, grace_revision=GRACE_REVISION,
                            deepguard_revision=FACE_SWAP_REVISION)
    elif req.detector in ("gend_grace", "still_photo"):
        manifest.update(model_name=GEND_MODEL, model_revision=GEND_REVISION, threshold=GEND_GRACE_VIDEO_CUTOFF,
                        gend_policy=GEND_GRACE_VIDEO_POLICY, grace_revision=GRACE_REVISION)
        if req.detector == "still_photo":
            manifest.update(gend_policy=STILL_PHOTO_POLICY, dino_revision=DINO_REVISION)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        if reference is not None:
            manifest.update(model_name=REFERENCE_MODEL, model_revision=REFERENCE_REVISION,
                            reference_sha256=image["sha256"], cosine_threshold=REFERENCE_SCENE_CUTOFF,
                            scene_check=REFERENCE_SCENE_CHECK)
            zf.writestr("gpu_job/reference/original", reference)
        for match in matches:
            stored = json.loads(match["metadata_json"] or "{}")
            if not stored.get("candidate_sha256"):
                raise HTTPException(409, "Run a new scan to obtain verified candidate images.")
            try:
                kind, data = resolve_candidate(match["source_category"], match["source_ref"], current_user["id"])
            except (OSError, ValueError, InvalidTag) as exc:
                raise HTTPException(409, "A matched source is unavailable. Run a fresh scan.") from exc
            digest = compute_sha256(data)
            if digest != stored["candidate_sha256"]:
                raise HTTPException(409, "Candidate bytes changed after the scan.")
            filename = f"{match['id']}.{kind}"
            candidate = {
                "candidate_id": match["id"], "filename": filename, "sha256": digest,
            }
            if not remote:
                candidate.update({
                    "source_category": match["source_category"], "source_ref": match["source_ref"],
                    "similarity_score": match["similarity_score"],
                })
            manifest["candidates"].append(candidate)
            zf.writestr(f"gpu_job/images/{filename}", data)
            if remote and archive.tell() > colab_gpu.MAX_INPUT_BYTES:
                raise HTTPException(413, "This job exceeds the automatic Colab input size limit.")
        zf.writestr("gpu_job/manifest.json", json.dumps(manifest, indent=2))
    if remote and archive.tell() > colab_gpu.MAX_INPUT_BYTES:
        raise HTTPException(413, "This job exceeds the automatic Colab input size limit.")

    with db_session() as conn:
        conn.execute(
            "INSERT INTO gpu_jobs (id, scan_id, status, created_at) VALUES (?, ?, ?, ?)",
            (job_id, req.scan_id, "running" if remote else "exported", now),
        )
        conn.execute("INSERT INTO gpu_job_details (job_id, manifest_json) VALUES (?, ?)", (job_id, json.dumps(manifest)))
        append_audit_record("GPU_JOB_AUTOMATIC_STARTED" if remote else "GPU_JOB_EXPORTED", {
            "user_id": current_user["id"], "job_id": job_id, "scan_id": req.scan_id, "candidate_count": len(matches),
            **({"model": REFERENCE_MODEL, "reference_sha256": manifest["reference_sha256"]}
               if reference is not None else {}),
        }, conn=conn)
    archive.seek(0)
    return job_id, archive


def gpu_provider():
    if local_gpu.configured():
        return local_gpu, "Local NVIDIA GPU"
    if kaggle_gpu.configured():
        return kaggle_gpu, "Kaggle GPU"
    return colab_gpu, "Google Colab"


def cached_connection(*, reconnect=False):
    global connection_snapshot
    with connection_lock:
        at, status = connection_snapshot
        if reconnect or not status or time.monotonic() - at >= 20:
            provider, name = gpu_provider()
            status = {**provider.connection_status(verify_cuda=reconnect),
                      "provider": name, "configured": provider.configured()}
            connection_snapshot = (time.monotonic(), status)
        return status


@router.get("/automatic/status")
def automatic_gpu_status(scan_id: str | None = None, current_user: dict = Depends(get_current_user)):
    provider, name = gpu_provider()
    if active := active_colab_job:
        _, _, owner, stage = active
        status = {"state": "Processing", "message": stage if owner == current_user["id"] else "The GPU is busy."}
    else:
        status = cached_connection()
    job = None
    if scan_id:
        with db_session() as conn:
            row = conn.execute(
                """SELECT g.id, g.status FROM gpu_jobs g JOIN scans s ON s.id = g.scan_id
                   JOIN gpu_job_details d ON d.job_id = g.id
                   WHERE s.user_id = ? AND s.id = ? AND json_extract(d.manifest_json, '$.automatic_colab') = 1
                   ORDER BY g.created_at DESC LIMIT 1""", (current_user["id"], scan_id),
            ).fetchone()
        job = dict(row) if row else None
    return {**status, "configured": provider.configured(), "provider": name, "job": job}


@router.post("/automatic/reconnect")
def reconnect_gpu(current_user: dict = Depends(get_current_user)):
    if not colab_slot.acquire(blocking=False):
        raise HTTPException(409, "A Colab GPU job is already running.")
    try:
        return cached_connection(reconnect=True)
    finally:
        colab_slot.release()


@router.post("/automatic/google-login")
def authorize_google_gpu(request: Request, current_user: dict = Depends(get_current_user)):
    local_hosts = {"127.0.0.1", "::1", "localhost"}
    if (not request.client or request.client.host not in local_hosts or request.url.hostname not in local_hosts
            or request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"):
        raise HTTPException(403, "Open the wallet directly on localhost to start Chrome sign-in.")
    if gpu_provider()[0] is not colab_gpu or not colab_gpu.configured():
        raise HTTPException(409, "Google sign-in requires an approved Colab GPU allocation.")
    if not colab_slot.acquire(blocking=False):
        raise HTTPException(409, "The GPU is busy or Google sign-in is already open.")
    try:
        status = cached_connection()
        if not status.get("authorization_required"):
            return status
        colab_login.open_google_login()
        return cached_connection(reconnect=True)
    except colab_login.LoginError as exc:
        raise HTTPException(502, str(exc)) from None
    finally:
        colab_slot.release()


def existing_operation(job_id, req, owner):
    with db_session() as conn:
        row = conn.execute(
            """SELECT g.scan_id, g.status, s.user_id, d.manifest_json
               FROM gpu_jobs g JOIN scans s ON s.id = g.scan_id
               JOIN gpu_job_details d ON d.job_id = g.id WHERE g.id = ?""", (job_id,),
        ).fetchone()
    if row is None:
        return None
    manifest = json.loads(row["manifest_json"])
    if (row["user_id"] != owner or row["scan_id"] != req.scan_id or not manifest.get("automatic_colab")):
        raise HTTPException(409, "This job ID is already in use.")
    if manifest.get("requested_detector") != req.detector:
        raise HTTPException(409, "This job ID already belongs to another detector.")
    if manifest.get("decision_threshold") != req.decision_threshold:
        raise HTTPException(409, "This job ID already belongs to a different classification cutoff.")
    if row["status"] == "completed":
        return {"job_id": job_id, "status": "completed", "imported_count": len(manifest["candidates"])}
    if row["status"] == "running":
        return {"job_id": job_id, "status": "running"}
    raise HTTPException(409, "That GPU job ended without results. Reconnect if needed and start a new GPU job.")


@router.post("/automatic/run")
def run_automatic_gpu(req: AutomaticJobRequest, current_user: dict = Depends(get_current_user)):
    global active_colab_job, connection_snapshot
    provider, provider_name = gpu_provider()
    if not provider.configured():
        raise HTTPException(503, "Configure a Kaggle GPU account, approved Colab runtime, or local NVIDIA GPU first.")
    if not req.authorize_processing:
        raise HTTPException(400, f"Confirm permission to process this job on {provider_name}.")
    if provider is kaggle_gpu and (not req.public_research_inputs or req.detector == "reference" or req.include_original):
        raise HTTPException(400, "Kaggle batches require redistributable research or synthetic inputs and a candidate-only detector.")
    operation = str(req.operation_id or uuid.uuid4())
    owner = current_user["id"]
    if existing := existing_operation(operation, req, owner):
        return existing
    if not colab_slot.acquire(blocking=False):
        raise HTTPException(409, "A Colab GPU job is already running. Wait for it to finish.")
    job_id = None

    def progress(stage):
        global active_colab_job
        active_colab_job = (operation, req.scan_id, owner, stage)

    try:
        if existing := existing_operation(operation, req, owner):
            return existing
        progress("Preparing verified candidate files")
        job_id, archive = build_gpu_job(req, current_user, remote=True, job_id=operation)
        result = provider.run_job(archive.getvalue(), req.detector, MAX_RESULTS_BYTES, progress)
        progress("Verifying and importing results")
        return apply_gpu_results(job_id, result, current_user, automatic=True,
                                 provenance="kaggle_hmac_v1" if provider is kaggle_gpu else "automatic_provider")
    except colab_gpu.ColabError as exc:
        connection_snapshot = (time.monotonic(), {
            "state": exc.status, "message": str(exc), "authorization_required": exc.authorization_required,
        })
        raise HTTPException(502, str(exc)) from exc
    finally:
        try:
            if job_id:
                with db_session() as conn:
                    failed = conn.execute("UPDATE gpu_jobs SET status = 'failed' WHERE id = ? AND status = 'running'",
                                          (job_id,)).rowcount
                    if failed:
                        append_audit_record("GPU_JOB_AUTOMATIC_FAILED", {
                            "user_id": current_user["id"], "job_id": job_id, "scan_id": req.scan_id,
                        }, conn=conn)
        finally:
            active_colab_job = None
            colab_slot.release()


def mark_interrupted_colab_jobs():
    """A restarted single-process wallet cannot safely resend an in-flight GPU job."""
    with db_session() as conn:
        conn.execute(
            """UPDATE gpu_jobs SET status = 'failed' WHERE status = 'running' AND id IN
               (SELECT job_id FROM gpu_job_details WHERE json_extract(manifest_json, '$.automatic_colab') = 1)"""
        )


def unique_result_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate GPU result field.")
    return fields


def read_results(raw: bytes) -> dict:
    if len(raw) > MAX_RESULTS_BYTES:
        raise HTTPException(413, "GPU result archive exceeds the size limit.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for name in archive.namelist():
                relative = PurePosixPath(name)
                if relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name:
                    raise HTTPException(400, "Unsafe path in ZIP archive.")
            if archive.namelist() != [RESULTS_MEMBER]:
                raise HTTPException(400, "Expected one results.json file in the GPU archive.")
            if archive.getinfo(RESULTS_MEMBER).file_size > MAX_RESULTS_BYTES:
                raise HTTPException(413, "GPU result document exceeds the size limit.")
            results = json.loads(archive.read(RESULTS_MEMBER), object_pairs_hook=unique_result_fields)
    except (zipfile.BadZipFile, ValueError, RuntimeError, NotImplementedError) as exc:
        raise HTTPException(400, "Invalid GPU results ZIP or JSON.") from exc
    if not isinstance(results, dict):
        raise HTTPException(400, "GPU results must be a JSON object.")
    return results


def valid_score(value):
    return type(value) in (int, float) and 0 <= value <= 100 and math.isfinite(value)


def validate_cuda_evidence(result, model):
    report = result.get("runtime_evidence")
    if (not isinstance(report, dict) or report.get("device") != result["gpu_device"]
            or not all(isinstance(report.get(key), str) and report[key].strip()
                       for key in ("cuda", "torch", "nvidia_smi"))
            or report["device"] not in report["nvidia_smi"]
            or not isinstance(report.get("compute_capability"), list)
            or len(report["compute_capability"]) != 2
            or not all(type(part) is int and part >= 0 for part in report["compute_capability"])):
        raise HTTPException(400, "The automatic result did not include consistent NVIDIA CUDA evidence.")
    if model == LEGACY_MODEL:
        cuda = result.get("cuda")
        timings = result.get("benchmark")
        scored = {row.get("candidate_id") for row in result["results"]
                  if isinstance(row, dict) and isinstance(row.get("candidate_id"), str)
                  and row.get("deepfake_score") is not None}
        if (not isinstance(cuda, dict) or cuda.get("grid") != [14, 14] or cuda.get("block") != [16, 16]
                or not isinstance(timings, list)):
            raise HTTPException(400, "The classifier did not report its expected custom CUDA launch.")
        seen = set()
        for item in timings:
            gpu = item.get("gpu") if isinstance(item, dict) else None
            candidate = item.get("candidate_id") if isinstance(item, dict) else None
            if not isinstance(candidate, str) or candidate in seen or not isinstance(gpu, dict) or not all(
                type(gpu.get(key)) in (float, int) and 0 < gpu[key] < 1e9
                for key in ("kernel_ms", "inference_ms", "h2d_ms", "d2h_ms")
            ):
                raise HTTPException(400, "The classifier returned invalid CUDA timing evidence.")
            seen.add(candidate)
        if seen != scored:
            raise HTTPException(400, "The classifier did not report CUDA timings for every scored candidate.")


@router.post("/import/{job_id}")
async def import_gpu_results(job_id: str, file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    return apply_gpu_results(job_id, await file.read(MAX_RESULTS_BYTES + 1), current_user)


def apply_gpu_results(job_id, raw, current_user, *, automatic=False, provenance="manual_unverified"):
    result = read_results(raw)
    if result.get("job_id") != job_id:
        raise HTTPException(400, "Job ID mismatch in results.json.")
    items = result.get("results")
    threshold = result.get("threshold")
    device = result.get("gpu_device")
    if not isinstance(items, list) or not isinstance(device, str) or not device.strip():
        raise HTTPException(400, "GPU device and candidate results are required.")

    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute(
            """SELECT g.*, d.manifest_json FROM gpu_jobs g JOIN scans s ON g.scan_id = s.id
               LEFT JOIN gpu_job_details d ON d.job_id = g.id WHERE g.id = ? AND s.user_id = ?""",
            (job_id, current_user["id"]),
        ).fetchone()
        if not job:
            raise HTTPException(404, "GPU job not found.")
        if job["status"] == "completed":
            raise HTTPException(409, "Results already imported for this job.")
        if job["status"] != ("running" if automatic else "exported"):
            raise HTTPException(409, "Results cannot be imported in this job's current state.")
        if not job["manifest_json"]:
            raise HTTPException(409, "Export a fresh job from a verified scan.")
        manifest = json.loads(job["manifest_json"])
        decision_threshold = manifest.get("decision_threshold", threshold)
        model = manifest.get("model_name", LEGACY_MODEL)
        revision = manifest.get("model_revision")
        if revision is not None and result.get("model_revision") != revision:
            raise HTTPException(400, "Results used a different classifier revision than the job.")
        if automatic:
            validate_cuda_evidence(result, model)
        reference_results = model == REFERENCE_MODEL
        policy = manifest.get("gend_policy") if model == GEND_MODEL else None
        still_photo = policy == STILL_PHOTO_POLICY
        rescue = policy == GEND_DINO_RESCUE_POLICY
        view_consensus = policy == GEND_CONSENSUS_POLICY
        paired_review = policy == GEND_PAIRED_POLICY
        context_review = policy == GEND_DEEPGUARD_CONTEXT_POLICY or view_consensus or paired_review
        deepguard_review = policy == GEND_DEEPGUARD_POLICY or context_review
        review = policy == GEND_REVIEW_POLICY or deepguard_review
        uses_dino = still_photo or rescue or review
        detector = {GEND_PAIRED_POLICY: "gend_paired", GEND_CONSENSUS_POLICY: "gend_consensus", GEND_DEEPGUARD_CONTEXT_POLICY: "gend_context", GEND_DEEPGUARD_POLICY: "gend_deepguard",
                    GEND_REVIEW_POLICY: "gend_review", GEND_DINO_RESCUE_POLICY: "gend_rescue"}.get(policy)
        if (rescue or review) and (not automatic or manifest.get("requested_detector") != detector):
            raise HTTPException(400, "GenD corroboration requires an automatic GPU job.")
        combined = policy == GEND_GRACE_VIDEO_POLICY or still_photo
        uses_grace = combined or review
        model_label = model + {
            GEND_PAIRED_POLICY: " + GRACE + DINOv3 + DeepGuard (paired review)",
            GEND_CONSENSUS_POLICY: " + GRACE + DINOv3 + DeepGuard (view agreement)",
            GEND_DEEPGUARD_CONTEXT_POLICY: " + GRACE + DINOv3 + DeepGuard context review",
            GEND_DEEPGUARD_POLICY: " + GRACE + DINOv3 + DeepGuard corroboration",
            GEND_REVIEW_POLICY: " + GRACE + DINOv3 corroboration",
            GEND_DINO_RESCUE_POLICY: " + DINOv3 corroboration",
            STILL_PHOTO_POLICY: " + GRACE + DINOv3",
            GEND_GRACE_VIDEO_POLICY: " + GRACE",
        }.get(policy, "")
        if uses_grace and (result.get("grace_revision") != manifest.get("grace_revision")
                         or result.get("grace_weights_sha256") != GRACE_WEIGHTS_SHA256):
            raise HTTPException(400, "Results used a different GRACE checkpoint than the job.")
        if uses_dino and (result.get("dino_revision") != manifest.get("dino_revision")
                             or result.get("dino_weights_sha256") != DINO_WEIGHTS_SHA256):
            raise HTTPException(400, "Results used a different DINOv3 checkpoint than the job.")
        if deepguard_review and (result.get("deepguard_revision") != manifest.get("deepguard_revision")
                                or result.get("deepguard_weights_sha256") != FACE_SWAP_WEIGHTS_SHA256):
            raise HTTPException(400, "Results used a different DeepGuard checkpoint than the job.")
        if reference_results:
            if (result.get("reference_sha256") != manifest["reference_sha256"]
                    or result.get("cosine_threshold") != manifest["cosine_threshold"]):
                raise HTTPException(400, "Reference digest or cosine cutoff does not match the exported job.")
            if result.get("scene_check") != manifest.get("scene_check"):
                raise HTTPException(400, "Same-scene check does not match the exported job. Use the current notebook.")
        elif not valid_score(threshold):
            raise HTTPException(400, "A valid classification threshold is required.")
        elif model == GEND_MODEL and (threshold != manifest.get("threshold")
                                      or result.get("gend_policy") != manifest.get("gend_policy")):
            raise HTTPException(400, "GenD policy or cutoff does not match the exported job.")
        expected = {candidate["candidate_id"]: candidate["sha256"] for candidate in manifest["candidates"]}
        decisions = {}
        reference_scores = {}
        recovered_candidates = []
        if len(items) != len(expected):
            raise HTTPException(400, "Results must contain every exported candidate.")
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("candidate_id"), str):
                raise HTTPException(400, "Malformed candidate result.")
            candidate_id = item["candidate_id"]
            if expected.pop(candidate_id, None) != item.get("sha256") or not item.get("sha256"):
                raise HTTPException(400, "Unknown, duplicate, or SHA-256 mismatched candidate.")
            if item.get("model_name") != model:
                raise HTTPException(400, "Unexpected classifier model.")
            if reference_results:
                cosine = item.get("cosine")
                if cosine is None:
                    status = item.get("status")
                    if (status not in ("no_supported_face", "unreadable")
                            and not (status == "scene_unverified" and manifest.get("scene_check") == REFERENCE_SCENE_CHECK)):
                        raise HTTPException(400, "Missing reference result status.")
                elif type(cosine) not in (int, float) or not -1 <= cosine <= 1 or item.get("status") != "scored":
                    raise HTTPException(400, "Invalid reference cosine result.")
                reference_scores[candidate_id] = {"cosine": cosine, "status": item["status"]}
                continue
            score = item.get("deepfake_score")
            label = "Uncertain / Unsupported"
            if score is None and item.get("status") == "unreadable":
                label = "Uncertain / Unreadable image"
            if model == GEND_MODEL and (item.get("status") not in ("scored", "no_supported_face", "unreadable")
                                        or (score is not None) != (item["status"] == "scored")):
                raise HTTPException(400, "Invalid GenD result status.")
            if model == GEND_MODEL and (manifest.get("gend_policy") == GEND_RECOVERY_POLICY or uses_grace or rescue):
                recovered = item.get("landmark_recovery")
                if type(recovered) is not bool or (recovered and score is None):
                    raise HTTPException(400, "Invalid GenD face alignment status.")
                if recovered:
                    recovered_candidates.append(candidate_id)
            if uses_grace or rescue:
                clip, grace = item.get("gend_score"), item.get("grace_logit")
                views = item.get("view_scores")
                if (clip is not None and (not valid_score(clip) or not isinstance(views, list)
                        or len(views) != 2*len(GEND_MULTIVIEW_CONTEXTS) or not all(valid_score(v) for v in views)
                        or not math.isclose(clip, aggregate_gend_views(views), rel_tol=0, abs_tol=1e-6))):
                    raise HTTPException(400, "Invalid GenD component score.")
                if (grace is not None and not (type(grace) in (int, float) and -1e6 <= grace <= 1e6)
                        or clip is None and (views is not None or recovered)):
                    raise HTTPException(400, "Invalid video detector component result.")
                expected_score = combine_video_scores(clip, grace) if combined else clip
                if uses_dino:
                    dino, dino_views = item.get("dino_score"), item.get("dino_view_scores")
                    if clip is None:
                        if dino is not None or dino_views is not None:
                            raise HTTPException(400, "DINOv3 requires the same aligned face as GenD.")
                    elif (not valid_score(dino) or not isinstance(dino_views, list)
                          or len(dino_views) != 2 * len(GEND_MULTIVIEW_CONTEXTS)
                          or not all(valid_score(view) for view in dino_views)
                          or not math.isclose(dino, aggregate_gend_views(dino_views), rel_tol=0, abs_tol=1e-6)):
                        raise HTTPException(400, "Invalid DINOv3 component score.")
                    if deepguard_review:
                        deepguard_views = item.get("deepguard_views")
                        if deepguard_views is not None and (clip is None or not isinstance(deepguard_views, list)
                                or len(deepguard_views) != 2 or not all(valid_score(v) for v in deepguard_views)):
                            raise HTTPException(400, "Invalid DeepGuard component scores.")
                        expected_score = deepguard_corroborated_score(clip, views, dino_views, grace, deepguard_views,
                                                                     context_review=context_review,
                                                                     require_view_consensus=view_consensus, paired_review=paired_review)
                    elif review:
                        expected_score = reviewed_gend_score(clip, views, dino_views, grace)
                    elif rescue:
                        expected_score = corroborated_gend_score(clip, views, dino_views)
                    else:
                        expected_score = combine_still_photo_scores(expected_score, dino)
                if ((score is None) != (expected_score is None) or
                        score is not None and (not valid_score(score) or
                                               not math.isclose(score, expected_score, rel_tol=0, abs_tol=1e-6))):
                    raise HTTPException(400, "Combined review score disagrees with its component scores.")
            if model in (FACE_SWAP_MODEL, GEND_MODEL) and score is None and item.get("status") == "no_supported_face":
                label = "Uncertain / No supported face detected"
            if score is not None:
                if not valid_score(score):
                    raise HTTPException(400, "Invalid deepfake likelihood.")
                if model == GEND_MODEL and manifest.get("gend_policy") in GEND_MULTIVIEW_POLICIES:
                    views = item.get("view_scores")
                    if (not isinstance(views, list) or len(views) != 2 * len(GEND_MULTIVIEW_CONTEXTS)
                            or not all(valid_score(value) for value in views)
                            or not math.isclose(score, aggregate_gend_views(views), rel_tol=0, abs_tol=1e-6)):
                        raise HTTPException(400, "GenD likelihood must agree with the six exported view scores.")
                label = "Likely manipulated" if score >= decision_threshold else "Not flagged"
                if model == FACE_SWAP_MODEL:
                    views = item.get("view_scores")
                    if (not isinstance(views, list) or len(views) != 2
                            or not all(valid_score(value) for value in views)
                            or score != min(views)):
                        raise HTTPException(400, "Face-swap result must include two scores agreeing with its likelihood.")
                    if score < decision_threshold <= max(views):
                        label = "Uncertain / Face crop and full image disagree"
            conn.execute(
                """UPDATE scan_matches SET deepfake_score = ?, deepfake_label = ?, deepfake_model = ?
                   WHERE id = ? AND scan_id = ?""",
                (score, label, model_label, candidate_id, job["scan_id"]),
            )
            decisions[candidate_id] = {"deepfake_score": score, "deepfake_label": label, "deepfake_model": model_label}
        telemetry = {key: result[key] for key in
                     ("benchmark", "cuda", "threshold", "model_revision", "runtime_evidence") if key in result}
        telemetry["result_provenance"] = provenance
        telemetry["result_sha256"] = compute_sha256(raw)
        if not reference_results:
            telemetry.update(worker_threshold=threshold, threshold=decision_threshold, candidate_decisions=decisions)
        if uses_grace:
            telemetry.update(grace_revision=GRACE_REVISION, grace_weights_sha256=GRACE_WEIGHTS_SHA256)
        if uses_dino:
            telemetry.update(dino_revision=DINO_REVISION, dino_weights_sha256=DINO_WEIGHTS_SHA256)
        if deepguard_review:
            telemetry.update(deepguard_revision=FACE_SWAP_REVISION, deepguard_weights_sha256=FACE_SWAP_WEIGHTS_SHA256)
        if uses_grace or rescue:
            component_keys = ["gend_score", "view_scores", "landmark_recovery"]
            if uses_grace:
                component_keys.append("grace_logit")
            if uses_dino:
                component_keys.extend(("dino_score", "dino_view_scores"))
            if deepguard_review:
                component_keys.append("deepguard_views")
            telemetry["classifier_components"] = {item["candidate_id"]: {
                key: item[key] for key in component_keys if key in item
            } for item in items}
        if recovered_candidates:
            telemetry["recovered_candidates"] = recovered_candidates
        if reference_results:
            telemetry["reference_check"] = {"threshold": manifest["cosine_threshold"], "model": model,
                                            "sha256": manifest["reference_sha256"], "scores": reference_scores}
        conn.execute("UPDATE gpu_job_details SET telemetry_json = ? WHERE job_id = ?", (json.dumps(telemetry), job_id))
        conn.execute(
            "UPDATE gpu_jobs SET status = 'completed', gpu_device = ?, completed_at = ? WHERE id = ?",
            (device, datetime.now(timezone.utc).isoformat(), job_id),
        )
        append_audit_record("GPU_RESULTS_IMPORTED", {
            "user_id": current_user["id"], "job_id": job_id, "scan_id": job["scan_id"],
            "gpu_device": device, "count": len(items), "model": model,
            "provenance": provenance, "result_sha256": telemetry["result_sha256"],
            **({"reference_sha256": manifest["reference_sha256"]} if reference_results else {}),
        }, conn=conn)
    return {"job_id": job_id, "status": "completed", "imported_count": len(items)}


@router.get("/{job_id}")
def get_gpu_job(job_id: str, current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        job = conn.execute(
            """SELECT g.*, d.telemetry_json FROM gpu_jobs g JOIN scans s ON g.scan_id = s.id
               LEFT JOIN gpu_job_details d ON d.job_id = g.id WHERE g.id = ? AND s.user_id = ?""",
            (job_id, current_user["id"]),
        ).fetchone()
        if not job:
            raise HTTPException(404, "GPU job not found.")
        matches = conn.execute(
            "SELECT * FROM scan_matches WHERE scan_id = ? ORDER BY source_category, source_ref",
            (job["scan_id"],),
        ).fetchall()
    telemetry = json.loads(job["telemetry_json"] or "{}")
    decisions = telemetry.get("candidate_decisions")
    results = [dict(match) for match in matches]
    if decisions is not None:
        results = [{**row, **decisions[row["id"]]} for row in results if row["id"] in decisions]
    elif job["status"] != "completed":
        results = [{**row, "deepfake_score": None, "deepfake_label": None, "deepfake_model": None} for row in results]
    return {"job": dict(job), "results": results}
