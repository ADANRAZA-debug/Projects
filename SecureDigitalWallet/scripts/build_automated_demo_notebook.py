"""Build the self-contained Colab demo from the wallet source and the CUDA notebook."""

import base64
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]


def code(source):
    return {"cell_type": "code", "metadata": {}, "execution_count": None,
            "outputs": [], "source": source.splitlines(keepends=True)}


def build():
    worker = json.loads((ROOT / "kaggle/phase5_gpu_worker.ipynb").read_text(encoding="utf-8"))
    paths = {ROOT / "backend/requirements.txt", ROOT / "scripts/export_demo_job.py"}
    for directory in ("backend", "evidence_engine", "forensic_engine", "mpi_engine"):
        paths.update((ROOT / directory).glob("*.py"))
    source = io.BytesIO()
    with ZipFile(source, "w", ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            archive.writestr(path.relative_to(ROOT).as_posix(), path.read_bytes())
    encoded = base64.b64encode(source.getvalue()).decode()
    chunks = "\n".join(f"    {encoded[i:i + 100]!r}" for i in range(0, len(encoded), 100))
    intro = {"cell_type": "markdown", "metadata": {}, "source": [
        "# Secure Digital Wallet · Automated T4 demo\n",
        "Choose **Runtime → Run all**. This creates a disposable wallet with generated images, runs real MPI and CUDA, "
        "imports the scores and verifies the PDF preview digest. Use the wallet's automatic GPU scan for simulated handoff. "
        "The last cell downloads one archive containing the report and execution proof."
    ]}
    setup = code("""import base64
import io
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

def run(*command, **options):
    subprocess.run(command, check=True, **options)

devices = subprocess.check_output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], text=True)
if not any("T4" in device.split() for device in devices.splitlines()):
    raise RuntimeError("Select a T4 runtime and run the notebook again.")
workspace = Path(tempfile.mkdtemp(prefix="wallet-demo-", dir="/content"))
""")
    setup["source"] += code(
        f"source = base64.b64decode(\n{chunks}\n)\n"
        """with zipfile.ZipFile(io.BytesIO(source)) as project:
    project.extractall(workspace)
run("apt-get", "update", "-qq")
run("apt-get", "install", "-qq", "-y", "openmpi-bin", "libopenmpi-dev")
run(sys.executable, "-m", "pip", "install", "-q", "-r", str(workspace / "backend/requirements.txt"),
    "transformers==4.57.6", "numba-cuda", "safetensors", "matplotlib")
# Colab runs this disposable notebook VM as root. Open MPI requires these flags there.
if os.geteuid() == 0:
    os.environ.update(OMPI_ALLOW_RUN_AS_ROOT="1", OMPI_ALLOW_RUN_AS_ROOT_CONFIRM="1")
demo = workspace / "demo"
run(sys.executable, "-m", "scripts.export_demo_job", "--output", str(demo), cwd=workspace)
os.environ["JOB_ZIP_PATH"] = str(demo / "gpu_job.zip")
"""
    )["source"]
    finish = code("""from google.colab import files

run(sys.executable, "-m", "scripts.export_demo_job", "--output", str(demo),
    "--finish-synthetic-demo", str(output_path), cwd=workspace)
(demo / "pixel-proof.json").write_text(json.dumps(description, indent=2), encoding="utf-8")
figure.savefig(demo / "pixel-sensitivity.png", dpi=150)
delivery = workspace / "wallet-demo-proof.zip"
with zipfile.ZipFile(delivery, "w", zipfile.ZIP_DEFLATED) as archive:
    for file in (output_path, demo / "automated-demo-proof.json", demo / "evidence-final.pdf",
                 demo / "pixel-proof.json", demo / "pixel-sensitivity.png"):
        archive.write(file, file.name)
print("Proof archive SHA-256", hashlib.sha256(delivery.read_bytes()).hexdigest())
files.download(str(delivery))
""")
    worker["cells"] = [intro, setup, worker["cells"][2], worker["cells"][3], worker["cells"][8], finish]
    worker["metadata"].update(accelerator="GPU", gpuType="T4")
    output = ROOT / "kaggle/automated_wallet_demo.ipynb"
    output.write_text(json.dumps(worker, indent=1) + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    build()
