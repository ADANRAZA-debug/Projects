"""Package the current assignment source and synthetic artifacts from an explicit allowlist."""
from pathlib import Path
import argparse
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts" / "SecureDigitalWallet_Assignment_3.zip"
PATTERNS = (
    "docs/T4_RESULTS.html", "Demo.ps1", "docs/PAIRED_DEMO.md", "benchmarks/compare_paired.py", "benchmarks/restore_paired.py",
    "benchmarks/remote_zip.py", "artifacts/gpu-automation/kaggle-paired-[0-8].json",
    "artifacts/gpu-automation/kaggle-paired-comparison.json", "artifacts/gpu-automation/kaggle-paired-manifest.json",
    "README.md", ".gitignore", ".gitattributes", "backend/*.py", "backend/requirements.txt",
    "backend/colab-requirements.txt", "scripts/colab_wallet_worker.py", "scripts/verify_colab_live.py",
    "docs/COLAB_AUTOMATION.md", "artifacts/gpu-automation/live-t4.json",
    "artifacts/gpu-automation/notebook-t4-observed.json",
    "artifacts/gpu-automation/fresh-kaggle-audit-t4.json",
    "artifacts/gpu-automation/kaggle-authenticated-fresh-manifest.json",
    "artifacts/gpu-automation/kaggle-authenticated-fresh-results.json",
    "artifacts/gpu-automation/kaggle-authenticated-cutoff-demo.json",
    "artifacts/gpu-automation/kaggle-view-agreement-fresh-manifest.json",
    "artifacts/gpu-automation/kaggle-view-agreement-fresh-results.json",
    "artifacts/gpu-automation/kaggle-view-agreement-replay-results.json",
    "artifacts/gpu-automation/kaggle-view-agreement-comparison.json",
    "scripts/kaggle_wallet_entry.py", "docs/KAGGLE_GPU.md", "benchmarks/kaggle_wallet_holdout.py",
    "artifacts/gpu-automation/kaggle-gpu-holdout.json", "artifacts/gpu-automation/kaggle-t4-holdout-manifest.json",
    "benchmarks/compare_kaggle_corroboration.py", "artifacts/gpu-automation/kaggle-corroboration-comparison.json",
    "artifacts/gpu-automation/kaggle-corroboration-fresh-manifest.json",
    "benchmarks/compare_kaggle_review.py", "artifacts/gpu-automation/kaggle-review-comparison.json",
    "artifacts/gpu-automation/kaggle-review-fresh-manifest.json",
    "artifacts/gpu-automation/kaggle-deepguard-comparison.json",
    "artifacts/gpu-automation/kaggle-deepguard-fresh-manifest.json",
    "artifacts/gpu-automation/kaggle-context-comparison.json", "artifacts/gpu-automation/kaggle-context-fresh-manifest.json",
    "benchmarks/prepare_kaggle_simswap.py", "artifacts/gpu-automation/kaggle-simswap-manifest.json",
    "artifacts/gpu-automation/kaggle-simswap-results.json",
    "artifacts/gpu-automation/verify_loopback.py", "artifacts/gpu-automation/loopback-results.json",
    "frontend/src/*", "frontend/index.html", "frontend/package*.json", "frontend/tsconfig.json",
    "frontend/vite.config.js", "mpi_engine/*.py", "forensic_engine/*.py", "evidence_engine/*.py",
    "tests/test_*.py", "scripts/export_demo_job.py", "scripts/demo_audit_tamper.py",
    "scripts/make_handoff_zip.py", "scripts/verify_photo_workflow.py", "kaggle/phase5_gpu_worker.ipynb",
    "scripts/build_automated_demo_notebook.py", "kaggle/automated_wallet_demo.ipynb",
    "benchmarks/benchmark_gend_holdout.py", "benchmarks/gend_holdout_selection.json", "benchmarks/gend_holdout_cuda.json",
    "benchmarks/gend_holdout_decisions.csv", "benchmarks/gend_holdout_proof.zip",
    "kaggle/gend_holdout_cuda.ipynb", "scripts/build_gend_holdout_notebook.py",
    "benchmarks/benchmark_gend_fusion.py", "benchmarks/gend_fusion_selection.json", "benchmarks/gend_fusion_cuda.json",
    "benchmarks/gend_fusion_decisions.csv", "kaggle/gend_fusion_cuda.ipynb", "scripts/build_gend_fusion_notebook.py",
    "benchmarks/verify_gend_recovery_worker.py", "benchmarks/gend_recovery_results.zip",
    "docs/TECHNICAL_REPORT.md", "docs/SUBMISSION_CHECKLIST.md", "docs/FINAL_SUBMISSION_AUDIT.md",
    "docs/kaggle_gpu_workflow.md", "docs/deepfake_model_provenance.md",
    "datasets/README.md", "benchmarks/benchmark_mpi.py", "benchmarks/mpi_benchmark_results.*",
    "datasets/photo_demo/README.md", "datasets/photo_demo/instagram-archived.jpg",
    "datasets/photo_demo/instagram-recompressed.jpg", "datasets/photo_demo/nasa-original.png",
    "benchmarks/mpi_scaling.png", "benchmarks/matching_correctness.json",
    "benchmarks/cuda_benchmark_results.*", "benchmarks/cuda_comparison.png",
    "benchmarks/classifier_correctness.json", "artifacts/demo/demo-probe.png",
    "benchmarks/benchmark_face_swaps.py", "benchmarks/face_swap_results.json",
    "benchmarks/face_swap_report.html",
    "benchmarks/compare_face_swap_models.py", "benchmarks/openrl_face_swap_selection.json",
    "benchmarks/openrl_face_swap_extended_selection.json",
    "benchmarks/deepguard_comparison_cpu.json", "benchmarks/deepguard_comparison_cuda.json",
    "benchmarks/deepguard_extended_comparison_cpu.json", "benchmarks/recce_comparison_cpu.json",
    "scripts/build_face_swap_notebook.py", "scripts/run_face_swap_gpu_job.py",
    "kaggle/face_swap_comparison.ipynb",
    "benchmarks/benchmark_grace.py", "benchmarks/grace_fresh_selection.json",
    "benchmarks/grace_fresh_comparison_cpu.json", "benchmarks/grace_comparison_cuda.json",
    "kaggle/grace_cuda_comparison.ipynb",
    "benchmarks/benchmark_grace_fusion.py", "benchmarks/grace_video_validation.zip",
    "kaggle/grace_video_wallet.ipynb", "scripts/build_grace_video_notebook.py",
    "benchmarks/still_photo_validation.md", "benchmarks/still_photo_reproduction.zip",
    "kaggle/swappir_still_photo_t4.ipynb",
    "benchmarks/benchmark_reference_swaps.py", "benchmarks/rtfs_reference_holdout.json",
    "benchmarks/reference_face_swap_cpu.json", "benchmarks/reference_face_swap_holdout_cpu.json",
    "benchmarks/grace_rtfs_holdout_cpu.json",
    "benchmarks/reference_unseen_selection.json", "benchmarks/reference_unseen_cpu.json",
    "benchmarks/reference_unseen_cuda.json", "kaggle/reference_face_cuda.ipynb",
    "benchmarks/benchmark_scene_check.py", "benchmarks/scene_check_selection.json", "benchmarks/scene_check_cuda.json",
    "benchmarks/benchmark_standalone_detectors.py", "benchmarks/standalone_improvement_selection.json",
    "benchmarks/standalone_improved_cuda.json", "benchmarks/standalone_improved_decisions.csv",
    "scripts/run_gend_gpu_job.py", "kaggle/standalone_detectors_cuda.ipynb",
    "benchmarks/benchmark_gend_multiview.py", "benchmarks/gend_multiview_selection.json",
    "benchmarks/gend_multiview_cuda.json", "benchmarks/gend_multiview_decisions.csv", "kaggle/gend_multiview_cuda.ipynb",
    "scripts/run_reference_gpu_job.py",
    "artifacts/demo/evidence-final.pdf", "artifacts/demo/simulated-handoff.json",
    "artifacts/demo/gpu_results_*.zip", "artifacts/demo/colab-cuda.jpg",
    "artifacts/demo/wallet-one-click-proof.zip",
    "artifacts/demo/colab-classifier.jpg", "artifacts/demo/wallet-demo.jpg", "artifacts/demo/wallet-evidence.jpg",
    "artifacts/verification/photo-workflow.json", "artifacts/verification/instagram-scan.jpg",
    "artifacts/verification/instagram-evidence.jpg", "artifacts/verification/instagram-evidence.pdf",
    "artifacts/verification/instagram-cuda-result.json", "artifacts/verification/instagram-gpu-result.zip",
    "artifacts/verification/pixel-proof.json", "artifacts/verification/pixel-verification.jpg",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    output = parser.parse_args().output
    output.parent.mkdir(parents=True, exist_ok=True)
    files = sorted({path for pattern in PATTERNS for path in ROOT.glob(pattern) if path.is_file()})
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    with ZipFile(output) as archive:
        assert archive.testzip() is None
        assert not any(name.endswith((".db", ".ogg")) or name.startswith(("private_evidence/", ".wallet-work/"))
                       for name in archive.namelist())
    print(f"{output.name}: {len(files)} files")


if __name__ == "__main__":
    main()
