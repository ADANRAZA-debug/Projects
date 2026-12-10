# CS426 Assignment 3 technical report

## Architecture and execution

```mermaid
flowchart LR
    U[Authenticated dashboard] --> V[Private original and integrity receipt]
    V --> Q[SHA-256 and 64-bit pHash]
    Q --> R[Rank 0 selects authorized source scope]
    R -->|Broadcast and Scatterv| W[MPI workers fingerprint candidate images]
    W -->|Gather| M[Deduplicated qualifying candidates]
    M -->|Verified candidates only| G[CUDA preprocessing and PyTorch inference]
    G --> X[EXIF and evidence review]
    X --> P[Downloadable PDF and recorded consent]
    P --> N[Simulated NCCIA handoff]
    V --> A[SHA-256-linked audit]
    M --> A
    G --> A
    P --> A
```

The application assigns an image UUID and UTC upload time, validates media and size, and encrypts original bytes with AES-256-GCM. A random per-installation key lives with private evidence. The service derives distinct encryption and authentication keys for different purposes. The vault restricts queries to the authenticated owner and deletes associated scans and report documents when an image is deleted. Older originals remain readable through the legacy SHA-256 check. They were not retroactively given receipts.

The project-specific integrity method uses 64 KiB chunks. Each leaf commits to its zero-based index and chunk bytes. A binary SHA-256 Merkle tree commits to leaf order, with different prefixes for leaves and internal nodes. An HMAC-SHA-256 tag binds the canonical receipt to the image ID, owner, timestamp, MIME type, size, required SHA-256 and pHash. The installation key must stay outside the database. Verification detects payload changes, altered receipt fields and edits to bound metadata. AES-GCM detects encrypted-file changes before decryption. The receipt does not make a compromised host trustworthy. The separate hash-linked audit chain detects record edits against the stored links; an externally retained trusted checkpoint would be needed to prove that a privileged operator has not replaced the entire chain.

## Search and matching

General Scan reads all four simulated datasets and includes any owner-authorized Instagram imports. Custom Scan scopes descriptors to selected collections before distribution. Rank 0 partitions the workload, broadcasts the query, scatters variable-size batches using MPI Scatterv and gathers worker reports. Workers independently compute SHA-256 and pHash. Source references, similarity, collection time, rank and candidate digest are retained. A candidate qualifies on exact SHA-256 or at least 60% pHash similarity. Among 64 bits, 25 differing bits pass and 26 fail. Similar patterns can cause false positives and crop, rotation or overlays can cause false negatives. Two unrelated solid-color images scored 100% pHash similarity, while a 180-degree rotation of the probe scored 46.88%. These fixtures show a false positive and a false negative at the assignment threshold. [Matching checks](../benchmarks/matching_correctness.json)

## Measured MPI performance

Three repetitions per rank count used the same 100 candidates with Intel MPI 2021.19 on Windows. All four datasets were scanned for each timed run. Each rank configuration returned the exact surface fixture and the edited social fixture. Separate Custom Scan validation matched zero dark-web candidates.

| Ranks | Trials (ms) | Median (ms) | Speedup | Efficiency | Distribution median (ms) | Gather and merge median (ms) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | 1204.3, 1120.7, 1107.8 | 1120.6949 | 1.0000× | 100.00% | 0.3097 | 0.2587 |
| 2 | 1102.8, 1009.6, 1020.5 | 1020.4539 | 1.0982× | 54.91% | 0.3051 | 0.2762 |
| 4 | 1182.6, 1215.6, 1267.2 | 1215.5966 | 0.9219× | 23.05% | 0.3246 | 0.3963 |

The wall clock uses MPI_Wtime from the first barrier through result collection. The per-rank work distribution is 100, 50/50, or 25 per rank. Communication is small relative to the pipeline's runtime. The first pHash call incurs scientific-library initialization on each rank, and multiple processes compete for host resources. Two ranks modestly reduced runtime, while four ranks increased it on this small workload. Distribution and return timings are measured separately from worker work and do not represent process startup time. Raw measurements and rank time samples are in [the benchmark JSON](../benchmarks/mpi_benchmark_results.json). [Benchmark chart](../benchmarks/mpi_scaling.png)

## CUDA and evaluation

The worker pins the pretrained ViT revision, resizes RGB candidates to 224 × 224 using the model's bilinear setting, then runs a custom CUDA kernel with 14 × 14 blocks of 16 × 16 threads. The kernel normalizes and rearranges pixels to CHW. The device tensor stays on the same CUDA stream for inference. The benchmark separately measures host staging, host-to-device input transfer and allocation, normalization, model inference, small result transfer, and total GPU wall time. Warmups precede three repeated measurements for CPU and GPU on identical bytes. It records likelihood score and applies a configurable cutoff, initially 50%. Unreadable images get an explicit unsupported result. [Model card](https://huggingface.co/dima806/deepfake_vs_real_image_detection)

The notebook ran on a Tesla T4 with CUDA 13.0 and PyTorch 2.14.1+cu130. Both verified candidate images completed. CPU and GPU results agreed to five decimal places in probability percentage points on this batch.

| Candidate | CPU total median | GPU total median | GPU input transfer | CUDA kernel | GPU model | GPU result transfer | Speedup | Likelihood |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Edited JPEG | 385.0623 ms | 23.7915 ms | 0.0765 ms | 0.4255 ms | 23.2540 ms | 0.0332 ms | 16.18× | 6.20% |
| Exact PNG | 393.8471 ms | 24.4115 ms | 0.1167 ms | 0.6187 ms | 23.4306 ms | 0.0427 ms | 16.13× | 7.64% |

