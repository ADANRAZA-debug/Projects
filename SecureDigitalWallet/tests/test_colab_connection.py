import httpx
import pytest
from fastapi import HTTPException, Request

from backend import colab_gpu, colab_login, gpu_jobs, local_gpu


def test_quota_and_expired_authorization_have_distinct_statuses():
    response = httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})
    with pytest.raises(colab_gpu.ColabError, match="quota") as error:
        colab_gpu.check_response(response, control=True)
    assert error.value.status == "Unavailable"
    with pytest.raises(colab_gpu.ColabError, match="authorization expired") as error:
        colab_gpu.check_response(httpx.Response(401))
    assert error.value.status == "Disconnected"
    with pytest.raises(colab_gpu.ColabError, match="session expired"):
        colab_gpu.check_response(httpx.Response(404))


def test_reconnect_probes_cuda_and_cleans_its_own_kernel(monkeypatch):
    monkeypatch.setenv("SDW_COLAB_RUNTIME", "runtimes/wallet-test")
    monkeypatch.setenv("SDW_COLAB_APPROVED_RUNTIME", "1")
    base = "https://test.prod.colab.dev"
    monkeypatch.setattr(colab_gpu, "runtime_connection", lambda *_: (base, "test", None))
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(
        201 if req.method == "POST" else 200, json={"id": "64f3153d-5689-4b81-be1d-f6ea4018be1d"}
    )))
    monkeypatch.setattr(colab_gpu.httpx, "Client", lambda **_: client)
    called = []
    monkeypatch.setattr(colab_gpu, "verify_device", lambda *_: called.append("cuda"))
    monkeypatch.setattr(colab_gpu, "cleanup", lambda *args: called.extend(args[-1]))
    assert colab_gpu.connection_status(verify_cuda=True)["state"] == "Connected"
    assert called == ["cuda", "api/kernels/64f3153d-5689-4b81-be1d-f6ea4018be1d"]


def test_recovery_timeout_does_not_restart_execution():
    stages = []
    with pytest.raises(colab_gpu.ColabError, match="did not confirm completion"):
        colab_gpu.recover_execution(None, "runtimes/wallet-test", "", "", stages.append, seconds=0)
    assert stages == ["Recovering the original Colab job"]


def test_disconnected_status_has_no_transport_details(monkeypatch):
    monkeypatch.setenv("SDW_COLAB_RUNTIME", "runtimes/wallet-test")
    monkeypatch.setenv("SDW_COLAB_APPROVED_RUNTIME", "1")

    def offline(*args):
        raise httpx.ConnectError("internal URL and provider details")

    monkeypatch.setattr(colab_gpu, "runtime_connection", offline)
    status = colab_gpu.connection_status()
    assert status["state"] == "Disconnected"
    assert "internal URL" not in status["message"]


def test_quota_project_error_does_not_request_sign_in_again():
    reply = httpx.Response(403, json={"error": {"details": [{"reason": "SERVICE_DISABLED"}]}})
    with pytest.raises(colab_gpu.ColabError, match="quota project") as error:
        colab_gpu.check_response(reply, control=True)
    assert error.value.status == "Unavailable"


def test_local_cuda_unavailable_stops_before_inference(monkeypatch):
    monkeypatch.setenv("SDW_LOCAL_CUDA", "1")

    def no_gpu(*args, **kwargs):
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(local_gpu.subprocess, "run", no_gpu)
    stages = []
    with pytest.raises(colab_gpu.ColabError, match="NVIDIA CUDA device"):
        local_gpu.run_job(b"no image input", "general", 4096, stages.append)
    assert stages == ["Checking the local NVIDIA runtime"]


def test_google_login_opens_chrome_using_isolated_credentials(monkeypatch, tmp_path):
    monkeypatch.delenv("SDW_GCLOUD", raising=False)
    monkeypatch.setattr(colab_login, "config_dir", lambda: tmp_path / "wallet-auth")
    monkeypatch.setattr(colab_login.shutil, "which", lambda name: name)
    calls = []

    def run(command, **options):
        calls.append((command, options))
        colab_login.credentials_file().write_text("{}")

    monkeypatch.setattr(colab_login.subprocess, "run", run)
    colab_login.open_google_login()
    [(command, options)] = calls
    assert command[:4] == ["gcloud", "auth", "application-default", "login"]
    assert "--disable-quota-project" in command
    assert options["env"]["BROWSER"] == '"chrome" %s'
    assert options["env"]["CLOUDSDK_CONFIG"] == str(tmp_path / "wallet-auth")
    assert options["timeout"] == 300


def test_google_login_requires_local_origin_and_approved_runtime(monkeypatch):
    monkeypatch.delenv("SDW_KAGGLE_OWNER", raising=False)
    monkeypatch.delenv("SDW_LOCAL_CUDA", raising=False)
    monkeypatch.setenv("SDW_COLAB_RUNTIME", "runtimes/wallet-test")
    monkeypatch.delenv("SDW_COLAB_APPROVED_RUNTIME", raising=False)
    calls = []

    def request(origin):
        return Request({"type": "http", "path": "/", "scheme": "http", "server": ("localhost", 8000),
                        "client": ("127.0.0.1", 1234), "headers": [(b"origin", origin.encode())]})

    def connection(*, reconnect=False):
        calls.append("probe CUDA" if reconnect else "check status")
        return {"state": "Connected"} if reconnect else {"authorization_required": True}

    monkeypatch.setattr(gpu_jobs, "cached_connection", connection)
    monkeypatch.setattr(colab_login, "open_google_login", lambda: calls.append("open Chrome"))
    with pytest.raises(HTTPException) as blocked:
        gpu_jobs.authorize_google_gpu(request("http://localhost:8000"), {})
    assert blocked.value.status_code == 409
    monkeypatch.setenv("SDW_COLAB_APPROVED_RUNTIME", "1")
    with pytest.raises(HTTPException) as blocked:
        gpu_jobs.authorize_google_gpu(request("https://outside.invalid"), {})
    assert blocked.value.status_code == 403
    assert not calls
    assert gpu_jobs.authorize_google_gpu(request("http://localhost:8000"), {})["state"] == "Connected"
    assert calls == ["check status", "open Chrome", "probe CUDA"]
