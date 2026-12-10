"""Collect privacy-preserving forensic indicators from authorized image bytes."""
from datetime import datetime
from io import BytesIO

from PIL import ExifTags, Image, UnidentifiedImageError


def inspect_image(image_bytes: bytes) -> dict:
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            image.verify()
        with Image.open(BytesIO(image_bytes)) as image:
            exif = image.getexif()
            capture = exif.get_ifd(ExifTags.IFD.Exif)
            gps_present = bool(exif.get(34853)) or 34853 in exif
            image_format = image.format
    except (ValueError, OSError, SyntaxError, KeyError, UnidentifiedImageError, Image.DecompressionBombError):
        return {"status": "unreadable", "flags": ["Metadata could not be read from the image."]}

    result = {
        "status": "available" if exif else "missing",
        "format": image_format,
        "camera_make": _display(exif.get(271)),
        "camera_model": _display(exif.get(272)),
        "editing_software": _display(exif.get(305)),
        "captured_at": _display(capture.get(36867) or exif.get(36867)),
        "modified_at": _display(exif.get(306)),
        "gps_tags_present": gps_present,
        "flags": [],
    }
    flags = result["flags"]
    if not exif:
        flags.append("EXIF metadata is missing.")
    for field in ("camera_model", "editing_software", "captured_at", "modified_at"):
        if result[field] is None:
            flags.append(f"Missing {field.replace('_', ' ')}.")
    captured = _timestamp(result["captured_at"])
    modified = _timestamp(result["modified_at"])
    if (result["captured_at"] and not captured) or (result["modified_at"] and not modified):
        flags.append("An EXIF timestamp has an unexpected format.")
    if captured and modified and modified < captured:
        flags.append("EXIF modification time predates capture time.")
    return result


def _display(value):
    return str(value)[:240] if value is not None else None


def _timestamp(value):
    try:
        return datetime.strptime(value, "%Y:%m:%d %H:%M:%S") if value else None
    except ValueError:
        return None
