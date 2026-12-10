"""Generate image candidates for four clearly labeled simulated source collections."""
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import random

from PIL import Image, ImageDraw, ImageOps


VALID_CATEGORIES = ("surface_web", "social_media", "deep_web", "dark_web")
VALID_SOURCE_IDS = (*VALID_CATEGORIES, "instagram")
INSTAGRAM_PREFIX = "IG-LOCAL/item/"
SOURCES = {
    "surface_web": ("Simulated public web archive", "SW-CORPUS"),
    "social_media": ("Simulated social media dataset", "SM-CORPUS"),
    "deep_web": ("Simulated authorized non-indexed repository", "DW-CORPUS"),
    "dark_web": ("Simulated threat-intelligence dataset", "TOR-CORPUS"),
}


def demo_image() -> Image.Image:
    image = Image.new("RGB", (128, 128), "#1d2949")
    draw = ImageDraw.Draw(image)
    draw.rectangle((11, 18, 45, 99), fill="#efb65b")
    draw.ellipse((51, 30, 105, 84), fill="#cc5273")
    draw.polygon([(54, 107), (99, 70), (119, 116)], fill="#52c7a0")
    draw.line((3, 8, 113, 16), fill="#ccd8f0", width=4)
    return image


def demo_probe() -> bytes:
    return _encode(demo_image())


def _encode(image: Image.Image, kind: str = "PNG", **options) -> bytes:
    output = BytesIO()
    image.save(output, format=kind, **options)
    return output.getvalue()


def candidate_bytes(category: str, index: int) -> tuple[str, bytes]:
    if category == "surface_web" and index == 0:
        return "png", demo_probe()
    if category == "social_media" and index == 0:
        image = demo_image()
        ImageDraw.Draw(image).rectangle((105, 5, 118, 11), fill="#f6f6f2")
        exif = Image.Exif()
        exif[272] = "Synthetic demo camera"
        exif[305] = "SecureDigitalWallet fixture generator"
        exif[306] = "2026:01:10 10:30:00"
        exif[34853] = {1: "N", 2: (0, 0, 0), 3: "E", 4: (0, 0, 0)}
        return "jpg", _encode(image, "JPEG", quality=82, exif=exif)

    image = ImageOps.invert(demo_image())
    randomizer = random.Random(f"{category}/{index}")
    draw = ImageDraw.Draw(image)
    for _ in range(12):
        x, y = randomizer.randrange(123), randomizer.randrange(123)
        draw.rectangle((x, y, x + 4, y + 4), fill=tuple(randomizer.randrange(256) for _ in range(3)))
    return "png", _encode(image)


def resolve_candidate(source_category: str, source_ref: str, owner: int | None = None) -> tuple[str, bytes]:
    if source_category == "social_media" and source_ref.startswith(INSTAGRAM_PREFIX):
        from backend.database import db_session
        from backend.storage import read_original

        with db_session() as conn:
            image = conn.execute(
                """SELECT i.* FROM images i JOIN instagram_sources s ON s.image_id = i.id
                   WHERE i.id = ? AND i.user_id = ?""", (source_ref.removeprefix(INSTAGRAM_PREFIX), owner)
            ).fetchone()
        if image is None:
            raise FileNotFoundError("Instagram source is no longer in this user's collection")
        extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[image["mime_type"]]
        return extension, read_original(image, require_encryption=True)

    prefix = SOURCES[source_category][1] + "/item/"
    if not source_ref.startswith(prefix):
        raise ValueError("Source reference is outside the authorized dataset")
    index = int(source_ref.removeprefix(prefix))
    return candidate_bytes(source_category, index)


def get_authorized_sources(selected_categories: list[str], candidates_per_category: int = 25, owner: int | None = None):
    """Return scoped candidate descriptors and availability. Workers materialize bytes."""
    collected_at = datetime.now(timezone.utc).isoformat()
    candidates, statuses = [], []
    for category in selected_categories:
        if category == "instagram":
            from backend.instagram import instagram_items

            items = instagram_items(owner) if owner is not None else []
            statuses.append({
                "source_id": "instagram", "source_category": "social_media", "dataset_id": "IG-LOCAL",
                "source_name": "Authorized Instagram imports", "available": bool(items),
                "is_simulated": False, "candidate_count": len(items),
            })
            for item in items:
                ref = INSTAGRAM_PREFIX + item["image_id"]
                candidates.append({
                    "source_id": "instagram", "source_category": "social_media", "candidate_id": ref,
                    "source_name": "Authorized Instagram imports", "dataset_id": ref,
                    "collected_at": item["collected_at"], "source_url": item["post_url"],
                    "expected_sha256": item["sha256"], "is_simulated": False,
                })
            continue
        name, dataset = SOURCES[category]
        available = not (Path(__file__).resolve().parents[1] / "datasets" / f"{category}.disabled").exists()
        statuses.append({
            "source_id": category,
            "source_category": category,
            "source_name": name,
            "dataset_id": dataset,
            "available": available,
            "is_simulated": True,
            "candidate_count": candidates_per_category if available else 0,
        })
        if available:
            for index in range(candidates_per_category):
                source_ref = f"{dataset}/item/{index:04d}"
                candidates.append({
                    "source_id": category,
                    "candidate_id": source_ref,
                    "source_category": category,
                    "source_name": name,
                    "dataset_id": source_ref,
                    "collected_at": collected_at,
                    "is_simulated": True,
                })
    return candidates, statuses
