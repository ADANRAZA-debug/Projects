import base64
import hmac
import io
import json
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from backend import kaggle_gpu
from backend.colab_gpu import ColabError
from backend.config import settings


def authenticated_envelope(telemetry, key):
    data = json.dumps(telemetry).encode()
    return {"result": base64.b64encode(data).decode(),
            "hmac_sha256": hmac.digest(key, kaggle_gpu.RESULT_DOMAIN + data, "sha256").hex()}


def job_archive(size=4):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("gpu_job/manifest.json", json.dumps({"job_id": "example"}))
        archive.writestr("gpu_job/images/example.jpg", b"a" * size)
    return stream.getvalue()


def test_kaggle_fetches_only_json_and_deletes_private_batch(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "PRIVATE_EVIDENCE_DIR", tmp_path)
    monkeypatch.setenv("SDW_KAGGLE_OWNER", "wallet-test")
    commands = []
    telemetry = {"job_id": "example", "gpu_device": "Tesla T4"}
    key = b"x" * 32
    monkeypatch.setattr(kaggle_gpu.secrets, "token_bytes", lambda size: key)

    def cli(*args, **kwargs):
        commands.append(args[:2])
        if args[1] == "push":
            folder = Path(args[3])
            metadata = json.loads((folder / "kernel-metadata.json").read_text())
            assert metadata["is_private"] is True
            assert metadata["enable_gpu"] is True and "NvidiaTeslaT4" in args
            source = (folder / "wallet_batch.py").read_text()
            compile(source, "wallet_batch.py", "exec")
            assert "gpu_job/reference/original" not in source
            assert not list(folder.glob("*.zip"))
        if args[1] == "status":
            return f'{args[2]} has status "KernelWorkerStatus.COMPLETE"'
        if args[1] == "output":
            assert args[-1] == r"^wallet-scores\.json$"
            (Path(args[4]) / kaggle_gpu.RESULT_NAME).write_text(json.dumps(authenticated_envelope(telemetry, key)))
        return ""

    monkeypatch.setattr(kaggle_gpu, "cli", cli)
    result = kaggle_gpu.run_job(job_archive(), "gend", 4096, lambda _: None)
    with ZipFile(io.BytesIO(result)) as archive:
        assert json.loads(archive.read("gpu_results/results.json")) == telemetry
    assert commands == [("kernels", action) for action in ("push", "status", "output", "delete")]
    assert not list(tmp_path.iterdir())


def test_kaggle_rejects_oversized_or_reference_inputs_before_upload(tmp_path):
    with pytest.raises(ColabError, match="750 KB"):
        kaggle_gpu.write_batch(tmp_path, job_archive(kaggle_gpu.MAX_IMAGE_BYTES + 1), "gend", "wallet-test/batch")
    with pytest.raises(ColabError, match="candidate-only"):
        kaggle_gpu.write_batch(tmp_path, job_archive(), "reference", "wallet-test/batch")
    assert not list(tmp_path.iterdir())


def test_kaggle_worker_uses_requested_l4_and_rejects_mismatched_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "PRIVATE_EVIDENCE_DIR", tmp_path)
    monkeypatch.setenv("SDW_KAGGLE_OWNER", "wallet-test")
    monkeypatch.setenv("SDW_KAGGLE_ACCELERATOR", "NvidiaL4")
    calls = []
    key = b"y" * 32
    monkeypatch.setattr(kaggle_gpu.secrets, "token_bytes", lambda size: key)

    def cli(*args, **_):
        calls.append(args[1])
        if args[1] == "push":
            assert "NvidiaL4" in args
            assert "DEVICE = 'L4'" in (Path(args[3]) / "wallet_batch.py").read_text()
        if args[1] == "status":
            return f'{args[2]} has status "KernelWorkerStatus.COMPLETE"'
        if args[1] == "output":
            envelope = authenticated_envelope({"gpu_device": "Tesla T4"}, key)
            (Path(args[4]) / kaggle_gpu.RESULT_NAME).write_text(json.dumps(envelope))

    monkeypatch.setattr(kaggle_gpu, "cli", cli)
    with pytest.raises(ColabError, match="no valid NVIDIA L4 result"):
        kaggle_gpu.run_job(job_archive(), "gend", 4096, lambda _: None)
    assert calls == ["push", "status", "output", "delete"]


