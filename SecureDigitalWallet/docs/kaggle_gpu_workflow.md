# Kaggle GPU Worker Workflow

1. **Export GPU Job Locally:**
   Call `POST /api/gpu-jobs/export` with a `scan_id` that has qualifying candidates. Download the generated `gpu_job_<job_id>.zip`.
2. **Open Kaggle Notebook:**
   Upload `kaggle/phase5_gpu_worker.ipynb` to Kaggle Notebooks.
   Enable **Settings -> Accelerator -> GPU (T4 / P100)** and **Internet: On** (to download the Hugging Face model).
3. **Upload & Run:**
   Upload `gpu_job_<job_id>.zip` as a Kaggle dataset or session input, set `JOB_ZIP_PATH`, and run all cells.
   The notebook verifies `torch.cuda.is_available() == True`, runs the Numba CUDA preprocessing kernel, runs PyTorch CUDA inference, benchmarks CPU vs GPU, and writes `gpu_results_<job_id>.zip`.
4. **Import Results Locally:**
   Download `gpu_results_<job_id>.zip` from Kaggle and upload it to `POST /api/gpu-jobs/import`.
