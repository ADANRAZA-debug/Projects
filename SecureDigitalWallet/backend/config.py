"""Centralized configuration for SecureDigitalWallet."""
import os
from pathlib import Path
from pydantic_settings import BaseSettings

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    APP_NAME: str = "SecureDigitalWallet"
    SECRET_KEY: str | None = os.getenv("SDW_SECRET_KEY")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120

    DATABASE_PATH: Path = BASE_DIR / "secure_wallet.db"
    PRIVATE_EVIDENCE_DIR: Path = BASE_DIR / "private_evidence"

    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB
    ALLOWED_MIME_TYPES: set[str] = {"image/jpeg", "image/png", "image/webp"}
    PHASH_SIMILARITY_THRESHOLD: float = 60.0


settings = Settings()
settings.PRIVATE_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
