"""Owner-scoped, printable evidence for review before a simulated handoff."""
from io import BytesIO
from datetime import datetime, timezone
from xml.sax.saxutils import escape
from PIL import Image, ImageOps
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (Image as PDFImage, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle, PageBreak, KeepTogether)

NAVY, TEAL, INK, MUTED = "#12314B", "#006F68", "#18344A", "#496174"
WIDTH = A4[0] - 88


def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo:
            return dt.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M:%S UTC")
    except ValueError:
        pass
    return str(value)


def para(value, size=10, color=INK, font="Helvetica", **opts):
    clean = "".join(c for c in str(value) if c.isprintable())
    return Paragraph(escape(clean), ParagraphStyle("text", fontName=font,
                     fontSize=size, leading=size*1.32, textColor=HexColor(color), **opts))


def title(text, size=15, color=NAVY):
    return para(text, size, color, "Helvetica-Bold", keepWithNext=True, spaceBefore=10, spaceAfter=5)


def field(label, value, size=10, color=INK):
    return [para(label.upper(), 8, MUTED, "Helvetica-Bold", spaceAfter=3),
            para(value, size, color, "Helvetica-Bold")]


def grid(rows, widths, bg="#F0F5F7", pad=7):
    table = Table(rows, colWidths=widths, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), HexColor(bg)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -2), .5, HexColor("#D3E1E5")),
        *[(side+"PADDING", (0, 0), (-1, -1), pad)
          for side in ("LEFT", "RIGHT", "TOP", "BOTTOM")]]))
    return table


