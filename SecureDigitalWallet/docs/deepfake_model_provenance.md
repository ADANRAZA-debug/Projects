# Deepfake Model Provenance

- **Model Name:** `dima806/deepfake_vs_real_image_detection`
- **Repository:** Hugging Face Hub (`https://huggingface.co/dima806/deepfake_vs_real_image_detection`)
- **Architecture:** Vision Transformer (`ViTForImageClassification`, `google/vit-base-patch16-224-in21k` backbone)
- **License:** Apache 2.0
- **Input Requirements:**
  - Dimensions: `224 x 224` RGB (`3` channels)
  - Normalization: `normalized = (pixel / 255.0 - 0.5) / 0.5` (maps `[0, 255]` to `[-1.0, 1.0]`), NCHW layout `(1, 3, 224, 224)`
- **Output Classes:**
  - `Real` / `Fake` logits converted via `softmax` to a `0–100%` deepfake likelihood score.
  - Configurable threshold (default `50.0%`):
    - `>= threshold`: **Likely manipulated**
    - `< threshold`: **Not flagged**
    - Corrupt/unreadable/unsupported image: **Uncertain / Unsupported**
- **Known Limitations:**
  - **Task Scope:** Trained specifically to distinguish real images from AI-generated fake images, which is **not** equivalent to detecting all face-swap deepfakes or general photographic manipulations.
  - **Concept Drift:** Per the author's model card, the training data is older and newer image-generation methods cause concept drift.
  - **Score Interpretation:** Model output is a statistical likelihood score, **not** proof of authenticity, **not** proof of criminal activity, and **not** the percentage of manipulated pixels.
  - May produce false positives on heavily compressed or resized images and false negatives on unseen generative architectures.

## Paired face-swap evaluation

The correctness script evaluates matched genuine and InsightFace `inswapper_128` photos from a pinned public dataset. It preserves the model revision, input transformation and 50% cutoff. The small sample covers one face-swap generator and the source model's training overlap with the evaluation set is unknown. The dashboard and evidence package use an explicit manual-review notice within five percentage points of the cutoff. This heuristic flags borderline model outputs for review. [Dataset and method](https://huggingface.co/datasets/Sowaiba01/Deepfake) · [Per-image results](../benchmarks/face_swap_results.json)
