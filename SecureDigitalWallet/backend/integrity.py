"""Versioned, authenticated chunk receipts for private vault images."""
import hashlib
import hmac
import json
import os
import secrets
from cryptography.exceptions import InvalidTag
from itertools import zip_longest
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.config import settings
from backend.fingerprint import compute_sha256


CHUNK_SIZE = 64 * 1024
VERSION = "sdw-chunk-receipt-v1"
BOUND_FIELDS = ("id", "user_id", "filename", "file_size", "mime_type", "sha256", "phash", "uploaded_at")


def chunk_digests(data: bytes) -> list[str]:
    return [
        hashlib.sha256(b"\x00" + index.to_bytes(8, "big") + data[offset:offset + CHUNK_SIZE]).hexdigest()
        for index, offset in enumerate(range(0, len(data), CHUNK_SIZE))
    ]


def merkle_root(chunks: list[str]) -> str:
    level = [bytes.fromhex(chunk) for chunk in chunks]
    if not level:
        return hashlib.sha256(b"\x02").hexdigest()
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [hashlib.sha256(b"\x01" + left + right).digest()
                 for left, right in zip(level[::2], level[1::2])]
    return level[0].hex()


def receipt_key() -> bytes:
    path = settings.PRIVATE_EVIDENCE_DIR / ".receipt-key"
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass

    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(secrets.token_bytes(32))
    try:
        os.link(temporary.name, path)
    except FileExistsError:
        pass
    finally:
        Path(temporary.name).unlink()
    return path.read_bytes()


def create_receipt(image: dict, data: bytes) -> tuple[str, str]:
    chunks = chunk_digests(data)
    receipt = {
        "version": VERSION,
        "chunk_size": CHUNK_SIZE,
        "chunks": chunks,
        "root": merkle_root(chunks),
        **{field: image[field] for field in BOUND_FIELDS},
    }
    serialized = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
    tag = hmac.digest(receipt_key(), serialized.encode(), "sha256").hex()
    return serialized, tag


def inspect_receipt(image: dict, stored: dict | None, data: bytes) -> dict:
    if stored is None:
        return {"status": "LEGACY_UNSEALED"}
    serialized = stored["receipt_json"]
    expected_tag = hmac.digest(receipt_key(), serialized.encode(), "sha256").hex()
    tag = stored["tag"]
    if not isinstance(tag, str) or not hmac.compare_digest(expected_tag.encode(), tag.encode()):
        return {"status": "RECEIPT_MODIFIED"}

    receipt = json.loads(serialized)
    for field in BOUND_FIELDS:
        if receipt[field] != image[field]:
            return {"status": "METADATA_MODIFIED", "field": field}

    actual = chunk_digests(data)
    changed = [index for index, (before, after) in enumerate(zip_longest(receipt["chunks"], actual))
               if before != after]
    return {
        "status": "CONTENT_MODIFIED" if changed else "SEALED",
        "version": receipt["version"],
        "chunk_size": receipt["chunk_size"],
        "stored_root": receipt["root"],
        "computed_root": merkle_root(actual),
        "changed_chunk_indexes": changed,
    }


def check_original(image, connection) -> dict:
    """Use one integrity decision for verification, search, and evidence review."""
    from backend.storage import read_original

    receipt = connection.execute("SELECT * FROM image_receipts WHERE image_id = ?", (image["id"],)).fetchone()
    sealed_upload = connection.execute(
        """SELECT 1 FROM audit_logs WHERE event_type = 'IMAGE_UPLOADED' AND
           json_extract(CASE WHEN json_valid(payload_json) THEN payload_json END, '$.image_id') = ? AND
           json_extract(CASE WHEN json_valid(payload_json) THEN payload_json END, '$.receipt_version') IS NOT NULL""",
        (image["id"],),
    ).fetchone()
    recomputed = None
    try:
        data = read_original(image, require_encryption=receipt is not None or sealed_upload is not None)
        recomputed = compute_sha256(data)
        inspection = inspect_receipt(image, receipt, data)
    except FileNotFoundError:
        inspection = {"status": "MISSING_ORIGINAL"}
    except (InvalidTag, ValueError):
        inspection = {"status": "ENCRYPTED_ORIGINAL_MODIFIED"}
    except OSError:
        inspection = {"status": "UNREADABLE_ORIGINAL"}
    if sealed_upload and receipt is None:
        inspection = {"status": "RECEIPT_MISSING"}
    intact = recomputed == image["sha256"] and inspection["status"] in ("SEALED", "LEGACY_UNSEALED")
    return {
        "image_id": image["id"], "intact": intact, "status": "INTACT" if intact else "MODIFIED",
        "stored_sha256": image["sha256"], "recomputed_sha256": recomputed, "receipt": inspection,
    }
