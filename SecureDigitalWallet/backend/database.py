"""SQLite database connection and schema initialization."""
import sqlite3
import os
from contextlib import contextmanager
from backend.config import settings


def get_connection() -> sqlite3.Connection:
    try:
        descriptor = os.open(settings.DATABASE_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(descriptor)
    conn = sqlite3.connect(str(settings.DATABASE_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create all tables if they do not exist."""
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS revoked_tokens (
                token_sha256 TEXT PRIMARY KEY,
                expires_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pending_original_deletions (
                stored_path TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                mime_type TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                phash TEXT NOT NULL,
                uploaded_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS scans (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                image_id TEXT NOT NULL,
                mode TEXT NOT NULL,
                selected_sources_json TEXT NOT NULL,
                mpi_ranks INTEGER NOT NULL,
                status TEXT NOT NULL,
                wall_time_ms REAL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (image_id) REFERENCES images(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS image_receipts (
                image_id TEXT PRIMARY KEY,
                receipt_json TEXT NOT NULL,
                tag TEXT NOT NULL,
                FOREIGN KEY (image_id) REFERENCES images(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS instagram_sources (
                image_id TEXT PRIMARY KEY,
                post_url TEXT,
                collected_at TEXT NOT NULL,
                FOREIGN KEY (image_id) REFERENCES images(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS scan_matches (
                id TEXT PRIMARY KEY,
                scan_id TEXT NOT NULL,
                source_category TEXT NOT NULL,
                source_ref TEXT NOT NULL,
                similarity_score REAL NOT NULL,
                is_exact_match INTEGER NOT NULL,
                mpi_rank INTEGER NOT NULL,
                processing_time_ms REAL NOT NULL,
                deepfake_score REAL,
                deepfake_label TEXT,
                deepfake_model TEXT,
                metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (scan_id) REFERENCES scans(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS scan_details (
                scan_id TEXT PRIMARY KEY,
                details_json TEXT NOT NULL,
                FOREIGN KEY (scan_id) REFERENCES scans(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS gpu_jobs (
                id TEXT PRIMARY KEY,
                scan_id TEXT NOT NULL,
                status TEXT NOT NULL,
                gpu_device TEXT,
                kernel_time_ms REAL,
                inference_time_ms REAL,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY (scan_id) REFERENCES scans(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                curr_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS gpu_job_details (
                job_id TEXT PRIMARY KEY,
                manifest_json TEXT NOT NULL,
                telemetry_json TEXT,
                FOREIGN KEY (job_id) REFERENCES gpu_jobs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS nccia_reports (
                id TEXT PRIMARY KEY,
                scan_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                consent_given INTEGER NOT NULL,
                pdf_path TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (scan_id) REFERENCES scans(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS report_documents (
                report_id TEXT PRIMARY KEY,
                encrypted_pdf BLOB NOT NULL,
                sha256 TEXT NOT NULL,
                FOREIGN KEY (report_id) REFERENCES nccia_reports(id) ON DELETE CASCADE
            );
            """
        )
