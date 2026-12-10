"""Generate the standalone CUDA comparison notebook from its source modules."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "forensic_engine/detector_spec.py",
    "forensic_engine/face_swap.py",
    "benchmarks/benchmark_face_swaps.py",
    "benchmarks/compare_face_swap_models.py",
    "benchmarks/openrl_face_swap_extended_selection.json",
    "scripts/run_face_swap_gpu_job.py",
)


def cell(kind, text):
    result = {"cell_type": kind, "metadata": {}, "source": text.splitlines(keepends=True)}
    if kind == "code":
        result.update(execution_count=None, outputs=[])
    return result


def build_grace():
    paths = ("forensic_engine/detector_spec.py", "forensic_engine/face_swap.py",
             "benchmarks/benchmark_grace.py", "benchmarks/grace_fresh_selection.json")
    cells = [
        cell("markdown", "# GRACE CUDA evaluation\nScores 48 still photos and 48 RTFS frames. "
             "The notebook retrieves public research inputs and verifies each source and RGB digest."),
        cell("code", "import sys\nimport subprocess\nimport torch\n"
             "assert torch.cuda.is_available(), 'Select a GPU runtime first.'\n"
             "version = torch.version.cuda.split('.')[0]\n"
             "ort_package = {'12': 'onnxruntime-gpu[cuda,cudnn]==1.26.0', "
             "'13': 'onnxruntime-gpu[cuda,cudnn]==1.30.0'}[version]\n"
             "subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', ort_package, "
             "'opencv-python-headless==5.1.0.95', 'pillow==13.0.0', 'timm==1.0.32', 'numba-cuda'], check=True)"),
        cell("code", "from pathlib import Path\n"
             "for folder in ('forensic_engine', 'benchmarks'):\n"
             "    Path(folder).mkdir(exist_ok=True)\n    Path(folder, '__init__.py').touch()"),
    ]
    for filename in paths:
        cells.append(cell("code", f"%%writefile {filename}\n" + (ROOT / filename).read_text(encoding="utf-8")))
    cells.extend([
        cell("code", "subprocess.run([sys.executable, '-m', 'benchmarks.benchmark_grace', '--device', 'cuda'], check=True)"),
        cell("code", "from google.colab import files\nfiles.download('artifacts/grace_comparison.json')"),
    ])
    notebook = {"cells": cells, "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"},
                "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
                "nbformat": 4, "nbformat_minor": 4}
    (ROOT / "kaggle/grace_cuda_comparison.ipynb").write_text(json.dumps(notebook, indent=1) + "\n", encoding="utf-8")


def build_reference():
    paths = ("backend/fingerprint.py", "forensic_engine/detector_spec.py", "forensic_engine/face_swap.py",
             "forensic_engine/reference_face.py", "benchmarks/benchmark_grace.py",
             "benchmarks/benchmark_reference_swaps.py", "benchmarks/reference_unseen_selection.json",
             "scripts/run_reference_gpu_job.py")
    cells = [
        cell("markdown", "# SecureDigitalWallet reference face check on CUDA\n"
             "Select an NVIDIA GPU runtime. The benchmark fetches the public pairs, verifies decoded RGB, "
             "and prints the decision at the wallet's frozen 0.50 cosine cutoff. The JSON records the NVIDIA "
             "device, executed CUDA operations, per-image scores and CPU/GPU pixel agreement."),
        cell("code", "import subprocess\nimport sys\nimport torch\n"
             "assert torch.cuda.is_available(), 'Select a GPU runtime first.'\n"
             "major = torch.version.cuda.split('.')[0]\n"
             "ort_package = {'12': 'onnxruntime-gpu[cuda,cudnn]==1.26.0', "
             "'13': 'onnxruntime-gpu[cuda,cudnn]==1.30.0'}[major]\n"
             "subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', ort_package, "
             "'opencv-python-headless==5.1.0.95', 'pillow==13.0.0', 'timm==1.0.32', 'numba-cuda', 'imagehash'], check=True)"),
        cell("code", "from pathlib import Path\n"
             "for folder in ('backend', 'forensic_engine', 'benchmarks', 'scripts'):\n"
             "    Path(folder).mkdir(exist_ok=True)\n    Path(folder, '__init__.py').touch()"),
    ]
    for filename in paths:
        cells.append(cell("code", f"%%writefile {filename}\n" + (ROOT / filename).read_text(encoding="utf-8")))
    cells.extend([
        cell("code", "subprocess.run([sys.executable, '-m', 'benchmarks.benchmark_reference_swaps', "
             "'--manifest', 'benchmarks/reference_unseen_selection.json', '--device', 'cuda', "
             "'--output', 'reference_unseen_cuda.json'], check=True)"),
        cell("code", "from google.colab import files\nfiles.download('reference_unseen_cuda.json')"),
        cell("markdown", "## Optional wallet export\nFor an authorized wallet job, upload its ZIP as `gpu_job.zip`. "
             "The ZIP contains the decrypted reference original. Run the next cell, then import "
             "`reference_gpu_results.zip` using the same wallet job ID."),
        cell("code", "if Path('gpu_job.zip').is_file():\n"
             "    subprocess.run([sys.executable, '-m', 'scripts.run_reference_gpu_job', 'gpu_job.zip'], check=True)\n"
             "    files.download('reference_gpu_results.zip')"),
    ])
    notebook = {"cells": cells, "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"},
                "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
                "nbformat": 4, "nbformat_minor": 4}
    (ROOT / "kaggle/reference_face_cuda.ipynb").write_text(json.dumps(notebook, indent=1) + "\n", encoding="utf-8")


def main():
    cells = [
        cell("markdown", "# SecureDigitalWallet face-swap CUDA comparison\n"
             "Run the cells on an NVIDIA runtime. Two pinned public datasets provide genuine and corresponding "
             "face-swap photos. Both models use the same 50% cutoff. The run prints every decision and saves "
             "scores, CUDA timings, and a pixel-by-pixel preprocessing check."),
        cell("code", '%pip -q install "transformers==4.57.6" "opencv-python-headless==5.1.0.95" "timm==1.0.32" numba-cuda'),
        cell("code", "from pathlib import Path\n\n"
             "for folder in ('forensic_engine', 'benchmarks', 'scripts'):\n"
             "    Path(folder).mkdir(exist_ok=True)\n"
             "    Path(folder, '__init__.py').touch()"),
    ]
    for filename in SOURCES:
        cells.append(cell("code", f"%%writefile {filename}\n" + (ROOT / filename).read_text(encoding="utf-8")))
    cells.extend([
        cell("code", "import subprocess\nimport sys\n\n"
             "subprocess.run([sys.executable, '-m', 'benchmarks.compare_face_swap_models', '--device', 'cuda'], check=True)"),
        cell("code", "from google.colab import files\nfiles.download('artifacts/face_swap_comparison.json')"),
        cell("markdown", "## Run a wallet export\nUpload the job ZIP as `gpu_job.zip` and run the optional "
             "cell below. Import the downloaded result ZIP into the same wallet job."),
        cell("code", "if Path('gpu_job.zip').is_file():\n"
             "    subprocess.run([sys.executable, '-m', 'scripts.run_face_swap_gpu_job', 'gpu_job.zip'], check=True)\n"
             "    files.download('face_swap_gpu_results.zip')"),
    ])
    notebook = {"cells": cells, "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"},
                "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
                "nbformat": 4, "nbformat_minor": 4}
    (ROOT / "kaggle/face_swap_comparison.ipynb").write_text(json.dumps(notebook, indent=1) + "\n", encoding="utf-8")
    build_grace()
    if (ROOT / "benchmarks/reference_unseen_selection.json").is_file():
        build_reference()


if __name__ == "__main__":
    main()
