"""Run the same CUDA worker on an NVIDIA machine controlled by the wallet operator."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from backend.colab_gpu import ColabError
from backend.config import BASE_DIR, settings


def configured():
    return os.getenv("SDW_LOCAL_CUDA") == "1"


def worker_python():
    return os.getenv("SDW_GPU_PYTHON") or sys.executable


def connection_status(*, verify_cuda=False):
    if not configured():
        return {"state": "Unavailable", "message": "Local CUDA is disabled."}
    try:
        query = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, check=True, timeout=8,
        )
        device = query.stdout.strip().splitlines()[0]
        if verify_cuda:
            subprocess.run(
                [worker_python(), "-c", "import torch; assert torch.cuda.is_available()"],
                cwd=BASE_DIR, capture_output=True, check=True, timeout=45,
            )
    except (OSError, subprocess.SubprocessError, IndexError):
        return {"state": "Unavailable", "message": "The local worker could not confirm an NVIDIA CUDA device."}
    return {"state": "Connected", "message": f"Local NVIDIA GPU available ({device})."}


def run_job(job, detector, max_result_bytes, progress):
    progress("Checking the local NVIDIA runtime")
    status = connection_status(verify_cuda=True)
    if status["state"] != "Connected":
        raise ColabError(status["message"], status["state"])
    with tempfile.TemporaryDirectory(prefix="gpu-", dir=settings.PRIVATE_EVIDENCE_DIR) as name:
        folder = Path(name)
        incoming = folder / "job.zip"
        incoming.write_bytes(job)
        cache = settings.PRIVATE_EVIDENCE_DIR / "gpu-model-cache"
        env = {**os.environ, "SDW_GPU_MODEL_CACHE": str(cache.resolve())}
        try:
            progress("Running the detector on local CUDA")
            subprocess.run([worker_python(), "-m", "scripts.colab_wallet_worker", detector,
                            str(folder), str(incoming), "--prepared"],
                           cwd=BASE_DIR, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=1200)
            progress("Verifying local GPU results")
            with (folder / "result.zip").open("rb") as handle:
                result = handle.read(max_result_bytes + 1)
        except subprocess.TimeoutExpired as exc:
            raise ColabError("The local GPU job timed out.", "Unavailable") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            raise ColabError("The local CUDA worker failed. Check its GPU dependencies.", "Unavailable") from exc
        if len(result) > max_result_bytes:
            raise ColabError("The GPU result exceeds the wallet import limit.")
        return result
