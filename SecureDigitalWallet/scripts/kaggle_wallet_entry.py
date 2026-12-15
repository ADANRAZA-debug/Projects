# The wallet prepends the pinned worker source, candidate manifest and image bytes.
import base64
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

import torch

available = torch.cuda.is_available()
actual = torch.cuda.get_device_name(0) if available else None
print("SDW_GPU_CHECK=" + json.dumps({"requested": DEVICE, "cuda_available": available,
                                     "device": actual, "torch_cuda": torch.version.cuda}), flush=True)
if not available or DEVICE not in actual.split():
    raise RuntimeError(f"This batch requires a real NVIDIA {DEVICE}.")

with tempfile.TemporaryDirectory(prefix="sdw-kaggle-") as directory:
    root = Path(directory)
    for path, encoded in SOURCE.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(encoded))
    job = root / "wallet-input.zip"
    with ZipFile(job, "w") as archive:
        archive.writestr("gpu_job/manifest.json", json.dumps(MANIFEST))
        for path, encoded in IMAGES.items():
            archive.writestr(path, base64.b64decode(encoded))
    subprocess.run([sys.executable, "-m", "scripts.colab_wallet_worker", DETECTOR, str(root), str(job)],
                   cwd=root, env={**os.environ, "SDW_GPU_MODEL_CACHE": str(root / "models")},
                   check=True, timeout=1100)
    with ZipFile(root / "result.zip") as archive:
        scores = archive.read("gpu_results/results.json")
    authentication = hmac.digest(bytes.fromhex(RESULT_KEY), RESULT_DOMAIN + scores, "sha256").hex()
    envelope = {"result": base64.b64encode(scores).decode("ascii"), "hmac_sha256": authentication}
    Path("/kaggle/working/wallet-scores.json").write_text(json.dumps(envelope), encoding="utf-8")
