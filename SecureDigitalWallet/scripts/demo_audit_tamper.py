"""
Phase 3 Tampering Demonstration Script.
Uses an isolated temporary SQLite database (never touches real user evidence).
"""
import tempfile
from pathlib import Path

from backend.audit import append_audit_record, verify_audit_chain
from backend.config import settings
from backend.database import db_session, init_db


def main():
    with tempfile.TemporaryDirectory() as tmpdir:
        settings.DATABASE_PATH = Path(tmpdir) / "demo_tamper.db"
        init_db()

        append_audit_record("IMAGE_UPLOADED", {"image_id": "img-001", "file_size": 2048})
        append_audit_record("SHA256_GENERATED", {"image_id": "img-001", "sha256": "abc123"})
        append_audit_record("PHASH_GENERATED", {"image_id": "img-001", "phash": "ff00ff00ff00ff00"})

        before = verify_audit_chain()
        print("=== BEFORE MODIFICATION ===")
        print(f"Status: {before['status']} | Total records: {before['total_records']}")

        # Deliberately tamper with record #2 directly in the test database
        with db_session() as conn:
            conn.execute(
                "UPDATE audit_logs SET payload_json = ? WHERE id = 2",
                ('{"image_id":"img-001","sha256":"TAMPERED_HASH"}',),
            )

        after = verify_audit_chain()
        print("\n=== AFTER DELIBERATE MODIFICATION ===")
        print(
            f"Status: {after['status']} | First invalid record ID: {after['first_invalid_id']}\n"
            f"Reason: {after['reason']}"
        )


if __name__ == "__main__":
    main()
