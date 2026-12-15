"""Send an approved wallet job to an existing Google Colab API runtime."""
import base64
import io
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit, urlunsplit
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.config import BASE_DIR
from backend.colab_login import credentials_file


MAX_INPUT_BYTES = 32 * 1024 * 1024
COLAB_API = "https://colaboratory.googleapis.com/v1beta"
COLAB_SCOPE = "https://www.googleapis.com/auth/colaboratory"
PROXY_HEADER = "X-Colab-Runtime-Proxy-Token"
# Google also lists opaque, service-assigned IDs for existing notebook runtimes.
RUNTIME_NAME = re.compile(r"runtimes/[A-Za-z0-9][A-Za-z0-9._~-]{0,127}", re.ASCII)
WORKER_FILES = (
    "scripts/colab_wallet_worker.py", "scripts/run_face_swap_gpu_job.py",
    "scripts/run_gend_gpu_job.py", "scripts/run_reference_gpu_job.py",
    "forensic_engine/detector_spec.py", "forensic_engine/face_swap.py", "forensic_engine/gend_face.py",
    "forensic_engine/gend_dino.py", "forensic_engine/grace_review.py", "forensic_engine/reference_face.py",
    "kaggle/phase5_gpu_worker.ipynb",
)
log = logging.getLogger(__name__)


class ColabError(RuntimeError):
    """A short, user-facing provider failure, with no credentials or image data."""

    def __init__(self, message, status="Disconnected", *, recoverable=False, authorization_required=False):
        super().__init__(message)
        self.status = status
        self.recoverable = recoverable
        self.authorization_required = authorization_required


def configured():
    return os.getenv("SDW_COLAB_APPROVED_RUNTIME") == "1" and bool(
        RUNTIME_NAME.fullmatch(os.getenv("SDW_COLAB_RUNTIME", "").strip())
    )


def runtime_connection(client, runtime):
    token = os.getenv("SDW_COLAB_ACCESS_TOKEN", "").strip()
    quota_project = os.getenv("SDW_COLAB_QUOTA_PROJECT", "").strip()
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
        if quota_project:
            headers["x-goog-user-project"] = quota_project
    else:
        try:
            import google.auth
            from google.auth.exceptions import GoogleAuthError
            from google.auth.transport.requests import Request
        except ImportError:
            raise ColabError("Install the optional Colab authentication dependencies.", "Unavailable") from None
        try:
            options = {"scopes": [COLAB_SCOPE], "quota_project_id": quota_project or None}
            if credentials_file().is_file():
                credentials, _ = google.auth.load_credentials_from_file(str(credentials_file()), **options)
            else:
                credentials, _ = google.auth.default(**options)
            credentials.before_request(Request(), "GET", f"{COLAB_API}/{runtime}", headers)
        except GoogleAuthError:
            raise ColabError("Sign in to Google to authorize the Colab GPU.", authorization_required=True) from None
    response = client.get(f"{COLAB_API}/{runtime}", headers=headers)
    check_response(response, control=True)
    response.raise_for_status()
    data = response.json()
    if data.get("name") != runtime or data.get("runtimeSpec", {}).get("variant") != "VARIANT_GPU":
        raise ColabError("The configured Colab runtime must have an NVIDIA GPU.", "Unavailable")
    info = data["connectionInfo"]
    url = urlsplit(info["url"])
    if (url.scheme != "https" or not url.hostname or not url.hostname.endswith((".colab.dev", ".colab.googleusercontent.com"))
            or url.username or url.password or url.query or url.fragment or url.port not in (None, 443)
            or not isinstance(info["token"], str) or not info["token"]):
        raise ColabError("Colab returned an invalid runtime connection.")
    expires = datetime.fromisoformat(info["expireTime"].replace("Z", "+00:00"))
    return info["url"].rstrip("/"), info["token"], expires


