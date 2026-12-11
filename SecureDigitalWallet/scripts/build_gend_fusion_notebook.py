"""Build the one-click Colab notebook for the reference-free fusion comparison."""

import json
from pathlib import Path

from scripts.build_automated_demo_notebook import code


root = Path(__file__).resolve().parents[1]
notebook = json.loads((root / "kaggle/gend_multiview_cuda.ipynb").read_bytes())
intro = {"cell_type": "markdown", "metadata": {}, "source": [
    "# Secure Digital Wallet · GenD upgrade comparison\n",
    "Run all on a T4. Score the exact previous 48 inputs and 48 fresh inputs without reference images."
]}
notebook["cells"] = [intro, *notebook["cells"][1:10], notebook["cells"][12]]
for name in ("forensic_engine/detector_spec.py", "forensic_engine/gend_face.py", "forensic_engine/gend_pe.py",
             "benchmarks/gend_fusion_selection.json", "benchmarks/benchmark_gend_fusion.py",
             "benchmarks/verify_gend_recovery_worker.py", "scripts/run_gend_gpu_job.py"):
    notebook["cells"].append(code("%%writefile " + name + "\n" + (root / name).read_text(encoding="utf-8")))
notebook["cells"].append(code("""subprocess.run([sys.executable, '-u', '-m', 'benchmarks.benchmark_gend_fusion'], check=True)
subprocess.run([sys.executable, '-u', '-m', 'benchmarks.verify_gend_recovery_worker'], check=True)
files.download('gend_fusion_cuda.json')
files.download('gend_recovery_results.zip')
"""))
notebook["metadata"].update(accelerator="GPU", gpuType="T4")
(root / "kaggle/gend_fusion_cuda.ipynb").write_text(json.dumps(notebook, indent=1) + "\n", encoding="utf-8")
