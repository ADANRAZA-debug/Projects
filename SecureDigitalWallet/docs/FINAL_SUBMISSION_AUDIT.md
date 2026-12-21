# Final submission audit

## Paired crops on Kaggle T4

Nine completed private batches used candidate-only inference, two MPI ranks per scan, a 59% cutoff and authenticated automatic imports. Each batch recorded a report digest and simulated handoff. The test harness combined exact matches in disposable databases and called the wallet API. It measured classification conditional on a match. It did not measure search recall or browser interactions. Two additional interrupted attempts contributed no scores. One needed separate private batch deletion. The client now retries disconnected status and download requests twice on the same job. It never automatically pushes a second job.

| Set | Rule | Correct | Swaps caught | Misses | False alarms | Unscored |
|---|---|---:|---:|---:|---:|---:|
| development | v4-default | 89/96 | 48 | 0 | 7 | 0 |
| development | v5-agreement | 82/96 | 35 | 13 | 1 | 0 |
| development | v6-paired | 96/96 | 48 | 0 | 0 | 0 |
| holdout | v4-default | 9/12 | 5 | 1 | 2 | 0 |
| holdout | v5-agreement | 9/12 | 5 | 1 | 2 | 0 |
| holdout | v6-paired | 9/12 | 5 | 1 | 2 | 0 |

The previous two rules were recalculated from the same live model components. Only the paired rule was imported in these runs. The new result does not establish a general improvement. Batch 7 X06-real moved from 70.75 to 57.64 and X06-swap from 8.87 to 83.04 versus v5. The old file names repeat in other batches.

The fresh batch had 75% accuracy, 71.4% precision, 83.3% swap recall, 66.7% specificity and 76.9% F1. A Wilson 95% interval for accuracy is approximately 47% to 91% under independent sampling. All three rules falsely flagged X02-real (67.70) and X03-real (72.95), where both GenD and paired DINOv3 views supported the wrong label. X03-swap (37.15) received a weak GenD score and both DeepGuard views were below 1%. All three were scored without landmark recovery. The underlying visual causes are unknown.

[Comparison JSON](../artifacts/gpu-automation/kaggle-paired-comparison.json) | [Holdout job](../artifacts/gpu-automation/kaggle-paired-8.json) | [Windows steps](PAIRED_DEMO.md)

Clean source verification passed 48 tests with one Starlette deprecation warning. Frontend production build and localhost health and asset checks passed. Older audit sections below refer to earlier releases.

## DINOv3 view agreement and full-resolution evidence

Two private Kaggle Tesla T4 jobs ran the candidate-only view-agreement policy at 59%. The wallet confirmed 12 exact MPI inputs per batch, authenticated all 24 predictions, verified both report hashes and completed both simulated handoffs. The candidate files came from public Swappir research archives and the classifier received no reference images. The second cohort was frozen before review of its scores. Source IDs were excluded from both previous Swappir sets. Exact and perceptual duplicate checks covered 84 previous Kaggle images, with a minimum pHash distance of 12.

| Cohort | Default → view agreement accuracy | False alarms | Missed swaps |
|---|---:|---:|---:|
| 12-image development replay | 8/12 → 12/12 | 4 → 0 | 0 → 0 |
| Fresh 12-image holdout | 9/12 → 10/12 | 3 → 1 | 0 → 1 |
| Archived 72-image policy replay | 72/72 → 60/72 | 0 → 0 | 0 → 12 |

Both live cohorts scored every image. The before and after calculations use the same GPU component outputs. Fresh X06-swap changed from 83.04% to 8.87% and X06-real remained a false alarm at 70.75%. The stricter detector is available in Evidence as **DINOv3 view agreement**. The existing **DeepGuard + medium crops** mode remains the default for mixed inputs. [Per-image comparison](../artifacts/gpu-automation/kaggle-view-agreement-comparison.json) · [Replay GPU proof](../artifacts/gpu-automation/kaggle-view-agreement-replay-results.json) · [Fresh GPU proof](../artifacts/gpu-automation/kaggle-view-agreement-fresh-results.json)

The section 7 evidence download now includes full-resolution verified candidate files, the PDF and their SHA-256 manifest. It requires the report owner's session and checks report freshness and candidate integrity. ZIP bytes stay within the local wallet download workflow. The earlier audit's thumbnail-only finding is resolved. The deployment depends on host protection for local keys and SQLite. Searches use the PDF's permitted simulated and authorized local sources. Kaggle verifies batch provenance within the provider trust boundary. The instructor decides cloud approval and the final mark. The clean Windows suite passed 43 tests and the frontend built.

