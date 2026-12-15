import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from backend import kaggle_gpu
from backend.colab_gpu import ColabError
from backend.config import settings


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
            (Path(args[4]) / kaggle_gpu.RESULT_NAME).write_text(json.dumps(telemetry))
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

    def cli(*args, **_):
        calls.append(args[1])
        if args[1] == "push":
            assert "NvidiaL4" in args
            assert "DEVICE = 'L4'" in (Path(args[3]) / "wallet_batch.py").read_text()
        if args[1] == "status":
            return f'{args[2]} has status "KernelWorkerStatus.COMPLETE"'
        if args[1] == "output":
            (Path(args[4]) / kaggle_gpu.RESULT_NAME).write_text(json.dumps({"gpu_device": "Tesla T4"}))

    monkeypatch.setattr(kaggle_gpu, "cli", cli)
    with pytest.raises(ColabError, match="no valid NVIDIA L4 result"):
        kaggle_gpu.run_job(job_archive(), "gend", 4096, lambda _: None)
    assert calls == ["push", "status", "output", "delete"]


def test_kaggle_failure_identifies_missing_cuda_from_probe(monkeypatch):
    probe = {"requested": "T4", "device": None, "cuda_available": False}
    monkeypatch.setattr(kaggle_gpu, "cli", lambda *args, **kwargs: json.dumps([
        {"data": "SDW_GPU_CHECK=" + json.dumps(probe)}
    ]))
    assert "without usable CUDA" in kaggle_gpu.failed_batch_message("wallet-test/batch", "T4")
