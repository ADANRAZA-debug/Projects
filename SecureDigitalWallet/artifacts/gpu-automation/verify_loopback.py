"""Exercise the wallet over HTTP with a loopback Jupyter protocol double."""
import base64
import hashlib
import io
import json
import os
import re
import socket
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

import httpx
import uvicorn
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import Response
from websockets.sync import client as sockets

from backend import colab_gpu
from backend.config import settings
from backend.main import app
from mpi_engine.sources import demo_probe


def serve(application):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    address, port = listener.getsockname()
    server = uvicorn.Server(uvicorn.Config(application, log_level="error"))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    worker.start()
    for _ in range(100):
        if server.started:
            return server, worker, f"http://{address}:{port}"
        time.sleep(.05)
    raise RuntimeError("Loopback server did not start")


def verify(output, *, interrupt=False):
    proxy = FastAPI()
    files = {}
    events = []
    kernel_id = "54327b5c-c792-4c96-9ae6-84f6a7f63795"

    @proxy.post("/api/kernels", status_code=201)
    def start_kernel():
        events.append("kernel-created")
        return {"id": kernel_id}

    @proxy.put("/api/contents/{path:path}")
    def put_file(path: str, info: dict):
        if info["type"] == "file":
            files[path] = base64.b64decode(info["content"], validate=True)
        events.append("created:" + path.rsplit("/", 1)[-1])
        return {"path": path}

    @proxy.websocket("/api/kernels/{identity}/channels")
    async def channels(websocket: WebSocket, identity: str):
        assert identity == kernel_id
        assert websocket.headers[colab_gpu.PROXY_HEADER.lower()] == "loopback-token"
        await websocket.accept()
        request = await websocket.receive_json()
        code = request["content"]["code"]
        parent = request["header"]
        if "torch.cuda.is_available()" in code:
            assert not files
            events.append("cuda-check-requested")
        else:
            job_path, = (f for f in files if f.endswith("/job.enc"))
            dest = job_path.rsplit("/", 1)[0]
            assert code.count("scripts.colab_wallet_worker") == 1
            assert f"/{dest}" in code
            with ZipFile(io.BytesIO(files[f"{dest}/worker.zip"])) as worker:
                assert "scripts/colab_wallet_worker.py" in worker.namelist()
            sealed = files[job_path]
            key = bytes.fromhex(re.search(r"bytes.fromhex\('([0-9a-f]{64})'\)", code).group(1))
            data = AESGCM(key).decrypt(sealed[:12], sealed[12:], dest.encode())
            assert not sealed.startswith(b"PK")
            with ZipFile(io.BytesIO(data)) as job:
                manifest = json.loads(job.read("gpu_job/manifest.json"))
                assert "gpu_job/reference/original" not in job.namelist()
                for row in manifest["candidates"]:
                    assert "source_ref" not in row
                    assert hashlib.sha256(job.read("gpu_job/images/" + row["filename"])).hexdigest() == row["sha256"]
            result = {
                "job_id": manifest["job_id"], "model_revision": manifest["model_revision"], "threshold": 50.0,
                "gpu_device": "Loopback protocol double", "results": [
                    {"model_name": manifest["model_name"], "candidate_id": row["candidate_id"],
                     "sha256": row["sha256"], "deepfake_score": 26.0, "status": "scored"}
                    for row in manifest["candidates"]
                ],
            }
            result["runtime_evidence"] = {
                "device": result["gpu_device"], "cuda": "test", "torch": "test",
                "nvidia_smi": result["gpu_device"], "compute_capability": [0, 0],
            }
            result["cuda"] = {"grid": [14, 14], "block": [16, 16]}
            result["benchmark"] = [
                {"candidate_id": row["candidate_id"], "gpu": dict.fromkeys(
                    ("kernel_ms", "inference_ms", "h2d_ms", "d2h_ms"), 1)}
                for row in result["results"]
            ]
            buffer = io.BytesIO()
            with ZipFile(buffer, "w") as archive:
                archive.writestr("gpu_results/results.json", json.dumps(result))
            files[f"{dest}/result.zip"] = buffer.getvalue()
            files[f"{dest}/state.txt"] = b"complete"
            events.append("worker-execution-requested")
            if interrupt:
                events.append("websocket-interrupted")
                await websocket.close()
                return
        # A stale execution must not satisfy the current request.
        await websocket.send_json({"msg_type": "execute_reply", "parent_header": {"msg_id": "unrelated"},
                                   "content": {"status": "error"}})
        await websocket.send_json({"msg_type": "status", "parent_header": parent,
                                   "content": {"execution_state": "idle"}})
        await websocket.send_json({"msg_type": "execute_reply", "parent_header": parent,
                                   "content": {"status": "ok"}})

    @proxy.get("/files/{path:path}")
    def get_file(path: str):
        if path not in files:
            raise HTTPException(404)
        events.append("completion-recovered" if path.endswith("/state.txt") else "result-served")
        return Response(files[path], media_type="application/zip")

    @proxy.delete("/api/contents/{path:path}", status_code=204)
    def delete_file(path: str):
        files.pop(path, None)
        events.append("deleted:" + path.rsplit("/", 1)[-1])

    @proxy.delete("/api/kernels/{identity}", status_code=204)
    def delete_kernel(identity: str):
        assert identity == kernel_id
        events.append("kernel-deleted")

    remote_server, remote_thread, remote_url = serve(proxy)
    os.environ["SDW_COLAB_RUNTIME"] = "runtimes/wallet-loopback"
    os.environ["SDW_COLAB_APPROVED_RUNTIME"] = "1"
    with tempfile.TemporaryDirectory() as directory:
        settings.DATABASE_PATH = Path(directory) / "test.db"
        settings.PRIVATE_EVIDENCE_DIR = Path(directory) / "private"
        settings.PRIVATE_EVIDENCE_DIR.mkdir()
        # The fake provider runs only on loopback. The shipped code accepts Google HTTPS endpoints.
        colab_gpu.runtime_connection = lambda client, runtime: (
            remote_url, "loopback-token", datetime.now(timezone.utc) + timedelta(minutes=30)
        )
        connect = sockets.connect
        sockets.connect = lambda url, **options: connect(url.replace("wss://", "ws://", 1), **options)
        wallet_server, wallet_thread, wallet_url = serve(app)
        try:
            with httpx.Client(base_url=wallet_url, timeout=120, trust_env=False) as client:
                user = {"username": "loopback_gpu_test", "email": "loopback_gpu_test@example.com",
                        "password": "disposable-only"}
                client.post("/api/auth/register", json=user).raise_for_status()
                token = client.post("/api/auth/login", data=user).raise_for_status().json()["access_token"]
                headers = {"Authorization": f"Bearer {token}"}
                photo = client.post("/api/vault/upload", headers=headers,
                                    files={"file": ("synthetic.png", demo_probe(), "image/png")}).raise_for_status().json()
                scan = client.post("/api/scans/general", headers=headers,
                                   json={"image_id": photo["id"], "mpi_ranks": 2}).raise_for_status().json()
                result = client.post("/api/gpu-jobs/automatic/run", headers=headers,
                                     json={"scan_id": scan["scan_id"], "authorize_processing": True}).raise_for_status().json()
                review = client.get(f"/api/evidence/scans/{scan['scan_id']}/review", headers=headers).raise_for_status().json()
                assert result["status"] == "completed" and result["imported_count"] == 2
                assert all(row["score"] == 26 and row["verified"] for row in review["candidates"])
            assert events[:2] == ["kernel-created", "cuda-check-requested"]
            assert events.index("created:job.enc") < events.index("worker-execution-requested") < events.index("result-served")
            assert "kernel-deleted" in events and not files
            assert events.count("worker-execution-requested") == 1
            assert ("completion-recovered" in events) == interrupt
            report = {"live_http": True, "live_websocket": True, "mpi_ranks": scan["mpi_ranks"],
                      "provider": "Loopback Jupyter protocol double", "genuine_cuda": False,
                      "verified_results_imported": 2, "remote_files_deleted": True,
                      "interrupted_websocket_recovered": interrupt, "events": events}
            output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, indent=2))
        finally:
            wallet_server.should_exit = remote_server.should_exit = True
            wallet_thread.join(timeout=10)
            remote_thread.join(timeout=10)


if __name__ == "__main__":
    verify(Path("artifacts/gpu-automation/loopback-results.json"), interrupt=True)