def render_evidence(snapshot: dict, thumbnails: dict[str, bytes]) -> bytes:
    out = BytesIO()
    def frame(c, doc):
        c.saveState()
        c.setFillColor(HexColor(NAVY))
        c.rect(0, A4[1]-47, A4[0], 47, fill=1, stroke=0)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(44, A4[1]-30, "Secure Digital Wallet")
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(A4[0]-44, A4[1]-29, "PRIVATE   /   EVIDENCE REVIEW")
        c.setStrokeColor(HexColor(TEAL))
        c.line(44, 43, A4[0]-44, 43)
        c.setFillColor(HexColor(MUTED))
        c.setFont("Helvetica", 8)
        c.drawString(44, 27, "Scan " + str(snapshot["scan_id"]))
        c.drawRightString(A4[0]-44, 27, f"Simulated handoff only    /    Page {doc.page}")
        c.restoreState()

    image = snapshot["image"]
    candidates = snapshot["candidates"]
    cutoff = snapshot["threshold"]
    origin = {"kaggle_hmac_v1": "Authenticated Kaggle batch", "automatic_provider": "Automatic GPU provider",
              "manual_unverified": "Unverified manual import", "legacy_unverified": "Unverified legacy import"}
    story = [title("Image evidence report", 25),
             para(f"{image['filename']}   /   {snapshot['mode'].title()} scan   /   {timestamp(snapshot['created_at'])}", 10, MUTED),
             Spacer(1, 10)]
    add = story.append
    if (snapshot["audit_status"] != "VALID" or image["integrity"] != "SEALED"
            or any(not c["verified"] for c in candidates)):
        add(title("Review required: incomplete or failed integrity checks", 12, "#A43A16"))
    add(grid([[field("Search", snapshot["outcome"]), field("Vault", image["integrity"]),
               field("Audit chain", snapshot["audit_status"])]], [WIDTH-215,105,110], "#E5F4F0"))
    add(Spacer(1, 7))
    add(para(snapshot["gpu_state"]+"   /   "+origin.get(snapshot.get("classifier_provenance"), "No classifier origin recorded"), 10, TEAL, "Helvetica-Bold"))
    for i, c in enumerate(candidates, 1):
        if i > 1:
            add(PageBreak())
        add(title(f"Candidate {i:02d}   /   {c['label'] or 'Classification pending'}", 16))
        photo = para("Preview unavailable", 9, MUTED)
        if c["id"] in thumbnails:
            with Image.open(BytesIO(thumbnails[c["id"]])) as src:
                pic = ImageOps.exif_transpose(src).convert("RGB")
                pic.thumbnail((360, 360))
                stream = BytesIO()
                pic.save(stream, "PNG")
                stream.seek(0)
                scale = 124 / max(pic.size)
                photo = PDFImage(stream, pic.width*scale, pic.height*scale)
        score = c["score"]
        metrics = field("Deepfake likelihood", f"{score:.2f}%" if score is not None else "Unscored", 24, NAVY)
        metrics += [para(f"Decision cutoff {cutoff:g}%" if cutoff is not None else "No classifier cutoff", 10),
                    Spacer(1, 10)] + field("Image similarity", f"{c['similarity']:.2f}%   /   "+("Exact copy" if c["exact"] else "Perceptual match"), 13, TEAL)
        add(grid([[photo, metrics, field("Model", c["model"] or "Unavailable") + [Spacer(1, 9)] +
                   field("Candidate hash", "Verified" if c["verified"] else "Unverified")]], [144,167,WIDTH-311]))
        add(Spacer(1, 6))
        add(para("Similarity measures the match to the registered file. The classifier score estimates manipulation. It does not measure edited pixels or overall accuracy. Genuine images can score high and swaps can score low.", 9, MUTED))
        if c.get("recovered_alignment") or c.get("review_recommended"):
            add(para(("Face aligned on retry." if c.get("recovered_alignment") else "Score near cutoff.")+" Manual review recommended.", 10, "#A43A16"))
        r = c.get("reference")
        if r:
            value = "unavailable" if r["cosine"] is None else f"{r['cosine']:.3f}"
            add(para(f"Reference check: {r['model']} / {r['device']} / cosine {value} / cutoff {r['threshold']:.2f} / {r['label']}. Review any mismatch against a trusted original."))
        add(title("Source and file verification"))
        add(para(c["source_ref"], 10, TEAL, "Helvetica-Bold"))
        kind = "Simulated dataset" if c["is_simulated"] else "Authorized local collection"
        add(para(f"{kind}   /   {c['source_category'].replace('_', ' ').title()}   /   MPI rank {c['rank']}   /   Collected {timestamp(c['collected_at'])}", 9))
        if c.get("source_url"):
            add(para(c["source_url"], 9))
        add(Spacer(1, 5))
        add(grid([[para(k, 9, MUTED), para(v, 9, INK, "Courier")] for k,v in
                  [("Candidate SHA-256", c["sha256"] or "Unavailable"), ("Vault SHA-256", image["sha256"]),
                   ("Vault pHash", image["phash"])]], [109,WIDTH-109], pad=5))
        m = c["forensics"]
        add(title("Forensic metadata"))
        gps = {True:"Present", False:"Absent"}.get(m.get("gps_tags_present"), "Unknown")
        add(para(f"EXIF: {m['status']}   /   GPS tags: {gps}", 10, TEAL, "Helvetica-Bold"))
        for key in ("camera_make","camera_model","editing_software","captured_at","modified_at"):
            if m.get(key):
                add(para(key.replace("_"," ").capitalize()+": "+str(m[key]), 9))
        flags = m.get("flags", [])
        missing = [f[8:].rstrip(".") for f in flags if f.startswith("Missing ")]
        if missing:
            add(para("Fields unavailable: " + ", ".join(missing) + ".", 10))
        for flag in flags:
            if not flag.startswith("Missing ") and flag != "EXIF metadata is missing.":
                add(para(flag, 10))
        add(para("Metadata may be missing or edited. It cannot establish identity or location. GPS coordinates are omitted.", 9, MUTED))
    if not candidates:
        add(para(f"Vault SHA-256 {image['sha256']} / pHash {image['phash']}", 9))
    add(title("Search coverage"))
    for s in snapshot["sources"]:
        kind = "Simulated" if s.get("is_simulated", True) else "Authorized local"
        state = "available" if s["available"] else "inaccessible"
        add(para(f"{s.get('source_name', s['source_category'])}   /   {kind}   /   {state}   /   Candidates: {s['candidate_count']}", 9))
    add(para("An exact hash or at least 60% perceptual similarity qualifies. Unrelated files can pass this rule and modified copies can be missed. An inaccessible source remains unsearched.", 9, MUTED))
    add(Spacer(1, 9))
    add(title("NCCIA review", 13, TEAL))
    add(para("Check the image, source and findings before giving consent. This report does not submit a complaint.", 9))
    add(PageBreak())
    add(title("Audit history", 22))
    add(para(f"Chain status: {snapshot['audit_status']}   /   Included records: {len(snapshot['audit_events'])}", 11, TEAL, "Helvetica-Bold"))
    add(para("Each record links to its predecessor. This report lists the events selected for this evidence package.", 9, MUTED))
    for i, e in enumerate(snapshot["audit_events"]):
        add(KeepTogether([Spacer(1, 4),grid([
            [para(str(e["id"]), 8, TEAL), para(e["event_type"].replace("_"," ").upper()+"   /   "+timestamp(e["created_at"]), 9, NAVY, "Helvetica-Bold")],
            *[[para(label, 8, MUTED),para(e[key], 9, INK, "Courier")] for label,key in
              [("Previous","prev_hash"),("Current","curr_hash")]]], [76,WIDTH-76], "#F0F5F7" if i%2==0 else "#EAF6F3", 2)]))
    SimpleDocTemplate(out, pagesize=A4, leftMargin=38, rightMargin=38, topMargin=53,
                      bottomMargin=47, title="Image evidence report", author="SecureDigitalWallet").build(
                          story, onFirstPage=frame, onLaterPages=frame)
    return out.getvalue()