def check_response(response, *, control=False):
    reasons = set()
    if control and response.status_code >= 400:
        try:
            details = response.json().get("error", {}).get("details", [])
            reasons = {str(item.get("reason", "")).upper() for item in details if isinstance(item, dict)}
        except (ValueError, AttributeError, TypeError):
            pass
    if reasons & {"SERVICE_DISABLED", "USER_PROJECT_DENIED", "CONSUMER_INVALID", "BILLING_DISABLED"}:
        raise ColabError("Google requires an authorized quota project with the Colab API enabled.", "Unavailable")
    if response.status_code == 429 or any("QUOTA" in reason or "INSUFFICIENT" in reason for reason in reasons):
        raise ColabError("Google reported a quota or rate limit. Wait for free capacity before retrying.", "Unavailable")
    if response.status_code in (409, 412, 503):
        raise ColabError("Colab cannot serve this GPU runtime right now. Reconnect when it is available.", "Unavailable")
    if response.status_code in (401, 403):
        raise ColabError("Google authorization expired or access was denied.",
                         authorization_required=control and (response.status_code == 401 or
                                                             "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in reasons))
    if response.status_code == 404:
        raise ColabError("Colab could not find the runtime or its session expired. Reconnect GPU.")
    response.raise_for_status()


def connection_status(*, verify_cuda=False):
    runtime = os.getenv("SDW_COLAB_RUNTIME", "").strip()
    if not configured():
        return {"state": "Unavailable", "message": "Configure an approved Colab API GPU runtime first."}
    try:
        with httpx.Client(timeout=8, follow_redirects=False) as client:
            base, token, _ = runtime_connection(client, runtime)
            headers = {PROXY_HEADER: token}
            check_response(client.get(f"{base}/api/kernels", headers=headers))
            if verify_cuda:
                kernel_id = start_kernel(client, base, headers)
                try:
                    verify_device(base, token, kernel_id)
                finally:
                    cleanup(client, base, headers, [f"api/kernels/{kernel_id}"])
    except ColabError as exc:
        return {"state": exc.status, "message": str(exc),
                **({"authorization_required": True} if exc.authorization_required and not os.getenv("SDW_COLAB_ACCESS_TOKEN") else {})}
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
        return {"state": "Disconnected", "message": "The wallet could not reach Google Colab."}
    return {"state": "Connected", "message": "The configured Colab GPU runtime is reachable."}


def start_kernel(client, base, headers):
    response = client.post(f"{base}/api/kernels", headers=headers, json={"name": "python3"})
    check_response(response)
    return str(uuid.UUID(response.json()["id"]))


def verify_device(base, token, kernel_id):
    try:
        execute(base, token, kernel_id,
                "import torch\nfrom cryptography.hazmat.primitives.ciphers.aead import AESGCM\n"
                "assert torch.cuda.is_available(), 'CUDA is unavailable'", 60)
    except ColabError as exc:
        if exc.recoverable:
            raise
        raise ColabError("Colab did not confirm NVIDIA CUDA. Select an available GPU runtime.", "Unavailable") from exc


def cleanup(client, base, headers, paths):
    for path in paths:
        try:
            response = client.delete(f"{base}/{path}", headers=headers, timeout=8)
            if response.status_code != 404:
                response.raise_for_status()
        except httpx.HTTPError:
            log.warning("Could not clean up one wallet job resource on the configured Colab runtime.")

def refreshed_headers(client, runtime, base, headers, expires):
    if (expires - datetime.now(timezone.utc)).total_seconds() > 120:
        return headers
    current_base, token, _ = runtime_connection(client, runtime)
    if current_base != base:
        raise ColabError("The configured Colab runtime changed before the job finished.")
    return {PROXY_HEADER: token}


def worker_bundle():
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name in WORKER_FILES:
            archive.write(BASE_DIR / name, name)
    return output.getvalue()


def execute(base, proxy_token, kernel_id, code, timeout):
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    session = uuid.uuid4().hex
    msg_id = uuid.uuid4().hex
    query = urlencode({"session_id": session, "colab-runtime-proxy-token": proxy_token})
    url = urlsplit(f"{base}/api/kernels/{kernel_id}/channels")
    socket_url = urlunsplit(("wss", url.netloc, url.path, query, ""))
    message = {
        "header": {"msg_id": msg_id, "username": "wallet", "date": datetime.now(timezone.utc).isoformat(),
                   "session": session, "msg_type": "execute_request", "version": "5.3"},
        "parent_header": {}, "metadata": {}, "buffers": [], "channel": "shell",
        "content": {"code": code, "silent": False, "store_history": False, "user_expressions": {},
                    "allow_stdin": False, "stop_on_error": True},
    }
    deadline = time.monotonic() + timeout
    reply = None
    idle = False
    try:
        with connect(socket_url, additional_headers={PROXY_HEADER: proxy_token},
                     open_timeout=20, close_timeout=3, max_size=1024 * 1024) as channel:
            channel.send(json.dumps(message))
            while reply is None or not idle:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                response = json.loads(channel.recv(timeout=remaining))
                if response.get("parent_header", {}).get("msg_id") != msg_id:
                    continue
                msg_type = response.get("msg_type") or response.get("header", {}).get("msg_type")
                content = response.get("content", {})
                if msg_type == "execute_reply":
                    reply = content.get("status", "error")
                    if reply != "ok":
                        raise ColabError("The Colab GPU worker stopped before producing results.")
                elif msg_type == "status" and content.get("execution_state") == "idle":
                    idle = True
    except TimeoutError:
        raise ColabError("The Colab GPU job timed out.", recoverable=True) from None
    except (WebSocketException, OSError, ValueError):
        raise ColabError("The Colab runtime connection closed or returned invalid data.", recoverable=True) from None


def recover_execution(client, runtime, base, folder, progress, seconds=75):
    """Look for a terminal marker from the original execution without submitting it again."""
    deadline = time.monotonic() + seconds
    headers = None
    expires = None
    progress("Recovering the original Colab job")
    while time.monotonic() < deadline:
        try:
            if expires is None or (expires - datetime.now(timezone.utc)).total_seconds() <= 120:
                current_base, token, expires = runtime_connection(client, runtime)
                if current_base != base:
                    raise ColabError("Colab replaced the runtime. Start a new job after reconnecting.")
                headers = {PROXY_HEADER: token}
            response = client.get(f"{base}/files/{folder}/state.txt", headers=headers, timeout=8)
            if response.status_code == 200:
                state = response.text.strip()
                if state == "complete":
                    return headers, expires
                if state == "failed":
                    raise ColabError("The Colab worker failed. Check runtime settings before starting another job.")
            elif response.status_code != 404:
                check_response(response)
        except httpx.TransportError:
            pass
        time.sleep(min(3, max(0, deadline - time.monotonic())))
    raise ColabError("Colab did not confirm completion of the interrupted job. Reconnect before trying again.")


def fetch_result(client, base, folder, headers, limit):
    with client.stream("GET", f"{base}/files/{folder}/result.zip", headers=headers) as response:
        check_response(response)
        result = bytearray()
        for chunk in response.iter_bytes():
            if len(result) + len(chunk) > limit:
                raise ColabError("The Colab result exceeds the wallet import limit.")
            result.extend(chunk)
    return bytes(result)


def run_job(job, detector, max_result_bytes, progress=lambda stage: None):
    runtime = os.getenv("SDW_COLAB_RUNTIME", "").strip()
    if not RUNTIME_NAME.fullmatch(runtime):
        raise ColabError("Configure a Colab API runtime on the wallet server first.")
    if len(job) > MAX_INPUT_BYTES:
        raise ColabError("The job exceeds the automatic Colab input limit.")
    folder = "content/sdw-" + uuid.uuid4().hex
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    sealed_job = nonce + AESGCM(key).encrypt(nonce, job, folder.encode())
    kernel_id = None
    created_folder = False
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        try:
            progress("Checking the NVIDIA runtime")
            base, token, expires = runtime_connection(client, runtime)
            headers = {PROXY_HEADER: token}
            kernel_id = start_kernel(client, base, headers)
            verify_device(base, token, kernel_id)
            created_folder = True
            progress("Transferring authorized images")
            response = client.put(f"{base}/api/contents/{folder}", headers=headers, json={"type": "directory"})
            check_response(response)
            for name, data in (("worker.zip", worker_bundle()), ("job.enc", sealed_job)):
                response = client.put(f"{base}/api/contents/{folder}/{name}", headers=headers, json={
                    "type": "file", "format": "base64", "content": base64.b64encode(data).decode("ascii"),
                })
                check_response(response)
            code = (
                "import subprocess, sys, tempfile\nfrom pathlib import Path\nfrom zipfile import ZipFile\n"
                "from cryptography.hazmat.primitives.ciphers.aead import AESGCM\n"
                f"job_dir = Path('/{folder}')\n"
                "marker = job_dir / 'state.txt'\n"
                "try:\n"
                "    with tempfile.TemporaryDirectory(prefix='sdw-worker-') as stage:\n"
                "        with ZipFile(job_dir / 'worker.zip') as source:\n"
                "            source.extractall(stage)\n"
                "        sealed = (job_dir / 'job.enc').read_bytes()\n"
                f"        key = bytes.fromhex('{key.hex()}')\n"
                "        private_job = Path(stage) / 'job.zip'\n"
                f"        private_job.write_bytes(AESGCM(key).decrypt(sealed[:12], sealed[12:], b'{folder}'))\n"
                "        (job_dir / 'job.enc').unlink(missing_ok=True)\n"
                "        subprocess.run([sys.executable, '-m', 'scripts.colab_wallet_worker', "
                f"{detector!r}, str(job_dir), str(private_job)], cwd=stage, stdout=subprocess.DEVNULL, "
                "stderr=subprocess.DEVNULL, timeout=1200, check=True)\n"
                "except BaseException:\n"
                "    marker.with_suffix('.tmp').write_text('failed')\n"
                "    marker.with_suffix('.tmp').replace(marker)\n"
                "    raise\n"
                "else:\n"
                "    marker.with_suffix('.tmp').write_text('complete')\n"
                "    marker.with_suffix('.tmp').replace(marker)\n"
                "finally:\n"
                "    (job_dir / 'job.enc').unlink(missing_ok=True)\n"
            )
            progress("Running the detector on CUDA")
            execution_deadline = time.monotonic() + 1250
            try:
                execute(base, token, kernel_id, code, 1250)
            except ColabError as exc:
                if not exc.recoverable:
                    raise
                headers, expires = recover_execution(
                    client, runtime, base, folder, progress,
                    seconds=max(30, execution_deadline - time.monotonic()),
                )
            headers = refreshed_headers(client, runtime, base, headers, expires)
            progress("Receiving and validating GPU results")
            try:
                return fetch_result(client, base, folder, headers, max_result_bytes)
            except httpx.TransportError:
                headers, expires = recover_execution(client, runtime, base, folder, progress)
                return fetch_result(client, base, folder, headers, max_result_bytes)
        except (httpx.HTTPError, OSError, KeyError, TypeError, ValueError):
            raise ColabError("Could not complete the transfer with the configured Colab runtime.") from None
        finally:
            if kernel_id or created_folder:
                try:
                    headers = refreshed_headers(client, runtime, base, headers, expires)
                except (ColabError, httpx.HTTPError, OSError, KeyError, TypeError, ValueError):
                    log.warning("Could not refresh the Colab connection for job cleanup.")
                paths = []
                if kernel_id:
                    paths.append(f"api/kernels/{kernel_id}")
                if created_folder:
                    paths.extend(f"api/contents/{folder}/{name}" for name in
                                 ("job.enc", "worker.zip", "result.zip", "result.tmp", "worker-result.zip",
                                  "state.txt", "state.tmp"))
                    paths.append(f"api/contents/{folder}")
                cleanup(client, base, headers, paths)
