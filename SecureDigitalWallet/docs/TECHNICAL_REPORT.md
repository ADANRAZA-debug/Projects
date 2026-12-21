# CS426 Assignment 3 technical report

## Experimental paired review

The v6 gate applies to direct GenD alerts that survive the existing review. It accepts a tight DINOv3 crop and its reflection both at least 85, or any pair both at least 90. Alternatively a nonnegative GRACE logit and a tight GenD peak of 88 suffice, or GRACE at least 85 percent and a wider GenD peak of 90. Otherwise it limits the score to 59 times the largest eligible support ratio. Existing rescue paths remain available. These internal gates were fitted using all 96 historical labels. No filename, source identity, reference image or ground truth enters the scoring function. The UI label cutoff remains configurable.

The new holdout used the pinned Swappir archives with six GPEN-restored controls and six GPEN-restored SimSwap images. The sampler excluded the three earlier Swappir cohorts' source IDs. All 108 candidate SHA-256 values were unique and the minimum pHash distance involving a new image was 12 bits. This does not establish independence from training identities. The frozen Windows manifest SHA-256 is 50fc47d4e549e3365dda3e85f8ed56e9c3466228dfa4e57af2bfe95f53e51aba. The shared scoring source SHA-256 at execution was ecfd4c39f2c2ab97ad945c9ac3d07a2fcc8e9c31482d3ea5d7b52fa6569fff13 (LF). See the [audit](FINAL_SUBMISSION_AUDIT.md) for interpretation.

| Set | Rule | Correct | Swaps caught | Misses | False alarms | Unscored |
|---|---|---:|---:|---:|---:|---:|
| development | v4-default | 89/96 | 48 | 0 | 7 | 0 |
| development | v5-agreement | 82/96 | 35 | 13 | 1 | 0 |
| development | v6-paired | 96/96 | 48 | 0 | 0 | 0 |
| holdout | v4-default | 9/12 | 5 | 1 | 2 | 0 |
| holdout | v5-agreement | 9/12 | 5 | 1 | 2 | 0 |
| holdout | v6-paired | 9/12 | 5 | 1 | 2 | 0 |

## Problem and objectives

An image owner needs to find exact copies and visually similar versions of a private image in authorized collections, decide which results merit forensic review, and retain an evidence record. The system separates private registration and integrity, MPI source matching, CUDA classification, and user-controlled reporting. The goal is to demonstrate distributed search, CPU–GPU coordination and measured performance over a reproducible, limited corpus.

## Architecture and execution

