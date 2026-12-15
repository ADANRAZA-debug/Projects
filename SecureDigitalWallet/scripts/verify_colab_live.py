"""Verify the real wallet-to-Colab path on the packaged synthetic probe."""
import argparse
import json
from pathlib import Path
import tempfile

from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app
from mpi_engine.sources import demo_probe


def main(output):
    with tempfile.TemporaryDirectory(prefix="sdw-gpu-live-") as temp:
        settings.DATABASE_PATH = Path(temp) / "wallet.db"
        settings.PRIVATE_EVIDENCE_DIR = Path(temp) / "private"
        settings.PRIVATE_EVIDENCE_DIR.mkdir()
        with TestClient(app) as client:
            account = {"username": "gpu_verification", "email": "gpu_verification@example.com",
                       "password": "disposable-test-only"}
            client.post("/api/auth/register", json=account).raise_for_status()
            token = client.post("/api/auth/login", data=account).raise_for_status().json()["access_token"]
            client.headers["Authorization"] = "Bearer " + token
            connection = client.post("/api/gpu-jobs/automatic/reconnect").raise_for_status().json()
            if connection["state"] != "Connected":
                raise SystemExit(connection["message"])
            image = client.post("/api/vault/upload", files={"file": ("synthetic.png", demo_probe(), "image/png")})
            scan = client.post("/api/scans/general", json={"image_id": image.raise_for_status().json()["id"],
                                                          "mpi_ranks": 2}).raise_for_status().json()
            response = client.post("/api/gpu-jobs/automatic/run", json={
                "scan_id": scan["scan_id"], "detector": "general", "authorize_processing": True,
            })
            if response.is_error:
                raise SystemExit(response.json().get("detail", "Colab GPU verification failed."))
            job = response.json()
            stored = client.get(f"/api/gpu-jobs/{job['job_id']}").raise_for_status().json()
            telemetry = json.loads(stored["job"]["telemetry_json"])
            assert "T4" in telemetry["runtime_evidence"]["device"].split()
            assert telemetry["cuda"]["grid"] == [14, 14]
            assert all(row["deepfake_score"] is not None for row in stored["results"])
            assert job["imported_count"] == len(stored["results"]) == 2
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps({"job": job, "mpi_ranks": scan["mpi_ranks"], "telemetry": telemetry,
                                          "scores": [r["deepfake_score"] for r in stored["results"]]},
                                         indent=2) + "\n", encoding="utf-8")
            print(f"Verified {job['imported_count']} automatic imports on {telemetry['runtime_evidence']['device']}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/gpu-automation/live-t4.json"))
    main(parser.parse_args().output)
