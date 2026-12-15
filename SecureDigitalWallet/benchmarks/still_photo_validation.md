# SecureDigitalWallet still-photo validation

The **Still photos without original** mode scored 110 of 120 fresh still photos on Google Colab's Tesla T4. It caught 54 of 60 swaps and correctly cleared 56 of 60 genuine photos. Each detector saw only the candidate image.

The baseline for this still-photo test was the shipping **GenD CLIP + GRACE** mode. The raw still-photo proof files were generated in the recorded Colab session. Independent verification of their per-image results remains **UNVERIFIED** from the files in the submission ZIP.

| Cohort and detector | Accuracy | True swaps flagged | Missed swaps | False alarms | Unscored |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fresh still photos, shipping GenD + GRACE | 106/120 (88.33%) | 53/60 | 7 | 7 | 0 |
| Fresh still photos, DINOv3 alone at 50 | 104/120 (86.67%) | 47/60 | 13 | 3 | 0 |
| Fresh still photos, released still-photo mode | 110/120 (91.67%) | 54/60 | 6 | 4 | 0 |
| Earlier RTFS replay, existing portrait-video mode | 99/120 (82.50%) | 43/60 | 17 | 4 | 0 |
| Earlier RTFS replay, still-photo mode | 96/120 (80.00%) | 40/60 | 20 | 4 | 0 |

On the still photos, the release recovered two missed swaps and introduced one new miss. It cleared four original false alarms and introduced one new false alarm. Roop recall stayed at 24/30 and SimSwap recall rose from 29/30 to 30/30. Precision rose from 88.33% to 93.10%. Specificity rose from 88.33% to 93.33%. The paired exact McNemar p-value was 0.2891 (six improvements, two regressions). On the earlier RTFS frames the still-photo rule recovered three missed swaps and introduced six new misses, so the wallet keeps the earlier detector for portrait video.

| Changed still-photo case | Before → after |
| --- | --- |
| `photo-27ee8b685e2832` | False alarm → correct |
| `photo-b8a4fc99474236` | Correct → false alarm |
| `photo-e8c4854bed0826` | Correct → missed swap |
| `photo-657685317c7b37` | Missed swap → correct |
| `photo-9b4ac9d8fdf32c` | False alarm → correct |
| `photo-bdb0eafa6eb0b9` | Missed swap → correct |
| `photo-1d70020a5d107a` | False alarm → correct |
| `photo-4ce1ca9d18595b` | False alarm → correct |

## Reproduce the test

Open the [still-photo benchmark](../kaggle/swappir_still_photo_t4.ipynb) on a Colab Tesla T4 and run all. It fetches the pinned public research sources, locks the rule on the earlier RTFS frames, tests the new stills, and generates a ZIP with the raw per-image scores, manifest, environment and logs. The [reproduction bundle](still_photo_reproduction.zip) contains the notebook inputs, the independently regenerated holdout manifest, and scripts to verify the results and replay the wallet worker. It contains no face media or weights.

The new rule puts 25% weight on the GenD DINOv3 score and 75% weight on the existing GenD + GRACE score in log-odds space. It uses the RTFS-frozen cutoff of 0.13342460924089128, displayed as 50 by the wallet. The raw LFW genuine photos and Swappir swaps were selected deterministically and screened for duplicates and repeated subjects within the holdout. This is a small sample of one source domain and two swap tools. Different capture pipelines and image encoding can affect the results. [GenD DINOv3 model](https://huggingface.co/yermandy/GenD_DINOv3_L) · [Swappir dataset](https://huggingface.co/datasets/Sumsub/Swappir) · [LFW dataset](https://scikit-learn.org/stable/modules/generated/sklearn.datasets.fetch_lfw_people.html)

## Colab execution record

The benchmark reported an NVIDIA Tesla T4 with compute capability 7.5, PyTorch 2.14.1+cu130 and CUDA 13.0. A separate replay through the release wallet worker returned successfully after checking all 120 predictions against the earlier benchmark decisions. The raw files below were generated in Colab. The hashes were read from Colab, and the downloadable files are available during the live runtime or by rerunning the benchmark.

| Runtime output | Reported SHA-256 |
| --- | --- |
| `sdw-still-photo-proof.zip` | `b861a9ab481b7e2eedc1b7b05e3ce86747835d19b50797a9e006ce81d33223d4` |
| `sdw-still-wallet-proof.zip` | `1327bc91e2075a5d62dd8da6ff0ec11c76df994312d9b61002cfdce143081ae6` |