## Configurable cutoff and authenticated Kaggle update

The Evidence screen now exposes a per-job classification cutoff. The default GenD review uses 59%. An override changes the reported classification while keeping the GPU scores, internal corroboration rules and model files unchanged. The wallet retains each job's decisions when a later job uses a different cutoff.

Kaggle results now require a per-job HMAC before the wallet checks job identity, candidate digests, pinned model metadata and CUDA telemetry. Manual results and older imports without recorded provenance can produce an evidence preview. A matched scan requires automatic classifier results with at least one scored candidate before a fresh PDF can be used for simulated handoff. The HMAC authenticates the private batch's result within the Kaggle trust boundary. Independent hardware attestation is unavailable through this integration.

The updated ZIP passed 42 tests from a clean Windows extraction, and the production frontend built. A localhost Chrome test verified the visible 59% default and sent a 72.5% override. The exported manifest retained the 59% worker policy and carried the override separately. A genuine Kaggle T4 ViT job also verified the custom CUDA kernel at a 14×14 grid of 16×16 threads. Two scores, 6.20% and 7.64%, crossed the requested 5% cutoff while the worker's baseline remained 50%. This was a synthetic configuration test. [T4 cutoff proof](../artifacts/gpu-automation/kaggle-authenticated-cutoff-demo.json)

The fresh 12-image SimSwap evaluation used six genuine controls and six swaps, with no original supplied to the classifier. The samples were frozen before the job and screened against 72 prior Kaggle images. The official Kaggle API assigned a Tesla T4 with CUDA 13.0 and PyTorch 2.11.0+cu130. Two Windows MPI ranks confirmed all twelve candidate inputs. The wallet authenticated and imported every score, verified the PDF digest and completed the simulated handoff after consent. The 59% default detected six swaps, missed zero and falsely flagged four genuine photos. **Accuracy was 8/12 (66.7%), precision 60%, recall 100%, specificity 33.3%.** The earlier 12/12 cohort remains a separate measurement. The fresh result shows material variance even within one swap generator. [Frozen manifest](../artifacts/gpu-automation/kaggle-authenticated-fresh-manifest.json) · [Scores and CUDA evidence](../artifacts/gpu-automation/kaggle-authenticated-fresh-results.json)

Both private batches were absent from the Kaggle CLI listing after cleanup. Scheduling still depends on the account's free quota and capacity. The grade below describes the historical audit. The instructor determines the final score.

## Historical audit before this update

**Verdict: READY WITH LIMITATIONS. Estimated 9.2/10.** This is an examiner-style estimate. Confidence is high for the local vault, MPI workflow and packaging, and lower for GPU repeatability on a new machine. The original submission was compared with sections 3–11 of the CS426 Assignment 3 rubric.

| Category | Available | Estimated | Verified evidence and remaining weakness |
| --- | ---: | ---: | --- |
| Secure interface, hashing and integrity | 2 | 1.9 | Registration, bearer login, logout revocation, owner-scoped access, encrypted originals and reports, file validation, deletion, SHA-256, 64-bit pHash, receipt verification and a deliberately edited audit record. SQLite access relies on the host account and directory permissions. The project targets a local workstation. |
| MPI communication and matching | 3 | 3.0 | Real mpi4py with Intel MPI on Windows, rank 0 broadcast, Scatterv, worker hashing, Gather, deduplication, rank workload and scoped selections. All four source categories are simulated. The owner-supplied Instagram collection searches authorized local copies. The PDF permits these approaches. |
| CUDA kernel and inference | 3 | 2.5 | The general ViT notebook contains a custom Numba CUDA normalization kernel, launches a 14×14 grid of 16×16 threads, times synchronized transfers and inference, and has T4 execution records and a pixel comparison. The archived portrait-video path has per-image results, T4 execution logs and an ONNX CUDA profile. Raw still-photo T4 evidence and a T4 rerun of the exact current video executable remain unverified. |
| Performance, forensics, handoff and demonstration | 2 | 1.8 | Three trials at each of 1, 2 and 4 ranks, medians, speedup, efficiency, communication and workloads. CPU/CUDA timings use matched candidate inputs. The encrypted PDF includes verified candidate thumbnails and hashes, EXIF flags, links and audit records. It does not attach the full-resolution evidence files. The handoff is user-reviewed and simulated. |
| **Total** | **10** | **9.2** | The instructor makes the final mark. |

## Issues affecting the demonstration

