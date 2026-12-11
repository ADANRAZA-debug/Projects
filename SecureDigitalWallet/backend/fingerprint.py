"""Fingerprinting engine: SHA-256 and 64-bit perceptual hash (pHash)."""
import hashlib
from io import BytesIO
from pathlib import Path
import imagehash
from PIL import Image

PHASH_SIMILARITY_THRESHOLD = 60.0

def compute_sha256(file_bytes: bytes) -> str:
    """Return hex SHA-256 digest of raw image bytes."""
    return hashlib.sha256(file_bytes).hexdigest()


def compute_phash(image_path: Path | BytesIO) -> str:
    """Return 64-bit perceptual hash (16-char hex string) using 8x8 DCT."""
    with Image.open(image_path) as img:
        return str(imagehash.phash(img, hash_size=8))


def phash_similarity(hash_a: str, hash_b: str) -> float:
    """
    Compute 64-bit pHash similarity percentage:
    Similarity = 100 * (1 - Hamming Distance / 64)
    """
    h1 = imagehash.hex_to_hash(hash_a)
    h2 = imagehash.hex_to_hash(hash_b)
    hamming = h1 - h2
    return round(100.0 * (1.0 - hamming / 64.0), 2)


def evaluate_candidate_match(
    query_sha256: str,
    query_phash: str,
    cand_sha256: str,
    cand_phash: str,
    threshold: float = PHASH_SIMILARITY_THRESHOLD,
) -> dict:
    """
    Apply the official CS426 assignment rule:
    A candidate qualifies for deepfake analysis if:
      - SHA-256 matches exactly, OR
      - pHash similarity >= 60.0%
    Note: This threshold is a project rule, not a validated identity determination.
    """
    exact_match = query_sha256 == cand_sha256
    h1 = imagehash.hex_to_hash(query_phash)
    h2 = imagehash.hex_to_hash(cand_phash)
    hamming_distance = int(h1 - h2)
    similarity = round(100.0 * (1.0 - hamming_distance / 64.0), 2)

    if exact_match:
        qualified = True
        reason = "Exact SHA-256 byte-level match"
    elif similarity >= threshold:
        qualified = True
        reason = f"pHash similarity {similarity}% >= {threshold}% threshold"
    else:
        qualified = False
        reason = f"pHash similarity {similarity}% < {threshold}% threshold and no SHA-256 match"

    return {
        "exact_sha256_match": exact_match,
        "hamming_distance": hamming_distance,
        "phash_similarity": similarity,
        "qualified": qualified,
        "reason": reason,
    }