def test_kaggle_rejects_unsigned_tampered_and_cross_job_results(tmp_path):
    key = b"a" * 32
    document = {"job_id": "bound", "gpu_device": "Tesla T4", "score": 61}
    envelope = authenticated_envelope(document, key)
    path = tmp_path / kaggle_gpu.RESULT_NAME
    path.write_text(json.dumps(envelope))
    assert json.loads(kaggle_gpu.authenticated_result(path, key, 4096)) == document
    with pytest.raises(ColabError, match="authentication failed"):
        kaggle_gpu.authenticated_result(path, b"b" * 32, 4096)
    for bad in (document, {**envelope, "result": authenticated_envelope({**document, "score": 99}, key)["result"]}):
        path.write_text(json.dumps(bad))
        with pytest.raises(ColabError, match="authentication failed"):
            kaggle_gpu.authenticated_result(path, key, 4096)


def test_kaggle_failure_identifies_missing_cuda_from_probe(monkeypatch):
    probe = {"requested": "T4", "device": None, "cuda_available": False}
    monkeypatch.setattr(kaggle_gpu, "cli", lambda *args, **kwargs: json.dumps([
        {"data": "SDW_GPU_CHECK=" + json.dumps(probe)}
    ]))
    assert "without usable CUDA" in kaggle_gpu.failed_batch_message("wallet-test/batch", "T4")


@pytest.mark.parametrize("remaining,state", [("0.00h", "Unavailable"), ("2.00h", "Connected")])
def test_kaggle_quota_status(monkeypatch, remaining, state):
    monkeypatch.setenv("SDW_KAGGLE_OWNER", "wallet-test")

    def quota(*args, **kwargs):
        assert args == ("quota", "--format", "json")
        return json.dumps([{"resource": "GPU", "remaining": remaining}])

    monkeypatch.setattr(kaggle_gpu, "cli", quota)
    assert kaggle_gpu.connection_status()["state"] == state


@pytest.mark.parametrize("diagnostic,state", [
    ("Authentication required", "Unavailable"), ("resource_exhausted: GPU quota", "Unavailable"),
    ("accelerator 403 not available", "Unavailable"), (None, "Disconnected"),
])
def test_kaggle_transport_diagnostics(monkeypatch, diagnostic, state):
    monkeypatch.setenv("SDW_KAGGLE_CLI", "kaggle")
    monkeypatch.setenv("SDW_KAGGLE_OWNER", "wallet-test")

    def command(args, **kwargs):
        if diagnostic is None:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        return subprocess.CompletedProcess(args, 0 if diagnostic == "Authentication required" else 1, "", diagnostic)

    monkeypatch.setattr(kaggle_gpu.subprocess, "run", command)
    assert kaggle_gpu.connection_status()["state"] == state


def test_kaggle_queue_timeout_cleans_up_without_fetching_results(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "PRIVATE_EVIDENCE_DIR", tmp_path)
    monkeypatch.setenv("SDW_KAGGLE_OWNER", "wallet-test")
    monkeypatch.setattr(kaggle_gpu, "QUEUE_SECONDS", 1)
    clock = iter([0, 0, 2])
    monkeypatch.setattr(kaggle_gpu, "time", type("Clock", (), {
        "monotonic": staticmethod(lambda: next(clock)), "sleep": staticmethod(lambda _: None),
    }))
    calls = []

    def cli(*args, **kwargs):
        calls.append(args[1])
        return 'wallet-test/batch has status "KernelWorkerStatus.QUEUED"'

    monkeypatch.setattr(kaggle_gpu, "cli", cli)
    with pytest.raises(ColabError, match="queue limit"):
        kaggle_gpu.run_job(job_archive(), "gend", 4096, lambda _: None)
    assert calls == ["push", "status", "delete"]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("action", ["status", "output"])
def test_interrupted_reads_keep_same_batch(monkeypatch, action):
    calls, waits = [], []

    def interrupted(*args):
        calls.append(args)
        if len(calls) < 3:
            raise ColabError("Disconnected")
        return "completed"

    monkeypatch.setattr(kaggle_gpu, "cli", interrupted)
    monkeypatch.setattr(kaggle_gpu.time, "sleep", waits.append)
    assert kaggle_gpu.read_batch(action, "test/private") == "completed"
    assert calls == [("kernels", action, "test/private")] * 3
    assert waits == [5, 10]
    with pytest.raises(ValueError):
        kaggle_gpu.read_batch("push", "test/private")


@pytest.mark.parametrize("state,limit", [("Unavailable", 1), ("Disconnected", 3)])
def test_read_retry_limit(monkeypatch, state, limit):
    calls = []

    def fail(*args):
        calls.append(args)
        raise ColabError("Stopped", state)

    monkeypatch.setattr(kaggle_gpu, "cli", fail)
    monkeypatch.setattr(kaggle_gpu.time, "sleep", lambda _: None)
    with pytest.raises(ColabError, match="Stopped"):
        kaggle_gpu.read_batch("status", "test/private")
    assert len(calls) == limit
