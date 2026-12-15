"""Render a reviewable evidence PDF from a private, owner-scoped snapshot."""
from io import BytesIO
from xml.sax.saxutils import escape

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as PDFImage
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer


def render_evidence(snapshot: dict, thumbnails: dict[str, bytes]) -> bytes:
    output = BytesIO()
    styles = getSampleStyleSheet()
    styles["Title"].textColor = colors.HexColor("#162746")
    styles["Heading2"].textColor = colors.HexColor("#254D71")
    story = []

    def line(text, style="BodyText"):
        safe = "".join(char for char in str(text) if char.isprintable())
        story.append(Paragraph(escape(safe), styles[style]))

    line("SecureDigitalWallet evidence package", "Title")
    line("Prepared for user review. No complaint has been submitted.")
    line(f"Scan {snapshot['scan_id']} | {snapshot['mode']} | {snapshot['created_at']}")
    line(f"Registered image {snapshot['image']['filename']}")
    line(f"Original SHA-256 {snapshot['image']['sha256']}")
    line(f"Original pHash {snapshot['image']['phash']}")
    line(f"Vault integrity {snapshot['image']['integrity']}")
    line(f"Search outcome {snapshot['outcome']}")
    line(f"GPU state {snapshot['gpu_state']}")
    provenance = {"kaggle_hmac_v1": "Authenticated Kaggle batch", "automatic_provider": "Automatic GPU provider",
                  "manual_unverified": "Unverified manual import", "legacy_unverified": "Unverified legacy import"}
    if snapshot.get("classifier_provenance") in provenance:
        line("Classifier result origin " + provenance[snapshot["classifier_provenance"]])
    if snapshot["threshold"] is not None:
        line(f"Classifier threshold {snapshot['threshold']}%")
    line("Source coverage", "Heading2")
    for source in snapshot["sources"]:
        availability = "available" if source["available"] else "inaccessible"
        kind = "simulated" if source.get("is_simulated", True) else "authorized local collection"
        line(f"{source.get('source_name', source['source_category'])} | {availability} | {source['candidate_count']} candidates | {kind}")
    line("Candidate evidence", "Heading2")

    for candidate in snapshot["candidates"]:
        start = len(story)
        line(candidate["source_ref"], "Heading3")
        kind = "simulated dataset" if candidate["is_simulated"] else "authorized local collection"
        line(f"{candidate['source_category']} | collected {candidate['collected_at']} | {kind}")
        if candidate.get("source_url"):
            line(f"Public post {candidate['source_url']}")
        line(f"Similarity {candidate['similarity']}% | exact match {candidate['exact']} | rank {candidate['rank']}")
        line(f"Candidate SHA-256 {candidate['sha256']} | verified {candidate['verified']}")
        if candidate["model"]:
            likelihood = f"{candidate['score']}%" if candidate["score"] is not None else "unavailable"
            line(f"Model {candidate['model']} | likelihood {likelihood} | {candidate['label']}")
        if candidate.get("recovered_alignment"):
            line("Face aligned on a retry. Manual review recommended.")
        elif candidate.get("review_recommended"):
            line("Uncertain result. The score is close to the cutoff. Manual review recommended.")
        reference = candidate.get("reference")
        if reference:
            score = f"{reference['cosine']:.3f}" if reference["cosine"] is not None else "unavailable"
            line(f"Reference check {reference['model']} | {reference['device']} | cosine {score} | review cutoff {reference['threshold']:.2f}")
            line(reference["label"])
            line("Use a trusted original of the same photo. A face mismatch calls for manual review.")
        if candidate["id"] in thumbnails:
            with Image.open(BytesIO(thumbnails[candidate["id"]])) as image:
                image.thumbnail((180, 120))
                stream = BytesIO()
                image.convert("RGB").save(stream, "PNG")
                stream.seek(0)
                thumbnail = PDFImage(stream, width=image.width, height=image.height)
                thumbnail.hAlign = "LEFT"
                story.append(thumbnail)
        metadata = candidate["forensics"]
        line(f"EXIF {metadata['status']} | GPS tags {metadata.get('gps_tags_present', 'unavailable')}")
        for field in ("camera_make", "camera_model", "editing_software", "captured_at", "modified_at"):
            if metadata.get(field):
                line(f"{field.replace('_', ' ').capitalize()} {metadata[field]}")
        for flag in metadata.get("flags", []):
            line(flag)
        story.append(Spacer(1, 7))
        story[start:] = [KeepTogether(story[start:])]

    line("Audit chain", "Heading2")
    line(snapshot["audit_status"])
    for entry in snapshot["audit_events"]:
        start = len(story)
        line(f"{entry['id']} | {entry['created_at']} | {entry['event_type']}")
        line(f"Previous {entry['prev_hash']}")
        line(f"Current {entry['curr_hash']}")
        story[start:] = [KeepTogether(story[start:])]
    line("Interpretation", "Heading2")
    line("The 60% similarity rule can include unrelated images and miss visually modified copies. A model score indicates classifier output. EXIF may be absent or edited and cannot establish identity or location. GPS coordinates are omitted.")
    if snapshot["threshold"] is not None:
        line("Genuine photos can score high and face swaps can score low. Review the source and other available evidence.")
    def page_number(canvas, document):
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor("#465568"))
        canvas.drawRightString(document.pagesize[0] - document.rightMargin, 36, f"Page {document.page}")

    SimpleDocTemplate(output, title="SecureDigitalWallet evidence package", author="SecureDigitalWallet").build(
        story, onFirstPage=page_number, onLaterPages=page_number
    )
    return output.getvalue()
