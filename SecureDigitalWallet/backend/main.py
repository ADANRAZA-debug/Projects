"""FastAPI application entry point for SecureDigitalWallet."""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.audit import router as audit_router
from backend.auth import router as auth_router
from backend.config import BASE_DIR, settings
from backend.database import init_db
from backend.evidence import router as evidence_router
from backend.gpu_jobs import mark_interrupted_colab_jobs, router as gpu_jobs_router
from backend.instagram import router as instagram_router
from backend.scans import router as scans_router
from backend.vault import retry_original_deletions, router as vault_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    mark_interrupted_colab_jobs()
    retry_original_deletions()
    yield


app = FastAPI(title=settings.APP_NAME, version="0.1.0", lifespan=lifespan)

app.include_router(auth_router)
app.include_router(vault_router)
app.include_router(audit_router)
app.include_router(scans_router)
app.include_router(gpu_jobs_router)
app.include_router(instagram_router)
app.include_router(evidence_router)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": settings.APP_NAME}


frontend = BASE_DIR / "frontend" / "dist"
if (frontend / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="wallet-assets")

    @app.get("/", include_in_schema=False)
    def wallet_dashboard():
        return FileResponse(frontend / "index.html")
