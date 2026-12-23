![Secure Digital Wallet • CS426 • Parallel computing](docs/images/wallet.png)

<p align="center"><a href="#face-swap-demo-on-a-tesla-t4">T4 demo</a> &nbsp; · &nbsp; <a href="#architecture">Architecture</a> &nbsp; · &nbsp; <a href="#screenshots">Screenshots</a> &nbsp; · &nbsp; <a href="#windows-setup">Windows</a> &nbsp; · &nbsp; <a href="#linux-or-wsl">Linux</a> &nbsp; · &nbsp; <a href="#technical-resources">Benchmarks</a></p>

![Stack](https://img.shields.io/badge/MPI%20%2B%20CUDA-Tesla%20T4-006F68?style=flat-square) &nbsp; **Air University, Islamabad** · Parallel and Distributed Computing

The wallet tracks two separate findings for each image. **File matching** tells you whether a copy appeared in a selected collection. **Face-swap detection** checks the candidate for signs of manipulation, even when you have no genuine portrait for comparison.

| Start here | What you need |
| --- | --- |
| [Inspect a completed GPU scan](#face-swap-demo-on-a-tesla-t4) | A browser. The screenshot and scores are below. |
| [Replay saved predictions](#windows-setup) | Python and the project dependencies. No GPU time. |
| [Run a new scan](#live-kaggle-scan) | A GPU-enabled Kaggle account, available quota and approved samples. |

## Face-swap demo on a Tesla T4

**X06-swap.jpg** · Swappir batch 8 · Paired crops without a reference original

| File match | Manipulation score | Cutoff | Wallet decision |
| :---: | :---: | :---: | :---: |
| **100%** | **97.75%** | **59%** | **Likely manipulated** |

The registered file and the authorized local Instagram import were copies of the same known swap. That explains the exact match. The GPU evaluated the candidate independently. The score describes one image and does not measure the fraction of pixels changed.

<details>
<summary><strong>Open the full wallet screenshot</strong> · GPU, score, model and metadata</summary>

[![Wallet evidence for X06 showing the T4, 59% cutoff and 97.75% score](docs/images/X06-Demo.png)](docs/images/X06-Demo.png)

</details>

### How the detector performed

| Paired review at 59% | Correct | Swaps caught | Genuine cleared | Misses | False alarms |
|---|---:|---:|---:|---:|---:|
| Development images used to refine the rule | 96/96 | 48/48 | 48/48 | 0 | 0 |
| Swappir batch 8, held out for this comparison | 9/12 (75%) | 5/6 | 4/6 | 1 | 2 |

| Batch 8 error | Score | Outcome |
| --- | ---: | --- |
| X03-swap.jpg | 37.15% | Missed swap |
| X02-real.jpg | 67.70% | False alarm |
| X03-real.jpg | 72.95% | False alarm |

> [!NOTE]
> The genuine X06 control scored 49.16%. These 12 images came from one source. The results may change with other cameras, identities or swap methods. Use the batch number to distinguish repeated filenames.

[Replay instructions](docs/PAIRED_DEMO.md) · [Saved results HTML](docs/T4_RESULTS.html) · [Batch manifest](artifacts/gpu-automation/kaggle-paired-manifest.json)

## Architecture

![React browser, FastAPI server and encrypted storage connected to MPI workers, private GPU processing and evidence generation](docs/images/architecture.png)

| Stage | What the wallet does |
|---|---|
| Account and vault | Authenticates users, checks ownership, validates JPEG, PNG and WebP uploads up to 10 MB, encrypts originals with AES-256-GCM and supports deletion and sign-out. |
| Integrity | Records the image ID, time, SHA-256 and 64-bit perceptual hash. Checks the stored file against a sealed receipt and links audit records by hash. |
| Distributed search | Rank 0 shares the query fingerprint, assigns work and gathers results. General Scan covers four simulated categories. Custom Scan restricts the scope. The wallet removes duplicates and distinguishes inaccessible sources from zero matches. |
| Match rule | Exact SHA-256 matches qualify. Otherwise similarity is 100 × (1 − differing pHash bits / 64). A score of at least 60% qualifies for review. A similar image need not show the same person. |
| GPU review | Supports CUDA image preprocessing, GPU inference, comparison with a trusted original and candidate-only detectors. Experimental paired review examines multiple face crops and reflections using GenD, DINOv3, GRACE and conditional DeepGuard review. Unsupported faces can remain unscored. |
| Transfer and validation | With consent, the wallet submits a private Kaggle batch, polls its status and checks the HMAC, job ID, model and file hashes before importing results. Reconnect GPU checks availability. Queue delays and quota limits apply. |
| Forensics and reporting | Shows available EXIF, camera, software, timestamps and GPS tag presence. Flags missing fields, omits coordinates from the PDF and offers a full-image evidence ZIP. Users review the report before consenting to a simulated NCCIA handoff. |

## Screenshots

The synthetic probe below demonstrates file matching. The [X06 screenshot](docs/images/X06-Demo.png) shows the separate face-swap test.

**Vault verification** · The synthetic probe has separate exact and visual fingerprints. The receipt shows the integrity check.

![Vault showing the file hashes and sealed integrity receipt](docs/images/verify.png)

**General Scan** · Two MPI processes each checked 50 files across four simulated collections. One candidate per rank qualified.

![Four categories and a table of per-rank work](docs/images/ranks.png)

**Evidence review** · Download the private report, inspect the files and decide whether to record a simulated handoff. No real complaint is sent.

![Report download, evidence ZIP and consent controls](docs/images/approval.png)

## Windows setup

Install Git, Python 3.12 and Node.js 22.12 or newer. Run the following in PowerShell.

**1. Get the project**

```powershell
git clone https://github.com/ADANRAZA-debug/Projects.git
Set-Location Projects/SecureDigitalWallet
```

**2. Install Python, MPI and frontend dependencies**

```powershell
py -3.12 -m venv .venv-win
$walletPython = ".venv-win/Scripts/python.exe"
& $walletPython -m pip install -r backend/requirements.txt impi-rt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```

**3. Review saved results without GPU time**

```powershell
./Demo.ps1 -Mode Scores
```

Read the last score column for batch 8. This replays recorded predictions locally. It does not launch inference or create a saved case in a new vault.

**4. Start the wallet**

```powershell
./Demo.ps1
```

Press Enter at the Kaggle prompt for local use. Leave PowerShell open. Visit [localhost](http://127.0.0.1:8000/), create a test account and sign in. Stop the server with Ctrl+C.

1. Under **Vault**, register [demo-probe.png](artifacts/demo/demo-probe.png) and choose **Verify integrity**.
2. Open **Distributed scans**, choose two ranks and run **General Scan**. Review the four categories, worker counts and matches.
3. Choose **Custom Scan**, select only the desired sources and run the search again. The probe is a graphic. Use the general ViT classifier for graphics when configured, or use the face sample below for the T4 demo.
4. Open **Audit trail** and select **Verify audit chain**.

## Live Kaggle scan

> [!IMPORTANT]
> Use synthetic or publicly redistributable research images only. Keep private portraits and credentials off remote workers.

Use a GPU-enabled account with available quota. Stop the local server first. Run the following from the project folder. The initial login may open your browser. Keep credentials outside Git.

```powershell
& ./.venv-win/Scripts/python.exe -m pip install kaggle==2.2.5 six==1.17.0
& ./.venv-win/Scripts/kaggle.exe auth login
./Demo.ps1 -Mode Photos
./Demo.ps1
```

Enter your Kaggle username when prompted. If the CLI stops before login, follow [Kaggle setup](docs/KAGGLE_GPU.md). The sample download requires internet and verifies the archived image hashes.

1. Register `.wallet-work/balance/fresh-input/X06-swap.jpg` in **Vault**.
2. In **Distributed scans → Authorized Instagram imports**, add the same file with permission. This demonstrates retrieval from a local dataset without crawling Instagram.
3. Choose **Select only Instagram imports**, two ranks and **Run custom scan**. Open **Review matches**.
4. In **Evidence**, choose **Face-swap review without original (paired crops, experimental)** and keep **59%**. Confirm permission only for synthetic or redistributable research samples. Click **Run GPU Scan** once.
5. Wait for automatic import. Expand the candidate, inspect the score, select **Prepare PDF** and **Download PDF for review**. Repeat with X06-real.jpg for a control.

For the entire 12-image batch, run `./Demo.ps1 -Mode Check` for a local preflight or `./Demo.ps1 -Mode Live` for a new GPU job after consent. Repeating this batch is a replay. Free T4 capacity and identical scores are not guaranteed.

## Linux or WSL

From the cloned SecureDigitalWallet directory, use Python 3.12 and Node.js 22.12+.

```sh
sudo apt install openmpi-bin libopenmpi-dev
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open [the local wallet](http://127.0.0.1:8000/). Use a new test account. Keep the vault database and evidence directory private and back up their installation key together. Keep old submissions and the handoff ZIP separate from the current source.

## Additional workflows

<details>
<summary><strong>Run GPU Scan from the wallet</strong></summary>

With Kaggle, a local NVIDIA CUDA worker or an approved Colab API runtime configured, open **Evidence**, choose the detector, approve processing, and click **Run GPU Scan**. **Classification cutoff (%)** defaults to 59% for the default GenD review and controls the label in that scan and its evidence PDF. Other detectors keep their published defaults. An override changes the label, while the detector's scoring and internal decision rules stay fixed. Use **Reconnect GPU** to check a disconnected runtime. A private Kaggle job returns a result authenticated with a per-job HMAC. Manual ZIP imports remain available for preview. [Kaggle setup](docs/KAGGLE_GPU.md) · [Approved Colab and local setup](docs/COLAB_AUTOMATION.md)

</details>

<details>
<summary><strong>One-click Colab demo</strong></summary>

Open the [automated demo in Colab](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/automated_wallet_demo.ipynb) and choose **Runtime → Run all**. The notebook requests a T4, creates a disposable wallet, runs MPI and CUDA, and checks the PDF preview's SHA-256. The final cell downloads the CUDA result, trial timings, pixel check, sensitivity plot, and PDF. For simulated NCCIA handoff, use an automatic GPU job from the wallet. [Notebook source](kaggle/automated_wallet_demo.ipynb) · [Archived T4 run](artifacts/demo/wallet-one-click-proof.zip)

</details>

<details>
<summary><strong>Local dashboard demo</strong></summary>

1. Run `python -m scripts.export_demo_job` with the MPI environment active. It produces a synthetic probe, a job ZIP and an isolated demo database in `artifacts/demo/`.
2. In the wallet, register and upload `artifacts/demo/demo-probe.png`. Verify its SHA-256, 64-bit pHash, and HMAC-authenticated integrity receipt.
3. Run General Scan with two ranks. The probe has one exact surface fixture and one near social fixture. Run Custom Scan with dark web selected to see the no-match case. Create an empty `datasets/dark_web.disabled` marker for a local unavailable-source demonstration, then remove that marker.
4. In **Evidence**, choose **General image classifier (ViT)** to demonstrate the custom CUDA kernel. Confirm transfer permission and click **Run GPU Scan**. The GPU result records launch dimensions, transfer and inference timings and the model revision. The [manual GPU notebook](kaggle/phase5_gpu_worker.ipynb) is available as a separate way to demonstrate the CUDA kernel and prepare a PDF preview.

5. Inspect candidate scores and EXIF status. Prepare and download a fresh private PDF, review it, then confirm the simulated NCCIA handoff. A scan with matches requires automatic classifier results with at least one scored candidate. SFace-only checks, manual imports and unverified legacy results are eligible for preview. The official portal opens through the displayed link. [NCCIA complaint portal](https://complaint.nccia.gov.pk/)
   Use **Download evidence ZIP with images** to save the PDF, full-resolution matched candidate files, and a SHA-256 manifest together. The local download contains the embedded metadata from the candidate files. It requires the report owner's session.
6. Run `python -m scripts.demo_audit_tamper` to show record-edit detection. Run `python -m pytest -q tests` and `python -m benchmarks.benchmark_mpi` to repeat the integration checks and MPI benchmark.

Save an audit checkpoint with `python -m backend.audit > audit-checkpoint.json`. Keep that file separately from the wallet database. After restarting or restoring the wallet, run `python -m backend.audit --verify audit-checkpoint.json` with the same wallet key and database settings. Verification checks that the current chain still contains the independently retained record count and head hash.

</details>

<details>
<summary><strong>Instagram photo demonstration</strong></summary>

1. Start the running app and execute `python -m scripts.verify_photo_workflow` in another terminal. It uploads two copies of the Instagram-origin archival JPEG, an edited derivative, and an unrelated NASA photograph into disposable demo accounts over the HTTP API. It runs exact, near, unrelated, and empty-source cases, plus a four-rank General Scan. The script outputs a JSON record and a GPU input ZIP under `artifacts/verification/`.
2. To perform the steps manually, upload `datasets/photo_demo/instagram-archived.jpg` and `datasets/photo_demo/instagram-recompressed.jpg` through the Vault. In **Distributed scans**, add the archived file to **Authorized Instagram imports**, enter its recorded permalink, and confirm permission to use the copy. Select the recompressed query image, then choose **Select only Instagram imports** and run a two-rank Custom Scan. The byte hashes differ and the pHash score is 87.5%.
3. For a file you have rights to use, follow the same steps with your exported Instagram copy and its post permalink. The app reads that local collection and records the URL as provenance. General Scan searches all four simulated categories plus any authorized Instagram imports in your wallet.

[Photo fixtures and licenses](datasets/photo_demo/README.md) · [Requirement-by-requirement verification](docs/SUBMISSION_CHECKLIST.md)

After running the GPU worker, run its **Pixel-level verification and model sensitivity** cell to compare every RGB output against the CPU reference and display a pixel-level sensitivity heatmap. [Measured pixel check](artifacts/verification/pixel-proof.json) · [Heatmap](artifacts/verification/pixel-verification.jpg)

</details>

<details>
<summary><strong>Genuine photos and face swaps</strong></summary>

The paired test keeps the wallet's pinned model, bilinear RGB resize and 50% cutoff. It scores eight genuine photos and their eight corresponding InsightFace face swaps. The report identifies the verdict for every image. [Score table](benchmarks/face_swap_report.html) · [Raw scores and SHA-256 digests](benchmarks/face_swap_results.json)

Install the optional inference dependencies, then run the test from the project directory. Open `artifacts/face_swap_live.html` to watch the table refresh as each image is scored. The initial run downloads model weights and the dataset files.

```powershell
python -m pip install torch "transformers<5" numpy pillow
python -m benchmarks.benchmark_face_swaps --html artifacts/face_swap_live.html --output artifacts/face_swap_live.json
```

For a CUDA rerun on an NVIDIA Colab runtime, run the notebook's dependency and CUDA setup cells, upload `benchmarks/benchmark_face_swaps.py` into the notebook working directory, then run **Optional paired face-swap test**. It uses the wallet's CUDA kernel and writes separate GPU results. In the wallet, scores within five percentage points of the selected cutoff carry a manual-review notice in both the dashboard and evidence PDF.

</details>

<details>
<summary><strong>Face swaps without a trusted original</strong></summary>

Choose **Face swaps without original (GenD)** in Evidence and export the job. Open the [GenD CUDA notebook](kaggle/gend_multiview_cuda.ipynb), run the setup and source cells, then use **Optional wallet job** and import the results into the same wallet job. GenD aligns the largest face, scores three crops and their horizontal flips, averages their log-odds, and flags an aggregate score of 59% or higher. [Per-image results](benchmarks/gend_multiview_decisions.csv) · [GPU proof](benchmarks/gend_multiview_cuda.json)

Current exports retry alignment at several image scales when the standard detector finds no supported face. Recovered scores use the same model, six views, and 59% cutoff. The wallet and PDF mark recovered cases for manual review. On the 48-image replay and a separately frozen set of 48 fresh images, the retry correctly scored the one previously unsupported image in each set. Neither cohort had any changes to previously scored decisions. The CLIP + [Perception Encoder](https://huggingface.co/yermandy/GenD_PE_L) comparison is included as a benchmark after it introduced a new missed swap on the replay. [One-click comparison](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/gend_fusion_cuda.ipynb) · [Before and after decisions](benchmarks/gend_fusion_decisions.csv) · [Release worker T4 output](benchmarks/gend_recovery_results.zip)

For a frame from a portrait video, choose **Portrait-video frames without original (GenD + GRACE)** in Evidence. Export the scan's job, open the [video-frame notebook in Colab](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/grace_video_wallet.ipynb), select a T4, and run the notebook. Choose the exported job ZIP when prompted, then import the downloaded result ZIP into the wallet. Both models score each candidate image independently of the original. On 120 fresh RTFS-10K frames, this mode raised accuracy from 80.00% to 82.50%, reduced missed swaps from 20 to 17, and had four false alarms, the same as GenD. The small gain is specific to this sample of two swap tools on one dataset. [T4 logs, manifests, decisions, and reproduction code](benchmarks/grace_video_validation.zip)

For a still image, choose **Still photos without original (GenD + GRACE + DINOv3)** and use the same Colab worker notebook. On 120 new LFW and Swappir still photos on a Tesla T4, this mode scored 110/120 correctly, up from 106/120, with six missed swaps and four false alarms. The existing portrait-video mode remains available because the still-photo mode missed three more swaps on the prior RTFS video cohort. [Before-and-after results and scope](benchmarks/still_photo_validation.md) · [One-click T4 benchmark](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/swappir_still_photo_t4.ipynb)

The [one-click held-out test](https://colab.research.google.com/github/ADANRAZA-debug/Projects/blob/main/SecureDigitalWallet/kaggle/gend_holdout_cuda.ipynb) runs the same reference-free CUDA worker on a frozen set of 24 genuine photos and 24 InsightFace swaps from [OpenRL/DeepFakeFace](https://huggingface.co/datasets/OpenRL/DeepFakeFace). The source IDs were excluded from the project's earlier OpenRL evaluations. Each image is scored independently at the existing 59% cutoff. On the Tesla T4 it got **41 of 48 correct (85.4%)**. It caught 19 swaps, missed four, and abstained on one with no supported face. Two genuine photos were flagged. The result measures this cohort and swap technique. [Every decision](benchmarks/gend_holdout_decisions.csv) · [T4 proof archive](benchmarks/gend_holdout_proof.zip)

</details>

<details>
<summary><strong>DeepGuard face-swap jobs</strong></summary>

Choose **Face swaps (DeepGuard B4)** in the Evidence tab before exporting a GPU job. Open [the face-swap comparison notebook](kaggle/face_swap_comparison.ipynb) with a Colab NVIDIA runtime. Run the setup cells, then either run the public paired comparison or upload the wallet export as `gpu_job.zip` and run the optional wallet export cell. Import the results into the original job ID. The General image classifier setting uses the original ViT notebook.

DeepGuard scores two RGB views of each image, the full image and a crop around its largest detected face. Both views must reach the selected cutoff to flag a face swap. When their decisions differ, review the case manually. The report identifies images where face detection could not produce a crop. [Model checkpoint](https://huggingface.co/Sowaiba01/deepguard-ai/tree/d2527973ab262a4db398c6f1ff86a2a0f9b84747)

</details>

<details>
<summary><strong>GRACE comparison</strong></summary>

The standalone GRACE benchmark scores 48 still photos and 48 still frames from RTFS-10K. Each set has 24 genuine images and 24 face swaps. GRACE improved both recall and false alarms on RTFS compared with the wallet's two tested classifiers. On the still photos it falsely flagged 16 genuine images. This earlier standalone comparison used CPU inference. The wallet's current portrait-video and still-photo modes use GRACE together with GenD on CUDA. [Accuracy, false alarms, and methods](docs/TECHNICAL_REPORT.md#grace-on-fresh-images) · [Per-image CPU results](benchmarks/grace_fresh_comparison_cpu.json) · [Colab CUDA notebook](kaggle/grace_cuda_comparison.ipynb)

</details>

<details>
<summary><strong>Reference comparison with SFace</strong></summary>

The reference comparison checks a candidate face against a known original of the same image. It tests actual swaps and genuine crop-and-compression controls after the wallet's 60% pHash filter. A low face similarity score requests human review. This CPU benchmark is run separately with `python -m benchmarks.benchmark_reference_swaps` after installing OpenCV headless, PyTorch, and timm alongside the backend dependencies. [Reference comparison and limits](docs/TECHNICAL_REPORT.md#comparing-a-candidate-with-a-known-original)

Select **Compare with original (SFace)** in Evidence. Confirm the local export includes the decrypted original and select **Export GPU job**. Use the optional wallet-job cell in the current [reference CUDA notebook](kaggle/reference_face_cuda.ipynb), then import its ZIP against the same job ID. The reference and candidate SHA-256 digests bind each result to its input. The worker verifies the same scene with local image features before comparing faces. A pair with insufficient scene evidence is marked **Same scene unverified**. New jobs use a 0.55 cosine review cutoff.

In a 66-candidate Colab Tesla T4 comparison, the updated policy flagged 22 of 22 actual swaps, up from 21, and cut false alarms from nine to zero. The comparison included the original 18 scenarios, 24 fresh cases that revealed a borderline miss, and 24 held-out cases evaluated after the threshold was fixed. [GPU proof and per-image results](benchmarks/scene_check_cuda.json) · [Methods and limits](docs/TECHNICAL_REPORT.md#same-scene-verification)

The script-generated ZIP is bound to the isolated demo database. To import that exact ZIP's results via the UI, point `DATABASE_PATH` to `artifacts/demo/wallet.db` and `PRIVATE_EVIDENCE_DIR` to `artifacts/demo/private` before starting FastAPI, then use the disposable account stored locally in `artifacts/demo/demo_login.json`. Do not include that file, the demo database, or the private folder in a submission.

</details>

## Technical resources

[Technical report](docs/TECHNICAL_REPORT.md) · [Final audit and instructor demo](docs/FINAL_SUBMISSION_AUDIT.md) · [Dataset](datasets/README.md) · [MPI measurements](benchmarks/mpi_benchmark_results.csv) · [CUDA measurements](benchmarks/cuda_benchmark_results.csv) · [Synthetic evidence PDF](artifacts/demo/evidence-final.pdf)

Run `python -m scripts.make_handoff_zip` to rebuild the source and evidence archive from the current files.