1. **Fixed.** A reference-only SFace result previously allowed a PDF to become eligible for simulated handoff. SFace compares identity similarity. A report with qualifying candidates now requires a completed deepfake classifier before consent, while the reference-only PDF remains available as a preview. The API also checks previously prepared reports.
2. **UNVERIFIED.** The raw still-photo T4 archives are absent from the original release, so the audit cannot confirm their per-image scores, hardware or reported wallet replay independently. The package includes source, separate manifests, reported archive hashes and a one-click reproduction notebook. The audit verified that the release worker source matches the packaged replay runner's source.
3. **UNVERIFIED.** Two shared source files in the current video worker postdate the archived video T4 replay. The current score function agreed with all 120 archived decisions, with a maximum numerical difference under 0.000000000001 percentage points. This is a check of the recorded component scores. A current T4 rerun is still required to attest the full executable.
4. **Limits.** GPU result files bind rows to input digests, revisions and policy, but the hardware label itself is worker-reported. The general ViT kernel provides the assignment's custom CUDA demonstration. The specialist modes use CPU decode and alignment, followed by GPU inference. The ZIP's measurements cannot establish untested model-training overlap, generators or real-world accuracy.

See the [technical report](TECHNICAL_REPORT.md#portrait-video-validation) for separate confusion matrices. The video result is independently supported at 80.00% → 82.50%, 20 → 17 missed swaps, and four false alarms in both settings. The fresh-still report gives 88.33% → 91.67%, seven → six misses and seven → four false alarms, using **GenD + GRACE** as baseline. The still-photo rule reportedly increases RTFS misses from 17 to 20. These cohorts serve different purposes and have separate results.

## Instructor demonstration

1. Extract a clean copy and follow the Windows or Linux instructions in the [README](../README.md). Launch FastAPI at `127.0.0.1:8000`. Open the dashboard and register a disposable demonstration account.
2. Upload `artifacts/demo/demo-probe.png` in **Private vault**, select it and click **Verify integrity**. Show the stored and recomputed SHA-256, the 64-bit pHash and the sealed integrity receipt. Explain that XOR and a count of differing pHash bits feed the 60% rule.
3. In **Distributed scans**, select **2 ranks**, then **General Scan**. Show all four labeled simulated categories, the rank counts and the exact and near results. Open a match to show its dataset ID, rank, recorded time and candidate digest. Explain rank 0 broadcast and Scatterv, worker fingerprinting, then Gather and deduplication.
4. Select only **Dark web** and run **Custom Scan** on the same probe. Show the available source and no qualifying match. To demonstrate inaccessible coverage, create an empty local `datasets/dark_web.disabled` marker, repeat the same scan, and remove the marker after the demonstration. Return to the General Scan with matches for the GPU step.
5. Choose **General image classifier (ViT)** in Evidence and, under **Manual GPU job**, click **Export GPU job**. Open `kaggle/phase5_gpu_worker.ipynb` in Colab, select a T4 and upload the synthetic job ZIP as `/content/gpu_job.zip`. Run its setup and wallet-job cells, then the pixel verification cell. Show the NVIDIA device, grid, block, H2D and D2H timings, CUDA synchronization and CPU comparison. The job threshold is configurable in the general notebook. Keep the graded demo at the documented cutoff. The [automatic Colab path](COLAB_AUTOMATION.md) provides a separate one-click workflow when an API runtime is configured.
6. Import the result ZIP into the same scan using its original GPU job ID. Show the classifier name, score and threshold, and distinguish the likelihood from a percentage of altered pixels. Open the candidate's EXIF status and discuss missing metadata and GPS presence. Use the specialist reports to show remaining missed swaps and false alarms. SFace is an optional reference comparison.
7. In **NCCIA evidence package**, prepare and download the private PDF. Open it and show the candidate images, dates, source references, SHA-256 and audit chain. Confirm review and consent, click **Report to NCCIA**, and stop at the simulated confirmation.
8. Run `python -m scripts.demo_audit_tamper` in a second terminal. Show the disposable audit chain passing before the deliberate edit and failing afterward. Sign out and show that the old session no longer accesses the vault.
9. Open the original MPI and CUDA timing tables and plots. Explain why four ranks increased runtime on the archived 100-image workload. For a self-contained second demonstration, run `kaggle/automated_wallet_demo.ipynb` on a T4 and inspect the generated proof ZIP.

## Submission contents

Include the curated ZIP from the allowlist in [make_handoff_zip.py](../scripts/make_handoff_zip.py). It contains the README, technical report and checklist, architecture flowchart, backend, React source and lockfile, MPI and forensic modules, notebooks, packaging and demo scripts, tests, authorized sample files and dataset documentation, benchmark tables and plots, screenshots, and synthetic evidence and proof outputs. Keep the previous ZIP backup and this audit's disposable runtime files outside the submission. Exclude local databases, key material, credentials, virtual environments, dependency caches, unencrypted private evidence, external research face images and model weights.

## Changelog

- Tested the unchanged 59% face-swap detector on twelve new Swappir CelebA-HQ candidates in one Kaggle Tesla T4 batch. The wallet imported all twelve scores. Six genuine controls and six SimSwap images were correctly classified, with zero misses and zero false alarms. The cohort used a different dataset and generator from the earlier Kaggle batches. [External holdout](../artifacts/gpu-automation/kaggle-simswap-results.json)

- Verified the medium-crop DeepGuard review on five Kaggle T4 batches without reference originals. On the 48 replay images, it recovered H01 and improved from 47/48 to 48/48. The fresh twelve stayed at 12/12. All 60 candidates scored with zero false alarms under either policy. [Before-and-after evidence](../artifacts/gpu-automation/kaggle-context-comparison.json)

- Verified the DeepGuard-assisted face-swap review on four Kaggle T4 batches without reference originals. It recovered G03 and G04 on the previous 36 images, increasing accuracy from 34/36 to 36/36. The fresh twelve stayed at 11/12 with one missed swap. All 48 candidates scored, and neither set gained a false alarm. [Before-and-after evidence](../artifacts/gpu-automation/kaggle-deepguard-comparison.json)

- Verified the candidate-only GenD review option on three Kaggle T4 batches. It corrected one missed swap and one false alarm on the previous 24 images, improving accuracy from 22/24 to 24/24. The separate fresh set stayed at 10/12, with two misses and zero false alarms. All 36 images scored, and no classifications regressed in either cohort. [Before-and-after evidence](../artifacts/gpu-automation/kaggle-review-comparison.json)

- Added a candidate-only GenD + DINOv3 mode using corroboration across face crops. Two live Kaggle T4 batches imported all 24 scores. The original set improved from 11/12 to 12/12 by recovering K02. The fresh set stayed at 10/12 with one existing missed swap and one existing false alarm. The change introduced zero false alarms across these sets. These datasets share an image source and swap generator. [Kaggle holdout and comparison](KAGGLE_GPU.md#gend-with-dinov3-corroboration)

- Verified quota-based Kaggle T4 batch processing through the wallet for public research candidates. The wallet imported the scores for six genuine photos and six InsightFace swaps without providing reference originals. GenD scored 11 of 12 correctly at its 59% threshold, with one missed swap, zero false alarms and zero unscored images. The test verifies this GPU workflow and this small held-out sample. [Kaggle setup and holdout](KAGGLE_GPU.md)

- Added a localhost Google sign-in step to **Run GPU Scan** for eligible Colab API allocations. The wallet opens Chrome through the Google Cloud CLI and checks CUDA before resuming the scan. Local tests cover launch and policy checks. The free managed T4 rules still require using the notebook interface, so the wallet-initiated T4 run and fresh holdout remain unverified. [GPU setup and verification](COLAB_AUTOMATION.md)

- Reran the one-click synthetic notebook on a free Tesla T4. Two MPI ranks scanned 100 candidates and found two matches. The 14×14 CUDA grid ran at 16×16 threads per block and GPU inference scored both candidates. The pixel check compared 150,528 RGB values with zero mismatches at the stated tolerance. The notebook imported both results, generated the evidence PDF and confirmed the simulated NCCIA handoff. [Observed T4 evidence](../artifacts/gpu-automation/notebook-t4-observed.json)

- Added connection state, a CUDA reconnect check, encrypted job staging, idempotent import, and bounded recovery of a job whose kernel WebSocket disconnects. The automatic workflow was exercised through a local HTTP and WebSocket test provider. The optional local CUDA worker supports a controlled NVIDIA machine. Free Colab notebook execution has separate evidence from the wallet-to-Colab API path, which requires an allocation approved for external automation. [GPU setup and verification](COLAB_AUTOMATION.md)

- Require deepfake classification before a matched case is eligible for simulated handoff. Keep reference-only previews and preserve the existing classifier output and policies.
- Refresh the automated notebook's embedded backend. Correct the still-photo baseline, distinguish archived evidence from the current executable, and document both cohorts and the grading demo.
