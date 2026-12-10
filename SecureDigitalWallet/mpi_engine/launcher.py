"""Run the same MPI program from the API and the benchmark runner."""
import json
import os
import subprocess
import sys
from pathlib import Path

from backend.config import settings


def launch_search(sha256, phash, categories, ranks, count=25, owner=None):
    base_dir = Path(__file__).resolve().parents[1]
    launcher = os.environ.get("SDW_MPI_LAUNCHER", "mpiexec" if os.name == "nt" else "mpirun")
    options = [] if os.name == "nt" else ["--oversubscribe"]
    command = [launcher, *options, "-n", str(ranks), sys.executable, "-m", "mpi_engine.mpi_search",
               "--sha256", sha256, "--phash", phash, "--categories", *categories, "--per-cat", str(count)]
    env = os.environ.copy()
    if owner is not None and "instagram" in categories:
        command.extend(["--owner", str(owner)])
        env.update(DATABASE_PATH=str(settings.DATABASE_PATH.resolve()),
                   PRIVATE_EVIDENCE_DIR=str(settings.PRIVATE_EVIDENCE_DIR.resolve()))
    process = subprocess.run(command, cwd=base_dir, env=env, capture_output=True, text=True, encoding="utf-8",
                             check=True, timeout=120)
    return json.loads(process.stdout)
