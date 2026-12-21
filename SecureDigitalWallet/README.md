# SecureDigitalWallet

[Windows demo with exact clicks](docs/PAIRED_DEMO.md) | [Saved results page, open locally](docs/T4_RESULTS.html)

The experimental paired-crop option corrected the original X06 pair and the 12 older missed swaps. It scored 96/96 during development and 9/12 on a new Swappir batch, tying both earlier rules on the fresh images. The default remains DeepGuard + medium crops. The Windows launcher supports offline review with `.\Demo.ps1 -Mode Scores`, the web app with `.\Demo.ps1` and a live research rerun with `.\Demo.ps1 -Mode Live` after setup.

CS426 Assignment 3 · Parallel and Distributed Computing · Air University, Islamabad

A local web application for private image registration, scoped MPI matching, NVIDIA CUDA classifier jobs, and user-reviewed evidence reports.

For automatic candidate-only GPU scoring, configure [Kaggle T4 batch processing](docs/KAGGLE_GPU.md) and use **Evidence → Run GPU Scan**. The wallet submits the batch and imports the verified results. This path is available for approved public research and synthetic inputs.

## Run locally

Use Python 3.12, Node.js 22.12 or newer, and an MPI runtime. On Linux or WSL, install Open MPI with your package manager. On Windows, use a native virtual environment and install Intel MPI via PyPI.

**Linux or WSL**

