"""Secure Image Vault: authenticated upload, validation, private storage, list, delete."""
import uuid
from datetime import datetime, timezone
from io import BytesIO
from typing import List
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel

from backend.audit import append_audit_record
from backend.auth import get_current_user
from backend.config import settings
from backend.database import db_session
from backend.fingerprint import compute_phash, compute_sha256
from backend.integrity import VERSION, check_original, create_receipt
from backend.storage import encrypt_original, original_path

router = APIRouter(prefix="/api/vault", tags=["vault"])


class ImageOut(BaseModel):
    id: str
    filename: str
    file_size: int
    mime_type: str
    sha256: str
    phash: str
    uploaded_at: str


@router.post("/upload", response_model=ImageOut, status_code=status.HTTP_201_CREATED)
async def upload_image(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    if file.content_type not in settings.ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type: {file.content_type}. Allowed: JPEG, PNG, WEBP.",
        )

    raw_bytes = await file.read(settings.MAX_UPLOAD_SIZE_BYTES + 1)
    file_size = len(raw_bytes)
    if file_size == 0:
        raise HTTPException(status_code=400, detail="Empty file is not allowed.")
    if file_size > settings.MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds maximum size of {settings.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB.",
        )

    image_id = str(uuid.uuid4())
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            image_format = img.format
            if Image.MIME.get(image_format) != file.content_type:
                raise ValueError("Image format differs from the declared media type")
            img.verify()
        phash_hex = compute_phash(BytesIO(raw_bytes))
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(status_code=400, detail="Invalid or corrupted image file.")

    ext = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[image_format]
    user_dir = settings.PRIVATE_EVIDENCE_DIR / str(current_user["id"])
    user_dir.mkdir(parents=True, exist_ok=True)
    storage_path = user_dir / f"{image_id}{ext}"

    image = ImageOut(
        id=image_id,
        filename=file.filename or f"{image_id}{ext}",
        file_size=file_size,
        mime_type=file.content_type,
        sha256=compute_sha256(raw_bytes),
        phash=phash_hex,
        uploaded_at=datetime.now(timezone.utc).isoformat(),
    )
    row = {**image.model_dump(), "user_id": current_user["id"], "storage_path": str(storage_path)}
    receipt, tag = create_receipt(row, raw_bytes)
    try:
        storage_path.write_bytes(encrypt_original(image_id, raw_bytes))
        with db_session() as conn:
            conn.execute(
                """INSERT INTO images (id, user_id, filename, storage_path, file_size, mime_type, sha256, phash, uploaded_at)
                   VALUES (:id, :user_id, :filename, :storage_path, :file_size, :mime_type, :sha256, :phash, :uploaded_at)""",
                row,
            )
            conn.execute("INSERT INTO image_receipts VALUES (?, ?, ?)", (image_id, receipt, tag))
            append_audit_record(
                "IMAGE_UPLOADED",
                {"user_id": row["user_id"], "image_id": image_id, "file_size": file_size, "receipt_version": VERSION},
                conn=conn,
            )
            append_audit_record("SHA256_GENERATED", {"user_id": row["user_id"], "image_id": image_id, "sha256": image.sha256}, conn=conn)
            append_audit_record("PHASH_GENERATED", {"user_id": row["user_id"], "image_id": image_id, "phash": image.phash}, conn=conn)
    except Exception:
        storage_path.unlink(missing_ok=True)
        raise
    return image


@router.get("/images", response_model=List[ImageOut])
def list_images(current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, filename, file_size, mime_type, sha256, phash, uploaded_at
            FROM images
            WHERE user_id = ?
            ORDER BY uploaded_at DESC
            """,
            (current_user["id"],),
        ).fetchall()
    return [ImageOut(**dict(r)) for r in rows]


@router.delete("/images/{image_id}", status_code=status.HTTP_200_OK)
def delete_image(image_id: str, current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT id, user_id, storage_path FROM images WHERE id = ? AND user_id = ?",
            (image_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Image not found.")
        conn.execute("INSERT OR IGNORE INTO pending_original_deletions VALUES (?, ?)",
                     (row["storage_path"], row["user_id"]))
        conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
        append_audit_record(
            "IMAGE_DELETED",
            {"user_id": current_user["id"], "image_id": image_id},
            conn=conn,
        )

    return {"deleted": image_id, "storage_cleanup_pending": not finish_original_deletion(row)}


def finish_original_deletion(row) -> bool:
    try:
        original_path(row).unlink(missing_ok=True)
    except OSError:
        return False
    with db_session() as conn:
        conn.execute("DELETE FROM pending_original_deletions WHERE stored_path = ?", (row["storage_path"],))
    return True


def retry_original_deletions():
    with db_session() as conn:
        pending = conn.execute("SELECT user_id, stored_path AS storage_path FROM pending_original_deletions").fetchall()
    for row in pending:
        finish_original_deletion(row)


@router.get("/images/{image_id}/verify")
def verify_image_integrity(image_id: str, current_user: dict = Depends(get_current_user)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM images WHERE id = ? AND user_id = ?",
            (image_id, current_user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Image not found.")
        result = check_original(row, conn)

    append_audit_record(
        "INTEGRITY_VERIFIED",
        {"user_id": current_user["id"], "image_id": image_id, "status": result["status"]},
    )

    return result
