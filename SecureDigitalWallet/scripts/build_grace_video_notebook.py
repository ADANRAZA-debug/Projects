"""Build the reference-free video and still-photo worker notebook from shipping files."""
import base64
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]


def main():
    payload = io.BytesIO()
    names = ("scripts/run_gend_gpu_job.py", "forensic_engine/gend_face.py", "forensic_engine/face_swap.py",
             "forensic_engine/grace_review.py", "forensic_engine/detector_spec.py", "forensic_engine/gend_dino.py")
    with ZipFile(payload, "w", ZIP_DEFLATED) as archive:
        for name in names:
            archive.writestr(name, (ROOT / name).read_bytes())
    encoded = base64.b64encode(payload.getvalue()).decode()
    chunks = "\n".join(repr(encoded[i:i+104]) for i in range(0,len(encoded),104))
    source = """import base64, io, subprocess, sys, tempfile
from pathlib import Path
from zipfile import ZipFile
from google.colab import files
work = Path(tempfile.mkdtemp(prefix='wallet-video-review-', dir='/content'))
with ZipFile(io.BytesIO(base64.b64decode(
""" + chunks + """
))) as archive:
    archive.extractall(work)
import torch
if not torch.cuda.is_available() or 'T4' not in torch.cuda.get_device_name(0).split():
    raise RuntimeError('Select a Tesla T4 runtime.')
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'transformers==4.57.6',
                'opencv-python-headless==5.1.0.95', 'pillow==13.0.0', 'timm==1.0.32',
                'onnxruntime-gpu[cuda,cudnn]==1.30.0'], check=True)
uploaded = files.upload()
if len(uploaded) != 1:
    raise ValueError('Choose one video or still-photo wallet export.')
job = work / 'job.zip'
job.write_bytes(next(iter(uploaded.values())))
output = work / 'video-review-results.zip'
subprocess.run([sys.executable, '-u', '-m', 'scripts.run_gend_gpu_job', str(job),
                '--output', str(output), '--cache', str(work / 'models')], cwd=work, check=True)
files.download(str(output))
"""
    heading = {"cell_type":"markdown","metadata":{},"source":[
        "# SecureDigitalWallet · reference-free photo and video frame review\n",
        "Export a portrait-video or still-photo review job. Use only images you may process in Colab. "
        "Run all on a T4, choose one job ZIP, and import the downloaded result into the wallet."
    ]}
    cell = {"cell_type":"code","metadata":{},"execution_count":None,"outputs":[],"source":source.splitlines(keepends=True)}
    notebook = {"nbformat":4,"nbformat_minor":4,"cells":[heading,cell],
                "metadata":{"accelerator":"GPU","gpuType":"T4","colab":{"provenance":[]},
                            "kernelspec":{"name":"python3","display_name":"Python 3"}}}
    (ROOT / "kaggle/grace_video_wallet.ipynb").write_text(json.dumps(notebook,indent=1)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
