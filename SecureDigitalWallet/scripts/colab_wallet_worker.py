"""Run the existing wallet inference workers inside a CUDA runtime."""
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


MODEL_CACHE = Path(os.environ.get("SDW_GPU_MODEL_CACHE", "/content/.sdw-model-cache"))
DEPENDENCIES = {
    "general": ("transformers==4.57.6", "numba"),
    "face_swap": ("opencv-python-headless==5.1.0.95", "timm==1.0.32", "numba"),
    "reference": ("opencv-python-headless==5.1.0.95", "onnxruntime-gpu[cuda,cudnn]==1.30.0", "numba"),
    "gend": ("opencv-python-headless==5.1.0.95", "transformers==4.57.6"),
}
DEPENDENCIES["gend_grace"] = DEPENDENCIES["gend"] + ("onnxruntime-gpu[cuda,cudnn]==1.30.0",)
DEPENDENCIES["still_photo"] = DEPENDENCIES["gend_grace"]
DEPENDENCIES["gend_rescue"] = DEPENDENCIES["gend"]
DEPENDENCIES["gend_review"] = DEPENDENCIES["gend_grace"]
DEPENDENCIES["gend_deepguard"] = DEPENDENCIES["gend_grace"] + ("timm==1.0.32", "numba")
DEPENDENCIES["gend_context"] = DEPENDENCIES["gend_deepguard"]
DEPENDENCIES["gend_paired"] = DEPENDENCIES["gend_consensus"] = DEPENDENCIES["gend_context"]


def prepare(detector):
    # An already prepared runtime lets pip reuse its installed inference packages.
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *DEPENDENCIES[detector]], check=True)


def run(detector, folder, job):
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("An NVIDIA GPU runtime is required.")
    output = folder / "worker-result.zip"
    device_log = subprocess.check_output(["nvidia-smi"], text=True, timeout=20)
    model_cache = MODEL_CACHE / detector if detector in ("face_swap", "reference") else MODEL_CACHE / "gend"
    if detector == "general":
        notebook = json.loads(Path("kaggle/phase5_gpu_worker.ipynb").read_text(encoding="utf-8"))
        source = "\n\n".join("".join(notebook["cells"][i]["source"]) for i in (2, 3))
        os.environ.update(JOB_ZIP_PATH=str(job), SDW_GPU_RESULTS_DIR=str(folder))
        namespace = {"__name__": "__main__"}
        exec(compile(source, "phase5_gpu_worker.ipynb", "exec"), namespace)
        namespace["output_path"].replace(output)
    elif detector == "face_swap":
        from scripts.run_face_swap_gpu_job import run as run_face_swap
        run_face_swap(job, output, model_cache, 50.0)
    elif detector == "reference":
        from scripts.run_reference_gpu_job import run as run_reference
        run_reference(job, output, model_cache)
    else:
        from scripts.run_gend_gpu_job import run as run_gend
        run_gend(job, output, model_cache)
    with ZipFile(output) as archive:
        result = json.loads(archive.read("gpu_results/results.json"))
    result["runtime_evidence"] = {
        "device": torch.cuda.get_device_name(0), "cuda": torch.version.cuda,
        "torch": torch.__version__, "compute_capability": torch.cuda.get_device_capability(0),
        "nvidia_smi": device_log,
    }
    verified = folder / "result.tmp"
    with ZipFile(verified, "w", ZIP_DEFLATED) as archive:
        archive.writestr("gpu_results/results.json", json.dumps(result))
    verified.replace(folder / "result.zip")
    output.unlink()


if __name__ == "__main__":
    detector, path, job, *options = sys.argv[1:]
    if "--prepared" not in options:
        prepare(detector)
    run(detector, Path(path), Path(job))
