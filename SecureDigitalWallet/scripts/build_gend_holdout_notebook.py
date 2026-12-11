"""Package the frozen GenD benchmark as a one-click Colab T4 notebook."""

import json
from pathlib import Path

from scripts.build_automated_demo_notebook import code


root = Path(__file__).resolve().parents[1]
notebook = json.loads((root / "kaggle/gend_multiview_cuda.ipynb").read_text(encoding="utf-8"))
intro = {"cell_type": "markdown", "metadata": {}, "source": [
    "# Secure Digital Wallet · Reference-free held-out face-swap test\n",
    "Run all cells on a T4. The wallet's GenD worker receives each public candidate independently. "
    "Ground-truth labels are used after scoring. The download contains JSON and the worker result ZIP."
]}
payloads = ("benchmarks/benchmark_gend_holdout.py", "benchmarks/gend_holdout_selection.json")
notebook["cells"] = [intro, *notebook["cells"][1:10], *notebook["cells"][12:14]]
for name in payloads:
    notebook["cells"].append(code("%%writefile " + name + "\n" + (root / name).read_text(encoding="utf-8")))
notebook["cells"].append(code("""from zipfile import ZipFile, ZIP_DEFLATED
from google.colab import files
subprocess.run([sys.executable, '-u', '-m', 'benchmarks.benchmark_gend_holdout'], check=True)
proof = Path('artifacts/gend-holdout')
with ZipFile('wallet-gend-holdout-proof.zip', 'w', ZIP_DEFLATED) as archive:
    for name in ('gend_holdout_cuda.json', 'gend_results.zip'):
        archive.write(proof / name, name)
files.download('wallet-gend-holdout-proof.zip')
"""))
notebook["metadata"].update(accelerator="GPU", gpuType="T4")
(root / "kaggle/gend_holdout_cuda.ipynb").write_text(json.dumps(notebook, indent=1) + "\n", encoding="utf-8")