```sh
sudo apt install openmpi-bin libopenmpi-dev
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv-win
$walletPython = ".venv-win/Scripts/python.exe"
& $walletPython -m pip install -r backend/requirements.txt impi-rt
$mpiBin = (Resolve-Path ".venv-win/Library/bin").Path
$env:Path = "$mpiBin;$env:Path"
$env:I_MPI_FABRICS = "shm"
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
& $walletPython -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open [the local wallet](http://127.0.0.1:8000/). Use a new test account. Keep the vault database and evidence directory private and back up their installation key together. Keep old submissions and the handoff ZIP separate from the current source.

## Demonstration

### Run GPU Scan from the wallet

With Kaggle, a local NVIDIA CUDA worker or an approved Colab API runtime configured, open **Evidence**, choose the detector, approve processing, and click **Run GPU Scan**. **Classification cutoff (%)** defaults to 59% for the default GenD review and controls the label in that scan and its evidence PDF. Other detectors keep their published defaults. An override changes the label, while the detector's scoring and internal decision rules stay fixed. Use **Reconnect GPU** to check a disconnected runtime. A private Kaggle job returns a result authenticated with a per-job HMAC. Manual ZIP imports remain available for preview. [Kaggle setup](docs/KAGGLE_GPU.md) · [Approved Colab and local setup](docs/COLAB_AUTOMATION.md)

### One-click Colab demo

Open the [automated demo in Colab](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/automated_wallet_demo.ipynb) and choose **Runtime → Run all**. The notebook requests a T4, creates a disposable wallet, runs MPI and CUDA, and checks the PDF preview's SHA-256. The final cell downloads the CUDA result, trial timings, pixel check, sensitivity plot, and PDF. For simulated NCCIA handoff, use an automatic GPU job from the wallet. [Notebook source](kaggle/automated_wallet_demo.ipynb) · [Archived T4 run](artifacts/demo/wallet-one-click-proof.zip)

### Local dashboard demo

1. Run `python -m scripts.export_demo_job` with the MPI environment active. It produces a synthetic probe, a job ZIP and an isolated demo database in `artifacts/demo/`.
2. In the wallet, register and upload `artifacts/demo/demo-probe.png`. Verify its SHA-256, 64-bit pHash, and HMAC-authenticated integrity receipt.
3. Run General Scan with two ranks. The probe has one exact surface fixture and one near social fixture. Run Custom Scan with dark web selected to see the no-match case. Create an empty `datasets/dark_web.disabled` marker for a local unavailable-source demonstration, then remove that marker.
4. In **Evidence**, choose **General image classifier (ViT)** to demonstrate the custom CUDA kernel. Confirm transfer permission and click **Run GPU Scan**. The GPU result records launch dimensions, transfer and inference timings and the model revision. The [manual GPU notebook](kaggle/phase5_gpu_worker.ipynb) is available as a separate way to demonstrate the CUDA kernel and prepare a PDF preview.

5. Inspect candidate scores and EXIF status. Prepare and download a fresh private PDF, review it, then confirm the simulated NCCIA handoff. A scan with matches requires automatic classifier results with at least one scored candidate. SFace-only checks, manual imports and unverified legacy results are eligible for preview. The official portal opens through the displayed link. [NCCIA complaint portal](https://complaint.nccia.gov.pk/)
   Use **Download evidence ZIP with images** to save the PDF, full-resolution matched candidate files, and a SHA-256 manifest together. The local download contains the embedded metadata from the candidate files. It requires the report owner's session.
6. Run `python -m scripts.demo_audit_tamper` to show record-edit detection. Run `python -m pytest -q tests` and `python -m benchmarks.benchmark_mpi` to repeat the integration checks and MPI benchmark.

Save an audit checkpoint with `python -m backend.audit > audit-checkpoint.json`. Keep that file separately from the wallet database. After restarting or restoring the wallet, run `python -m backend.audit --verify audit-checkpoint.json` with the same wallet key and database settings. Verification checks that the current chain still contains the independently retained record count and head hash.

### Instagram photo demonstration

1. Start the running app and execute `python -m scripts.verify_photo_workflow` in another terminal. It uploads two copies of the Instagram-origin archival JPEG, an edited derivative, and an unrelated NASA photograph into disposable demo accounts over the HTTP API. It runs exact, near, unrelated, and empty-source cases, plus a four-rank General Scan. The script outputs a JSON record and a GPU input ZIP under `artifacts/verification/`.
2. To perform the steps manually, upload `datasets/photo_demo/instagram-archived.jpg` and `datasets/photo_demo/instagram-recompressed.jpg` through the Vault. In **Distributed scans**, add the archived file to **Authorized Instagram imports**, enter its recorded permalink, and confirm permission to use the copy. Select the recompressed query image, then choose **Select only Instagram imports** and run a two-rank Custom Scan. The byte hashes differ and the pHash score is 87.5%.
3. For a file you have rights to use, follow the same steps with your exported Instagram copy and its post permalink. The app reads that local collection and records the URL as provenance. General Scan searches all four simulated categories plus any authorized Instagram imports in your wallet.

[Photo fixtures and licenses](datasets/photo_demo/README.md) · [Requirement-by-requirement verification](docs/SUBMISSION_CHECKLIST.md)

After running the GPU worker, run its **Pixel-level verification and model sensitivity** cell to compare every RGB output against the CPU reference and display a pixel-level sensitivity heatmap. [Measured pixel check](artifacts/verification/pixel-proof.json) · [Heatmap](artifacts/verification/pixel-verification.jpg)

### Genuine photos and face swaps

The paired test keeps the wallet's pinned model, bilinear RGB resize and 50% cutoff. It scores eight genuine photos and their eight corresponding InsightFace face swaps. The report identifies the verdict for every image. [Score table](benchmarks/face_swap_report.html) · [Raw scores and SHA-256 digests](benchmarks/face_swap_results.json)

Install the optional inference dependencies, then run the test from the project directory. Open `artifacts/face_swap_live.html` to watch the table refresh as each image is scored. The initial run downloads model weights and the dataset files.

```powershell
python -m pip install torch "transformers<5" numpy pillow
python -m benchmarks.benchmark_face_swaps --html artifacts/face_swap_live.html --output artifacts/face_swap_live.json
```

For a CUDA rerun on an NVIDIA Colab runtime, run the notebook's dependency and CUDA setup cells, upload `benchmarks/benchmark_face_swaps.py` into the notebook working directory, then run **Optional paired face-swap test**. It uses the wallet's CUDA kernel and writes separate GPU results. In the wallet, scores within five percentage points of the selected cutoff carry a manual-review notice in both the dashboard and evidence PDF.

### Face swaps without a trusted original

Choose **Face swaps without original (GenD)** in Evidence and export the job. Open the [GenD CUDA notebook](kaggle/gend_multiview_cuda.ipynb), run the setup and source cells, then use **Optional wallet job** and import the results into the same wallet job. GenD aligns the largest face, scores three crops and their horizontal flips, averages their log-odds, and flags an aggregate score of 59% or higher. [Per-image results](benchmarks/gend_multiview_decisions.csv) · [GPU proof](benchmarks/gend_multiview_cuda.json)

Current exports retry alignment at several image scales when the standard detector finds no supported face. Recovered scores use the same model, six views, and 59% cutoff. The wallet and PDF mark recovered cases for manual review. On the 48-image replay and a separately frozen set of 48 fresh images, the retry correctly scored the one previously unsupported image in each set. Neither cohort had any changes to previously scored decisions. The CLIP + [Perception Encoder](https://huggingface.co/yermandy/GenD_PE_L) comparison is included as a benchmark after it introduced a new missed swap on the replay. [One-click comparison](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/gend_fusion_cuda.ipynb) · [Before and after decisions](benchmarks/gend_fusion_decisions.csv) · [Release worker T4 output](benchmarks/gend_recovery_results.zip)

For a frame from a portrait video, choose **Portrait-video frames without original (GenD + GRACE)** in Evidence. Export the scan's job, open the [video-frame notebook in Colab](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/grace_video_wallet.ipynb), select a T4, and run the notebook. Choose the exported job ZIP when prompted, then import the downloaded result ZIP into the wallet. Both models score each candidate image independently of the original. On 120 fresh RTFS-10K frames, this mode raised accuracy from 80.00% to 82.50%, reduced missed swaps from 20 to 17, and had four false alarms, the same as GenD. The small gain is specific to this sample of two swap tools on one dataset. [T4 logs, manifests, decisions, and reproduction code](benchmarks/grace_video_validation.zip)

For a still image, choose **Still photos without original (GenD + GRACE + DINOv3)** and use the same Colab worker notebook. On 120 new LFW and Swappir still photos on a Tesla T4, this mode scored 110/120 correctly, up from 106/120, with six missed swaps and four false alarms. The existing portrait-video mode remains available because the still-photo mode missed three more swaps on the prior RTFS video cohort. [Before-and-after results and scope](benchmarks/still_photo_validation.md) · [One-click T4 benchmark](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/swappir_still_photo_t4.ipynb)

The [one-click held-out test](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/gend_holdout_cuda.ipynb) runs the same reference-free CUDA worker on a frozen set of 24 genuine photos and 24 InsightFace swaps from [OpenRL/DeepFakeFace](https://huggingface.co/datasets/OpenRL/DeepFakeFace). The source IDs were excluded from the project's earlier OpenRL evaluations. Each image is scored independently at the existing 59% cutoff. On the Tesla T4 it got **41 of 48 correct (85.4%)**. It caught 19 swaps, missed four, and abstained on one with no supported face. Two genuine photos were flagged. The result measures this cohort and swap technique. [Every decision](benchmarks/gend_holdout_decisions.csv) · [T4 proof archive](benchmarks/gend_holdout_proof.zip)

### DeepGuard face-swap jobs

Choose **Face swaps (DeepGuard B4)** in the Evidence tab before exporting a GPU job. Open [the face-swap comparison notebook](kaggle/face_swap_comparison.ipynb) with a Colab NVIDIA runtime. Run the setup cells, then either run the public paired comparison or upload the wallet export as `gpu_job.zip` and run the optional wallet export cell. Import the results into the original job ID. The General image classifier setting uses the original ViT notebook.

DeepGuard scores two RGB views of each image, the full image and a crop around its largest detected face. Both views must reach the selected cutoff to flag a face swap. When their decisions differ, review the case manually. The report identifies images where face detection could not produce a crop. [Model checkpoint](https://huggingface.co/Sowaiba01/deepguard-ai/tree/d2527973ab262a4db398c6f1ff86a2a0f9b84747)

### GRACE comparison

The standalone GRACE benchmark scores 48 still photos and 48 still frames from RTFS-10K. Each set has 24 genuine images and 24 face swaps. GRACE improved both recall and false alarms on RTFS compared with the wallet's two tested classifiers. On the still photos it falsely flagged 16 genuine images. This earlier standalone comparison used CPU inference. The wallet's current portrait-video and still-photo modes use GRACE together with GenD on CUDA. [Accuracy, false alarms, and methods](docs/TECHNICAL_REPORT.md#grace-on-fresh-images) · [Per-image CPU results](benchmarks/grace_fresh_comparison_cpu.json) · [Colab CUDA notebook](kaggle/grace_cuda_comparison.ipynb)

The reference comparison checks a candidate face against a known original of the same image. It tests actual swaps and genuine crop-and-compression controls after the wallet's 60% pHash filter. A low face similarity score requests human review. This CPU benchmark is run separately with `python -m benchmarks.benchmark_reference_swaps` after installing OpenCV headless, PyTorch, and timm alongside the backend dependencies. [Reference comparison and limits](docs/TECHNICAL_REPORT.md#comparing-a-candidate-with-a-known-original)

Select **Compare with original (SFace)** in Evidence. Confirm the local export includes the decrypted original and select **Export GPU job**. Use the optional wallet-job cell in the current [reference CUDA notebook](kaggle/reference_face_cuda.ipynb), then import its ZIP against the same job ID. The reference and candidate SHA-256 digests bind each result to its input. The worker verifies the same scene with local image features before comparing faces. A pair with insufficient scene evidence is marked **Same scene unverified**. New jobs use a 0.55 cosine review cutoff.

In a 66-candidate Colab Tesla T4 comparison, the updated policy flagged 22 of 22 actual swaps, up from 21, and cut false alarms from nine to zero. The comparison included the original 18 scenarios, 24 fresh cases that revealed a borderline miss, and 24 held-out cases evaluated after the threshold was fixed. [GPU proof and per-image results](benchmarks/scene_check_cuda.json) · [Methods and limits](docs/TECHNICAL_REPORT.md#same-scene-verification)

The script-generated ZIP is bound to the isolated demo database. To import that exact ZIP's results via the UI, point `DATABASE_PATH` to `artifacts/demo/wallet.db` and `PRIVATE_EVIDENCE_DIR` to `artifacts/demo/private` before starting FastAPI, then use the disposable account stored locally in `artifacts/demo/demo_login.json`. Do not include that file, the demo database, or the private folder in a submission.

[Technical report](docs/TECHNICAL_REPORT.md) · [Final audit and instructor demo](docs/FINAL_SUBMISSION_AUDIT.md) · [Dataset](datasets/README.md) · [MPI measurements](benchmarks/mpi_benchmark_results.csv) · [CUDA measurements](benchmarks/cuda_benchmark_results.csv) · [Synthetic evidence PDF](artifacts/demo/evidence-final.pdf)

Run `python -m scripts.make_handoff_zip` to rebuild the source and evidence archive from the current files.