```mermaid
flowchart LR
    U[Authenticated dashboard] --> V[Private original and integrity receipt]
    V --> Q[SHA-256 and 64-bit pHash]
    Q --> R[Rank 0 selects authorized source scope]
    R -->|Broadcast and Scatterv| W[MPI workers fingerprint candidate images]
    W -->|Gather| M[Deduplicated qualifying candidates]
    M -->|Verified candidates only| G[CUDA classifier with mode-specific preprocessing]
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

The automatic wallet path can use a locally controlled NVIDIA host. An approved Colab runtime uses the documented API and authenticated Jupyter transport. The remote path checks PyTorch CUDA before upload and stages image bytes under a one-job AES-GCM key. The same job identity and candidate digests bind either provider's results to the original scan. The wallet displays its connection state and processing stage, and can recover a completed job after losing the kernel socket. Uncertain executions need a fresh confirmation before another job. Automatic general-classifier results require consistent NVIDIA runtime data and measured custom-kernel and inference timings. [Transport, recovery and verification](COLAB_AUTOMATION.md)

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

### DeepGuard B4 face-swap comparison

DeepGuard v2 receives two 224 × 224 RGB views, the full photo and a crop with a 25% margin around the largest YuNet face detection. Both views use bilinear resize and ImageNet channel normalization. The model produces one sigmoid score per view. The wallet reports their minimum and calls for manual review whenever their scores fall on opposite sides of the cutoff. The CUDA worker assigns one thread to one pixel per view with a 14 × 14 × 2 grid of 16 × 16 × 1 blocks. Its pixel check covers 100,352 positions and 301,056 RGB values. [Checkpoint](https://huggingface.co/Sowaiba01/deepguard-ai/tree/d2527973ab262a4db398c6f1ff86a2a0f9b84747) · [Upstream architecture](https://github.com/Sowaiba-01/DeepGuard/blob/main/backend/models/detector.py)

| CPU evaluation at 50% | ViT swaps flagged | DeepGuard swaps flagged | ViT false alarms | DeepGuard false alarms |
|---|---:|---:|---:|---:|
| Original DeepGuard dataset sample | 3/8 | 8/8 | 5/8 | 0/8 |
| Separate DeepFakeFace dataset | 0/8 | 3/8 | 0/8 | 2/8 |

The fraction of swaps flagged is recall. Overall binary alert accuracy counts both correctly flagged swaps and genuine photos left unflagged. It changed from 6/16 to 16/16 on the original sample and from 8/16 to 9/16 (56.25%) on the separate sample. In the wallet's review workflow the separate sample produced six decisive results, four correct and two false alarms. Ten images went to review because the two views disagreed.

Overlap between DeepGuard training data and the first sample is possible. On the separate sample the two views disagreed on five genuine photos and five swaps. The table counts alerts requiring agreement. The five missed swaps still carry the disagreement label. DeepFakeFace image pairs all fell below the wallet's 60% pHash search cutoff in this sample. The test feeds them directly to the classifier to measure classifier behavior independently of search. The measured comparison ran on CPU. The Colab notebook can repeat it on an NVIDIA GPU and save device, timing, and pixel evidence after execution. [CPU results](../benchmarks/deepguard_comparison_cpu.json) · [Separate dataset](https://huggingface.co/datasets/OpenRL/DeepFakeFace) · [Colab notebook](../kaggle/face_swap_comparison.ipynb)

### Expanded independent test

We extended the fixed selection to 24 genuine and 24 InsightFace images from DeepFakeFace and evaluated all three classifiers at a 50% threshold. Accuracy uses every image as the denominator, including unsupported images. A swap counts as detected only if it triggers an alert. DeepGuard sent 26 images to review because its two views disagreed and could not score one other swap. Review cases are counted as unflagged for the binary alert metric.

| CPU model | Correct alerts and genuine passes | Swap alerts | Genuine false alarms |
|---|---:|---:|---:|
| Original ViT | 22/48 (45.83%) | 0/24 | 2/24 |
| DeepGuard B4 | 24/48 (50.00%) | 8/24 | 8/24 |
| RECCE | 26/48 (54.17%) | 6/24 | 4/24 |

The RECCE trial used the DeepfakeBench c23 checkpoint, a YuNet face crop with a 25% margin, 256 × 256 bicubic resize, and channel normalization with mean and standard deviation 0.5. Its checkpoint is a separately released implementation of the same model family used in the DeepFakeFace paper. The paper reports 58.99% accuracy for RECCE on its InsightFace experiment. The published evaluation and this 48-image test use different experimental setups. [RECCE trial](../benchmarks/recce_comparison_cpu.json) · [DeepfakeBench checkpoint](https://huggingface.co/ADPer/verity-weights/blob/58439b8005cf25454841f5033e15a16b7e385ec8/deepfakebench/recce_best.pth) · [DeepFakeFace paper](https://arxiv.org/html/2309.02218)

Each of the 24 DeepFakeFace pairs fell below the assignment's 60% pHash cutoff, with similarity ranging from 37.50% to 59.38%. The classifier experiment scores their images directly. An exploratory threshold calibration on the first eight independent pairs raised RECCE recall on the 16 newly sampled swaps from 4 to 10 and increased false alarms from four to seven. Accuracy on those 32 images rose from 16 to 19 correct, with one unsupported swap at both cutoffs. The wallet keeps the existing threshold. [Extended per-image results](../benchmarks/deepguard_extended_comparison_cpu.json) · [Fixed sample manifest](../benchmarks/openrl_face_swap_extended_selection.json)

### GRACE on fresh images

We tested the GRACE v2 EfficientNet-B0 student against the original ViT and DeepGuard on the same 96 inputs. The still-photo sample uses 24 new pair IDs from Sowaiba01/Deepfake, with possible DeepGuard training overlap. The RTFS-10K sample uses one frame at one second from each of 24 different matched clips, 12 InsightFace swaps and 12 UniFace swaps. We fixed both samples before scoring, verified identical image hashes across models, and evaluated each detector directly. GRACE uses the publisher's 68.836% cutoff and temperature of 1.3914. ViT and DeepGuard use their wallet cutoff of 50%. GRACE uses YuNet eye landmarks to align a 224 × 224 face crop. This is a different face crop implementation from the publisher's SFD pipeline. [GRACE model](https://huggingface.co/grace-cap/grace-deepfake-models/tree/54d2f8c149915e9da6d800adb6ec961e290254f0) · [RTFS-10K](https://huggingface.co/datasets/kontur-ai/rtfs-10k)

| CPU test set | Model | Overall accuracy | Swaps caught | Genuine false alarms |
|---|---|---:|---:|---:|
| Still photos | Original ViT | 20/48 (41.67%) | 5/24 | 9/24 |
| Still photos | DeepGuard B4 | 48/48 (100.00%) | 24/24 | 0/24 |
| Still photos | GRACE student | 32/48 (66.67%) | 24/24 | 16/24 |
| RTFS frames | Original ViT | 24/48 (50.00%) | 0/24 | 0/24 |
| RTFS frames | DeepGuard B4 | 28/48 (58.33%) | 10/24 | 6/24 |
| RTFS frames | GRACE student | 41/48 (85.42%) | 21/24 | 4/24 |

GRACE flagged 45 of 48 swaps overall while falsely flagging 20 of 48 genuine images. DeepGuard flagged 34 of 48 swaps and falsely flagged 6 genuine images. GRACE remains an experimental benchmark due to the still-photo false alarms. The verified Colab evidence in this report is for the existing ViT path. The GRACE notebook is prepared for a separate CUDA run with ONNX Runtime's CUDA provider, a custom pixel normalization kernel, and CPU–GPU pixel and model score comparisons. [Per-image comparison](../benchmarks/grace_fresh_comparison_cpu.json) · [CUDA notebook](../kaggle/grace_cuda_comparison.ipynb)

### Comparing a candidate with a known original

This CPU experiment checks whether a qualifying candidate keeps the face in a trusted source photo. The existing 60% pHash filter runs first. YuNet locates and aligns the largest face in each image and SFace measures cosine similarity between the two face representations in memory. Low similarity sends the pair to manual review. The report saves scores, digests and decisions. Its use requires a trusted original of the same image, since an unrelated genuine photo of someone else can also produce low face similarity. [OpenCV models and published threshold](https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html)

On the first 48 known-original pairs, the published 0.363 cosine threshold flagged 41 swaps. We tested an exploratory 0.50 threshold from a 0.05-spaced grid, favoring higher recall with zero false alarms among qualifying genuine edits on these development pairs. At 0.50, it flagged 46 of 48 swaps and none of the 48 ordinary edits. It flagged none of the 47 heavier edits that reached the face check. One heavier edit fell below the pHash cutoff. The 0.50 threshold was fixed before scoring the second RTFS sample. [Development results](../benchmarks/reference_face_swap_cpu.json)

The second RTFS sample uses 16 new original clips, with eight InsightFace and eight UniFace swaps. No original video IDs or image digests overlap with the first sample. The side-by-side test uses the same 16 swaps and 32 genuine edits, with one ordinary and one heavy edit per original. All 48 candidates qualified under the wallet's pHash rule.

| CPU test on the 48 holdout candidates | Correct | Swaps sent to review | Genuine edits sent to review |
|---|---:|---:|---:|
| GRACE, 68.836% cutoff | 30/48 (62.50%) | 13/16 | 15/32 |
| SFace with original, published 0.363 cutoff | 42/48 (87.50%) | 10/16 | 0/32 |
| SFace with original, calibrated 0.50 cutoff | 48/48 (100.00%) | 16/16 | 0/32 |

The reference test scored two edited versions of each of 16 originals, so the 48 outcomes share 16 source clips. The result applies to this known-original workflow and small holdout. The experiment used CPU and runs outside the deployed wallet. [Holdout selection](../benchmarks/rtfs_reference_holdout.json) · [Per-image comparison](../benchmarks/grace_rtfs_holdout_cpu.json)

### Wallet reference workflow and new test data

The wallet exports an opted-in, integrity-verified original with a SHA-256 digest and reuses the existing MPI candidate manifest. The worker aligns the faces with YuNet and runs SFace. A custom CUDA kernel changes the aligned 112 × 112 pixels from interleaved BGR bytes to planar RGB floats. The wallet imports cosine scores separately from deepfake likelihood, checks both image digests, and includes the reference decision in its PDF. Face vectors stay in process memory.

The earlier Colab run used a Tesla T4. `nvidia-smi` recorded driver 580.82.07 and CUDA 13.0. The ONNX Runtime profile recorded `Conv`, `Gemm`, and five other operation types on `CUDAExecutionProvider`. In the pixel check, all 37,632 channel values across one 112 × 112 face crop matched OpenCV's CPU tensor exactly. The largest cosine difference between CPU and CUDA in the same Colab run was 0.000000452. The separate Windows CPU run differed by up to 0.002658 and agreed on all 72 decisions at the then-current 0.50 cutoff. [Earlier Tesla T4 evidence](../benchmarks/reference_unseen_cuda.json)

| Tesla T4 test at the 0.50 cutoff | Correct | Actual swaps sent to review | Genuine edits falsely sent to review |
|---|---:|---:|---:|
| Held-out still photos | 36/36 | 12/12 | 0/24 |
| Held-out RTFS frames | 36/36 | 12/12 | 0/24 |
| Combined | 72/72 | 24/24 | 0/48 |

All candidates cleared the 60% pHash gate. The 72 outcomes use 24 trusted originals with one swap and two ordinary-to-heavy crop and compression variants each. These inputs are disjoint from the earlier selection and use the same datasets and swap families. The measured accuracy applies to this held-out, known-original benchmark. [Input manifest](../benchmarks/reference_unseen_selection.json) · [Windows CPU scores](../benchmarks/reference_unseen_cpu.json)

### Same-scene verification

An unrelated portrait can pass the 60% pHash filter and score low on face similarity. The worker now matches SIFT features in both directions and uses RANSAC to check that the matches agree on a single scale, rotation, and translation. It requires at least eight geometric inliers, at least half of tentative matches, and coverage over at least 2% of each resized image. Verified byte-identical images already establish the same scene through SHA-256. When scene evidence is insufficient, Evidence shows **Same scene unverified** and the worker skips the face comparison. Closely cropped or low-detail images can also receive this result.

The first fresh set revealed a swap with cosine similarity near 0.506. The face-review cutoff was raised from 0.50 to 0.55, then eight more pairs were evaluated as a held-out check. Each source contributes an InsightFace swap, a genuine crop and recompression, and an unrelated genuine control. For the two new groups, unrelated controls are the closest pHash matches among the other originals in the same group. Colab verified source SHA-256 and replayed both decision policies on the same candidates and GPU cosine scores. The SIFT scene check ran on CPU and ONNX Runtime profiled SFace convolutions on the Tesla T4 using CUDA 13.0. One crop matched the CPU pixel layout on all 37,632 RGB values. [Input selection](../benchmarks/scene_check_selection.json) · [Per-image results and GPU evidence](../benchmarks/scene_check_cuda.json) · [Colab notebook](../kaggle/reference_face_cuda.ipynb)

| Photo scenarios | Swaps flagged before → after | Genuine edits consistent before → after | Unrelated false alarms before → after |
|---|---:|---:|---:|
| Original 18 | 6/6 → 6/6 | 6/6 → 6/6 | 2/6 → 0/6 |
| First fresh 24 | 7/8 → 8/8 | 8/8 → 8/8 | 7/8 → 0/8 |
| Held-out 24 | 8/8 → 8/8 | 8/8 → 8/8 | 0/8 → 0/8 |
| Combined 66 | 21/22 → 22/22 | 22/22 → 22/22 | 9/22 → 0/22 |

The previously flagged unrelated candidates for originals 02840 and 03550 scored 78.12% and 65.62% on pHash and failed scene verification. All unrelated controls in the final held-out group were already below the pHash gate. The results measure this known-original workflow on one still-image dataset and swap generator.

### Standalone detection without a trusted original

The comparison replayed the exact 24 earlier OpenRL DeepFakeFace files and a fresh 24-file set with disjoint source IDs. Each set includes 12 real photos and 12 actual InsightFace swaps. All three detectors received one image at a time, without a paired original. Input membership and detector cutoffs were locked before GPU inference. DeepGuard uses its wallet rule requiring agreement between the whole photo and face crop at 50%. GRACE uses its previously fixed 68.836% cutoff. GenD uses a 50% cutoff on an aligned face crop. [Public dataset](https://huggingface.co/datasets/OpenRL/DeepFakeFace) · [Input selection](../benchmarks/standalone_improvement_selection.json)

| Set | Detector | Swaps flagged | Swaps missed | Real photos falsely flagged | Uncertain swaps / real photos |
|---|---|---:|---:|---:|---:|
| Same 24 | DeepGuard | 4/12 | 0/12 | 1/12 | 8 / 9 |
| Same 24 | GRACE | 6/12 | 6/12 | 2/12 | 0 / 0 |
| Same 24 | GenD | 11/12 | 1/12 | 4/12 | 0 / 0 |
| Fresh 24 | DeepGuard | 8/12 | 0/12 | 0/12 | 4 / 9 |
| Fresh 24 | GRACE | 8/12 | 4/12 | 3/12 | 0 / 0 |
| Fresh 24 | GenD | 11/12 | 1/12 | 2/12 | 0 / 0 |

GenD missed swaps P10 and F07. It falsely flagged the genuine P03, P07, P09, P10, F02, and F06 photos. DeepGuard sent all 12 swaps it did not automatically flag to manual review. Counting a clear correct decision for a correctly flagged swap or a correctly unflagged real photo gives GenD 40/48, GRACE 33/48, and DeepGuard 17/48. The results cover one public dataset and swap family. [All 48 decisions and scores](../benchmarks/standalone_improved_decisions.csv)

The wallet pins the GenD CLIP ViT-L/14 checkpoint by revision and SHA-256. YuNet finds the largest face, OpenCV aligns its five landmarks, and the CLIP image processor prepares the crop. The encoder and classification head run in PyTorch on CUDA. The Tesla T4 report records `cuda:0`, per-image CUDA event timings, and the CUDA 13.0 runtime. No trusted-original bytes are included in GenD jobs. A photo with no supported crop receives an uncertain result. [Model checkpoint and method](https://huggingface.co/yermandy/GenD_CLIP_L_14) · [GPU report](../benchmarks/standalone_improved_cuda.json) · [Reproduction notebook](../kaggle/standalone_detectors_cuda.ipynb)

### GenD with multiple face crops

The updated worker scores three aligned crops of the same candidate and their horizontal flips. It averages the six scores in log-odds space and applies a 59% cutoff. The 48 replay images were used to choose the crop sizes and cutoff. The 32-image holdout was selected using distinct source IDs and scored after those settings were fixed. All images came from the same OpenRL dataset and the swaps used InsightFace. The CUDA run used a Tesla T4, and the report records image SHA-256 digests, individual scores, and CUDA event timings. [Input selection](../benchmarks/gend_multiview_selection.json) · [CUDA evidence](../benchmarks/gend_multiview_cuda.json) · [Per-image decisions](../benchmarks/gend_multiview_decisions.csv)

| Set | Correct before → after | Swaps detected before → after | False alarms before → after |
|---|---:|---:|---:|
| 48 replay images | 40/48 → 45/48 | 22/24 → 22/24 | 6/24 → 1/24 |
| 32 held-out images | 30/32 → 30/32 | 15/16 → 14/16 | 1/16 → 0/16 |

On the replay, P10 and F07 remain missed swaps and F06 remains a false alarm. On the holdout, H01 remained a miss, H02 became a miss, and the false alarm on H14 was corrected. The held-out results show a tradeoff between false alarms and swap recall on this dataset.

### Portrait-video validation

The portrait-video mode combines the GenD CLIP six-view log-odds and GRACE aligned-face logit. It uses a fixed boundary fitted on an earlier 120 RTFS-10K frames and displays the transformed boundary as 50. GenD alone used its fixed 59% multiview cutoff. The raw comparison records both classifiers on the same 120 fresh frames. An earlier, less strict boundary increased false alarms and remains documented as an experiment.

| RTFS-10K cohort | Mode | TP | TN | FP | FN | Unscored | Accuracy |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development replay | GenD CLIP | 40 | 53 | 7 | 20 | 0 | 77.50% |
| Development replay | GenD + GRACE | 44 | 54 | 6 | 16 | 0 | 81.67% |
| Fresh frames | GenD CLIP | 40 | 56 | 4 | 20 | 0 | 80.00% |
| Fresh frames | GenD + GRACE | 43 | 56 | 4 | 17 | 0 | 82.50% |

On fresh frames, recall rose from 66.67% to 71.67%, and specificity was 93.33% for both. RTFS-10K labels and source metadata distinguish genuine footage, InSwapper and UniFace. The audit verified the confusion counts from individual predictions, the archived T4 execution log and ONNX CUDA profile, and the archived video worker's 120 replay decisions. The current release reproduces all 120 thresholds when fed those recorded component scores. The archived video worker predates the still-photo additions, so a T4 rerun of the exact current video executable remains unverified. [Dataset](https://huggingface.co/datasets/kontur-ai/rtfs-10k) · [Video results, manifests, and raw archives](../benchmarks/grace_video_validation.zip)

### Still-photo validation

The still-photo mode adds GenD DINOv3 to the existing GenD CLIP + GRACE score. Its rule combines the DINOv3 and existing scores with 25% and 75% weights in log-odds space, with the RTFS-derived boundary of 0.13342460924089128 displayed as 50. The evaluation baseline for this holdout is **GenD CLIP + GRACE**. Each detector receives each candidate alone.

| Cohort | Mode | TP | TN | FP | FN | Unscored | Accuracy |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh LFW and Swappir stills | GenD + GRACE | 53 | 53 | 7 | 7 | 0 | 88.33% |
| Fresh LFW and Swappir stills | GenD + GRACE + DINOv3 | 54 | 56 | 4 | 6 | 0 | 91.67% |
| Earlier RTFS video-frame replay | GenD + GRACE | 43 | 56 | 4 | 17 | 0 | 82.50% |
| Earlier RTFS video-frame replay | GenD + GRACE + DINOv3 | 40 | 56 | 4 | 20 | 0 | 80.00% |

On the reported fresh stills, recall increased from 88.33% to 90.00%, and specificity increased from 88.33% to 93.33%. The manifest covers 60 genuine LFW images, 30 Roop swaps and 30 SimSwap swaps. Screening covers exact hashes, four perceptual fingerprints and 180 distinct donor and target identities within the still-photo sample. The academic evaluation uses published research sources and redistributes identifiers and digests. Pretraining overlap, cross-dataset identity overlap and performance on other generators are unverified. The raw still-photo T4 output is not in the submission ZIP, so the recorded execution and per-image still-photo results are **UNVERIFIED in this audit**. The reported increase from 17 to 20 misses on RTFS means the still-photo rule does not resolve the video errors. [Still-photo report](../benchmarks/still_photo_validation.md) · [Source and manifests](../benchmarks/still_photo_reproduction.zip) · [Swappir](https://huggingface.co/datasets/Sumsub/Swappir)

The assignment's custom CUDA pixel normalization kernel is demonstrated by the general ViT worker. The portrait-video and still-photo workers use CPU image decode and face alignment, PyTorch CUDA for GenD and DINOv3, and ONNX Runtime's CUDA provider for GRACE. Model-specific tensor transfers and CUDA-event synchronization belong to those worker paths. The general ViT kernel launch and CPU/CUDA timings apply to the general classifier path. [CUDA notebook](../kaggle/phase5_gpu_worker.ipynb) · [Reference-free worker](../scripts/run_gend_gpu_job.py)

## Forensics and handoff

An SFace reference check compares two faces and reports a cosine score. It can appear alongside classification in a PDF, or alone in a downloadable preview. For scans with qualifying candidates, the wallet requires a completed deepfake classifier and a new PDF before recording simulated handoff consent. The optional SFace comparison requires a trusted original. The GenD, portrait-video, still-photo and general classifier modes score candidates independently.

Matched images are digest-checked before parsing EXIF after classifier results are imported. The report carries source IDs, collection timestamps, evidence SHA-256, pHash match and model results, missing or inconsistent metadata flags, GPS presence, image thumbnails and related audit links. Coordinates stay out of the report. The consent action is bound to a reviewed PDF digest and records a simulated handoff. It provides the official complaint-channel link. [NCCIA complaint portal](https://complaint.nccia.gov.pk/)

The isolated demonstration imported the actual Colab result archive, verified both evidence hashes, and produced a three-page PDF. The exact PNG had no EXIF. The edited JPEG reported a synthetic camera, edit software, a modification time and GPS tag presence. After PDF review, the consent gate rejected a request without consent and recorded the simulated handoff with explicit demo consent. [Evidence PDF](../artifacts/demo/evidence-final.pdf) · [Simulation record](../artifacts/demo/simulated-handoff.json)

## Verification

The React production build ran from a clean ZIP extraction, and all 14 automated tests passed. The checks cover valid uploads, account isolation, tampering, scan scope, candidate ZIP contents, result hash validation, mocked result import, inconsistent EXIF timestamps, PDF digest verification and simulated consent. Browser screenshots show the verified original, candidate matches and EXIF. [Vault screenshot](../artifacts/demo/wallet-demo.jpg) · [Evidence screenshot](../artifacts/demo/wallet-evidence.jpg)

### Instagram photo test

The live app accepted the archived grocery JPEG through its authenticated upload endpoint and added it to the owner's Instagram collection with its original post permalink. An independent copy matched by SHA-256 at 100%. The cropped, resized and recompressed query had a different SHA-256 and matched by pHash at 87.5%. The unrelated NASA photo gave zero matches. A second account saw an inaccessible collection and could not view the owner's scan. A four-rank General Scan verified coverage across 101 candidates. [Photo license and provenance](../datasets/photo_demo/README.md) · [HTTP/MPI proof](../artifacts/verification/photo-workflow.json) · [Live dashboard capture](../artifacts/verification/instagram-evidence.jpg)

The archived candidate ran on a Tesla T4 after the notebook verified its SHA-256 against the exported job manifest. Three repeated timed trials gave a median of 425.42 ms on CPU and 23.83 ms on GPU. Colab returned a 22.98% likelihood at the 50% cutoff. The dashboard verified the imported digest, displayed the source permalink, and flagged the missing EXIF. The proof PDF uses sylvar's CC BY 2.0 photograph. [CUDA result](../artifacts/verification/instagram-cuda-result.json) · [Photo evidence PDF](../artifacts/verification/instagram-evidence.pdf)
