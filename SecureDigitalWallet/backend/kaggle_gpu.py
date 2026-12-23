"""Submit an approved public-data batch through the official Kaggle CLI."""
import base64
import hmac
import io
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from backend.colab_gpu import ColabError, WORKER_FILES
from backend.config import BASE_DIR, settings


MAX_IMAGE_BYTES = 750_000
RUN_SECONDS = 1200
QUEUE_SECONDS = 3600
ACCELERATORS = {"NvidiaTeslaT4": "T4", "NvidiaL4": "L4"}
RESULT_NAME = "wallet-scores.json"
RESULT_DOMAIN = b"SecureDigitalWallet Kaggle result v1\x00"
log = logging.getLogger(__name__)


def owner():
    return os.getenv("SDW_KAGGLE_OWNER", "").strip().lower()


def configured():
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,48}", owner()))


def accelerator():
    value = os.getenv("SDW_KAGGLE_ACCELERATOR", "NvidiaTeslaT4")
    if value not in ACCELERATORS:
        raise ColabError("Select NvidiaTeslaT4 or NvidiaL4 for the Kaggle batch.", "Unavailable")
    return value


def cli(*args, timeout=60):
    executable = os.getenv("SDW_KAGGLE_CLI") or shutil.which("kaggle")
    if not executable:
        raise ColabError("Install the official Kaggle CLI on the wallet computer.", "Unavailable")
    try:
        response = subprocess.run([executable, *args], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", stdin=subprocess.DEVNULL, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ColabError("The Kaggle CLI did not respond. Check the connection and job status.") from None
    details = response.stdout + "\n" + response.stderr
    diagnostic = details.lower()
    if "authentication required" in diagnostic or response.returncode:
        if "accelerator" in diagnostic and any(word in diagnostic for word in ("permission", "not allowed", "not available", "403", "invalid")):
            raise ColabError("This Kaggle account cannot request the selected GPU accelerator.", "Unavailable")
        if "quota" in diagnostic or "resource_exhausted" in diagnostic:
            raise ColabError("Kaggle reported exhausted GPU quota or unavailable capacity.", "Unavailable")
        if any(word in diagnostic for word in ("authentication required", "401", "403", "phone verif")):
            raise ColabError("Authorize the official Kaggle CLI for a GPU-enabled account.", "Unavailable")
        raise ColabError("Kaggle could not complete the requested batch operation.")
    # Kaggle 2.2.5 can prepend an upgrade notice even in JSON mode.
    first, newline, rest = response.stdout.partition("\n")
    if newline and first.startswith("Warning: Looks like you're using an outdated `kaggle` version"):
        return rest
    return response.stdout


def connection_status(*, verify_cuda=False):
    if not configured():
        return {"state": "Unavailable", "message": "Set SDW_KAGGLE_OWNER to your GPU-enabled Kaggle account."}
    try:
        device = ACCELERATORS[accelerator()]
        quotas = json.loads(cli("quota", "--format", "json", timeout=15))
    except ColabError as exc:
        return {"state": exc.status, "message": str(exc)}
    except ValueError:
        return {"state": "Disconnected", "message": "Kaggle returned an unreadable quota response."}
    if not isinstance(quotas, list):
        return {"state": "Disconnected", "message": "Kaggle returned an unreadable quota response."}
    for quota in quotas:
        if (isinstance(quota, dict) and quota.get("resource") == "GPU"
                and re.fullmatch(r"0+(?:\.0+)?h", str(quota.get("remaining", "")))):
            return {"state": "Unavailable", "message": "Kaggle reports no GPU quota remaining."}
    return {"state": "Connected", "message": f"Kaggle API reachable. The batch will verify {device} availability when scheduled."}


def write_batch(folder, job, detector, slug, device="T4", *, result_key=None):
    with ZipFile(io.BytesIO(job)) as archive:
        manifest = json.loads(archive.read("gpu_job/manifest.json"))
        candidates = {name: archive.read(name) for name in archive.namelist() if name.startswith("gpu_job/images/")}
    if "reference_sha256" in manifest or detector == "reference":
        raise ColabError("Kaggle batches support candidate-only classification.", "Unavailable")
    if sum(map(len, candidates.values())) > MAX_IMAGE_BYTES:
        raise ColabError("This Kaggle batch exceeds 750 KB. Select a smaller public-data batch.", "Unavailable")
    project = {path: base64.b64encode((BASE_DIR / path).read_bytes()).decode("ascii") for path in WORKER_FILES}
    images = {name: base64.b64encode(data).decode("ascii") for name, data in candidates.items()}
    header = f"DETECTOR = {detector!r}\nDEVICE = {device!r}\nSOURCE = {project!r}\nMANIFEST = {manifest!r}\nIMAGES = {images!r}\n"
    header += f"RESULT_KEY = {(result_key or secrets.token_bytes(32)).hex()!r}\nRESULT_DOMAIN = {RESULT_DOMAIN!r}\n"
    runner = (BASE_DIR / "scripts/kaggle_wallet_entry.py").read_text(encoding="utf-8")
    (folder / "wallet_batch.py").write_text(header + runner, encoding="utf-8")
    (folder / "kernel-metadata.json").write_text(json.dumps({
        "id": slug, "title": slug.split("/", 1)[1], "code_file": "wallet_batch.py", "language": "python",
        "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": True,
        "dataset_sources": [], "competition_sources": [], "kernel_sources": [],
    }), encoding="utf-8")


def failed_batch_message(slug, device):
    default = f"Kaggle did not complete the {device} batch. Review the account quota and CUDA configuration."
    try:
        entries = json.loads(cli("kernels", "logs", slug, timeout=20))
        for entry in entries:
            line = entry.get("data", "").strip()
            if not line.startswith("SDW_GPU_CHECK="):
                continue
            probe = json.loads(line.removeprefix("SDW_GPU_CHECK="))
            if probe.get("requested") == device and probe.get("cuda_available") is False:
                return f"Kaggle started the {device} batch without usable CUDA. No images were scored."
            actual = probe.get("device")
            if isinstance(actual, str) and re.fullmatch(r"[A-Za-z0-9 _.-]{1,80}", actual) and device not in actual.split():
                return f"Kaggle assigned {actual} to the {device} batch. No images were scored."
    except (ColabError, ValueError, AttributeError, TypeError):
        pass
    return default


def authenticated_result(path, key, limit):
    try:
        with path.open("rb") as handle:
            envelope = handle.read(4 * ((limit + 2) // 3) + 257)
        if len(envelope) > 4 * ((limit + 2) // 3) + 256:
            raise ValueError("Oversized envelope")
        document = json.loads(envelope)
        if not isinstance(document, dict) or document.keys() != {"result", "hmac_sha256"}:
            raise ValueError("Invalid result envelope")
        result = base64.b64decode(document["result"], validate=True)
        tag = document["hmac_sha256"]
        if (len(result) > limit or not isinstance(tag, str) or not re.fullmatch(r"[0-9a-f]{64}", tag)
                or not hmac.compare_digest(tag, hmac.digest(key, RESULT_DOMAIN + result, "sha256").hex())):
            raise ValueError("Unauthenticated result")
        return result
    except (OSError, ValueError, TypeError, RecursionError):
        raise ColabError("Kaggle result authentication failed. No results were imported.") from None


def read_batch(action, slug, *args):
    """Retry only reads of the same private job. Never resubmit or retry invalid data."""
    if action not in {"status", "output"}:
        raise ValueError("Expected a read operation")
    for attempt in range(3):
        try:
            return cli("kernels", action, slug, *args)
        except ColabError as exc:
            if exc.status != "Disconnected" or attempt == 2:
                raise
            log.warning("Kaggle %s interrupted. Retrying the same job.", action)
            time.sleep(5 * (attempt + 1))


def run_job(job, detector, max_result_bytes, progress):
    hardware = accelerator()
    device = ACCELERATORS[hardware]
    slug = f"{owner()}/sdw-batch-{uuid.uuid4().hex[:20]}"
    result_key = secrets.token_bytes(32)
    with tempfile.TemporaryDirectory(prefix="kaggle-", dir=settings.PRIVATE_EVIDENCE_DIR) as directory:
        folder = Path(directory)
        write_batch(folder, job, detector, slug, device, result_key=result_key)
        try:
            progress(f"Submitting a private Kaggle {device} batch")
            cli("kernels", "push", "-p", directory, "--accelerator", hardware, "-t", str(RUN_SECONDS))
            log.info("Kaggle accepted private %s batch %s", device, slug)
            deadline = time.monotonic() + QUEUE_SECONDS
            started = False
            while time.monotonic() < deadline:
                text = read_batch("status", slug)
                state = re.search(r'has status "(?:KernelWorkerStatus\.)?(\w+)"', text, re.IGNORECASE)
                if not state:
                    raise ColabError("Kaggle returned an unrecognized batch status.")
                stage = state.group(1).lower()
                if stage == "complete":
                    break
                if stage not in {"queued", "running", "new_script"}:
                    log.warning("Kaggle batch %s ended with status %s", slug, stage)
                    raise ColabError(failed_batch_message(slug, device))
                if stage == "running" and not started:
                    started = True
                    deadline = time.monotonic() + RUN_SECONDS + 60
                    log.info("Kaggle started %s batch %s", device, slug)
                progress(f"Running inference on Kaggle {device}" if started else f"Waiting for Kaggle {device} capacity")
                time.sleep(15)
            else:
                why = "running time limit" if started else "one-hour GPU queue limit"
                raise ColabError(f"The Kaggle {device} batch exceeded the {why}.", "Unavailable")
            progress("Downloading and verifying Kaggle results")
            read_batch("output", slug, "-p", directory, "--file-pattern", r"^wallet-scores\.json$")
            result = authenticated_result(folder / RESULT_NAME, result_key, max_result_bytes)
            try:
                metrics = json.loads(result)
            except (ValueError, RecursionError):
                metrics = None
            if not isinstance(metrics, dict) or device not in str(metrics.get("gpu_device")).split():
                raise ColabError(f"Kaggle returned no valid NVIDIA {device} result.")
            stream = io.BytesIO()
            with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
                archive.writestr("gpu_results/results.json", result)
            return stream.getvalue()
        finally:
            try:
                cli("kernels", "delete", slug, "--yes", timeout=30)
            except ColabError:
                log.warning("Could not confirm removal of private Kaggle batch %s", slug)
