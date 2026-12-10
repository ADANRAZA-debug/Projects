"""Owner-scoped Instagram collection backed by explicitly authorized vault uploads."""
from datetime import datetime, timezone
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictBool

from backend.audit import append_audit_record
from backend.auth import get_current_user
from backend.database import db_session
from backend.integrity import check_original


router = APIRouter(prefix="/api/sources/instagram", tags=["authorized sources"])
POST_URL = re.compile(r"https://(?:www\.)?instagram\.com/(p|reel)/([A-Za-z0-9_-]{1,80})/?(?:\?[^\s#]*)?")


class InstagramItem(BaseModel):
    image_id: str
    post_url: str = ""
    authorized: StrictBool


def instagram_items(owner: int) -> list[dict]:
    with db_session() as conn:
        rows = conn.execute(
            """SELECT i.id AS image_id, i.filename, i.sha256, s.post_url, s.collected_at
               FROM instagram_sources s JOIN images i ON i.id = s.image_id
               WHERE i.user_id = ? ORDER BY s.collected_at, i.id""", (owner,)
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("")
def list_instagram(current_user: dict = Depends(get_current_user)):
    return instagram_items(current_user["id"])


@router.post("", status_code=201)
def add_instagram(request: InstagramItem, current_user: dict = Depends(get_current_user)):
    if not request.authorized:
        raise HTTPException(400, "Confirm you are authorized to use this image in the collection.")
    url = request.post_url.strip()
    match = POST_URL.fullmatch(url) if url else None
    if url and not match:
        raise HTTPException(400, "Enter an HTTPS Instagram post or reel permalink, or leave it blank for a local fixture.")
    canonical = f"https://www.instagram.com/{match[1]}/{match[2]}/" if match else None
    owner = current_user["id"]
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        image = conn.execute("SELECT * FROM images WHERE id = ? AND user_id = ?", (request.image_id, owner)).fetchone()
        if not image:
            raise HTTPException(404, "Image not found.")
        integrity = check_original(image, conn)
        if not integrity["intact"] or integrity["receipt"]["status"] != "SEALED":
            raise HTTPException(409, "Add an intact, encrypted vault copy to the Instagram collection.")
        saved = conn.execute(
            "INSERT OR IGNORE INTO instagram_sources VALUES (?, ?, ?)",
            (image["id"], canonical, datetime.now(timezone.utc).isoformat()),
        )
        if not saved.rowcount:
            raise HTTPException(409, "This image is already in the Instagram collection.")
        append_audit_record("INSTAGRAM_SOURCE_ADDED", {"user_id": owner, "image_id": image["id"]}, conn=conn)
    return {"image_id": image["id"], "post_url": canonical}


@router.delete("/{image_id}")
def remove_instagram(image_id: str, current_user: dict = Depends(get_current_user)):
    owner = current_user["id"]
    with db_session() as conn:
        removed = conn.execute(
            """DELETE FROM instagram_sources WHERE image_id = ? AND EXISTS
               (SELECT 1 FROM images WHERE id = instagram_sources.image_id AND user_id = ?)""", (image_id, owner)
        )
        if not removed.rowcount:
            raise HTTPException(404, "Source image not found.")
        append_audit_record("INSTAGRAM_SOURCE_REMOVED", {"user_id": owner, "image_id": image_id}, conn=conn)
    return {"removed": image_id}