These medians measure warmed execution on the Colab runtime. Decode, resize and host pinning were measured separately. Inference accounts for most GPU time, and the measured speedup applies to these candidate images and the allocated CPU/GPU runtime. [Raw measurements](../benchmarks/cuda_benchmark_results.json) · [Benchmark chart](../benchmarks/cuda_comparison.png) · [Colab output screenshot](../artifacts/demo/colab-classifier.jpg)

An optional notebook cell verifies the CUDA output pixel by pixel against NumPy. On the archived grocery photo, the Tesla T4 processed 50,176 positions and 150,528 RGB values, with zero mismatches above an absolute tolerance of 0.000001. The maximum absolute error was about 0.0000000591. This comparison runs outside the benchmark timing. A separate input-gradient heatmap shows how sensitive the fake-class logit is to each input pixel. It is an attribution view, with the model returning a single classification score for the image. [Pixel comparison data](../artifacts/verification/pixel-proof.json) · [Colab heatmap capture](../artifacts/verification/pixel-verification.jpg)

The public correctness check scored an original NASA portrait at 1.49% and a manually edited copy with a mirrored face patch at 1.22%. Both fell below the 50% threshold. The edited case demonstrates a false negative for that kind of manipulation. These two observations do not estimate detector accuracy across deepfake techniques. [Classifier results](../benchmarks/classifier_correctness.json) · [Image provenance](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut)

For the paired face-swap evaluation, we selected eight fixed IDs at 500-image intervals from a pinned dataset of genuine photos and corresponding InsightFace `inswapper_128` swaps. We evaluated all 16 JPEGs on the pinned wallet checkpoint and used the wallet's existing 50% cutoff. The wallet's pHash function separately measured 90.62% to 96.88% similarity for the eight original-to-swap comparisons, so each qualified for analysis under the 60% matching rule. [Dataset](https://huggingface.co/datasets/Sowaiba01/Deepfake) · [Evaluation script](../benchmarks/benchmark_face_swaps.py)

The CPU evaluation detected 3 of 8 face swaps and missed 5. It correctly left 3 of 8 genuine photos unflagged and falsely flagged 5. All three detected swaps were paired with genuine photos that were also flagged. Some errors received scores far from the threshold. The prior GPU evidence applies to the separate Colab fixtures. This paired run tests one generator and is too small to estimate performance across other image sources. [Live-test capture](../benchmarks/face_swap_report.html) · [Raw results](../benchmarks/face_swap_results.json)

## Forensics and handoff

Matched images are digest-checked before parsing EXIF after classifier results are imported. The report carries source IDs, collection timestamps, evidence SHA-256, pHash match and model results, missing or inconsistent metadata flags, GPS presence, image thumbnails and related audit links. Coordinates stay out of the report. The consent action is bound to a reviewed PDF digest and records a simulated handoff. It provides the official complaint-channel link. [NCCIA complaint portal](https://complaint.nccia.gov.pk/)

The isolated demonstration imported the actual Colab result archive, verified both evidence hashes, and produced a three-page PDF. The exact PNG had no EXIF. The edited JPEG reported a synthetic camera, edit software, a modification time and GPS tag presence. After PDF review, the consent gate rejected a request without consent and recorded the simulated handoff with explicit demo consent. [Evidence PDF](../artifacts/demo/evidence-final.pdf) · [Simulation record](../artifacts/demo/simulated-handoff.json)

## Verification

The React production build ran from a clean ZIP extraction, and all 14 automated tests passed. The checks cover valid uploads, account isolation, tampering, scan scope, candidate ZIP contents, result hash validation, mocked result import, inconsistent EXIF timestamps, PDF digest verification and simulated consent. Browser screenshots show the verified original, candidate matches and EXIF. [Vault screenshot](../artifacts/demo/wallet-demo.jpg) · [Evidence screenshot](../artifacts/demo/wallet-evidence.jpg)

### Instagram photo test

The live app accepted the archived grocery JPEG through its authenticated upload endpoint and added it to the owner's Instagram collection with its original post permalink. An independent copy matched by SHA-256 at 100%. The cropped, resized and recompressed query had a different SHA-256 and matched by pHash at 87.5%. The unrelated NASA photo gave zero matches. A second account saw an inaccessible collection and could not view the owner's scan. A four-rank General Scan verified coverage across 101 candidates. [Photo license and provenance](../datasets/photo_demo/README.md) · [HTTP/MPI proof](../artifacts/verification/photo-workflow.json) · [Live dashboard capture](../artifacts/verification/instagram-evidence.jpg)

The archived candidate ran on a Tesla T4 after the notebook verified its SHA-256 against the exported job manifest. Three repeated timed trials gave a median of 425.42 ms on CPU and 23.83 ms on GPU. Colab returned a 22.98% likelihood at the 50% cutoff. The dashboard verified the imported digest, displayed the source permalink, and flagged the missing EXIF. The proof PDF uses sylvar's CC BY 2.0 photograph. [CUDA result](../artifacts/verification/instagram-cuda-result.json) · [Photo evidence PDF](../artifacts/verification/instagram-evidence.pdf)
