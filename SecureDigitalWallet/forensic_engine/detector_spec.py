"""Model identities shared by wallet manifests and the face-swap worker."""

import math

LEGACY_MODEL = "dima806/deepfake_vs_real_image_detection"
LEGACY_REVISION = "29e4cf9efc543845610045f6ba7e88e5cf9d9301"
FACE_SWAP_MODEL = "Sowaiba01/deepguard-ai"
FACE_SWAP_REVISION = "d2527973ab262a4db398c6f1ff86a2a0f9b84747"
GEND_MODEL = "yermandy/GenD_CLIP_L_14"
GEND_REVISION = "891ce014a0308386c4d7d25b3dcf436a22db5504"
GEND_CUTOFF = 50.0
GEND_MULTIVIEW_POLICY = "multiview-log-odds-v1"
GEND_RECOVERY_POLICY = "multiview-recovery-v2"
GEND_MULTIVIEW_POLICIES = (GEND_MULTIVIEW_POLICY, GEND_RECOVERY_POLICY)
GEND_MULTIVIEW_CUTOFF = 59.0
GEND_MULTIVIEW_CONTEXTS = (1.30, 1.85, 2.15)
REFERENCE_MODEL = "OpenCV SFace"
REFERENCE_REVISION = "ba91a3b91d00d76e86540d4013f944bd6b514e39"
REFERENCE_CUTOFF = 0.50
REFERENCE_SCENE_CHECK = "sift-affine-v1"
REFERENCE_SCENE_CUTOFF = 0.55


def aggregate_gend_views(scores):
    probabilities = [min(.9999, max(.0001, score / 100)) for score in scores]
    mean_log_odds = sum(math.log(value / (1 - value)) for value in probabilities) / len(probabilities)
    return 100 / (1 + math.exp(-mean_log_odds))
