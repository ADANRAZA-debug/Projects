"""Model identities shared by wallet manifests and the face-swap worker."""

import math

LEGACY_MODEL = "dima806/deepfake_vs_real_image_detection"
LEGACY_REVISION = "29e4cf9efc543845610045f6ba7e88e5cf9d9301"
FACE_SWAP_MODEL = "Sowaiba01/deepguard-ai"
FACE_SWAP_REVISION = "d2527973ab262a4db398c6f1ff86a2a0f9b84747"
FACE_SWAP_WEIGHTS_SHA256 = "2ab7bf75ef6ca81ecf2ca6b8d9c4f9349fbe4b083d0829f3edfa243b916e59b3"
GEND_MODEL = "yermandy/GenD_CLIP_L_14"
GEND_REVISION = "891ce014a0308386c4d7d25b3dcf436a22db5504"
GEND_CUTOFF = 50.0
GEND_MULTIVIEW_POLICY = "multiview-log-odds-v1"
GEND_RECOVERY_POLICY = "multiview-recovery-v2"
GEND_DINO_RESCUE_POLICY = "gend-dino-corroboration-v1"
GEND_REVIEW_POLICY = "gend-grace-dino-corroboration-v2"
GEND_DEEPGUARD_POLICY = "gend-grace-dino-deepguard-corroboration-v3"
GEND_DEEPGUARD_CONTEXT_POLICY = "gend-grace-dino-deepguard-context-v4"
GEND_PAIRED_POLICY = "gend-paired-review-v6"
GEND_CONSENSUS_POLICY = "gend-dino-view-consensus-v5"
GEND_MULTIVIEW_POLICIES = (GEND_MULTIVIEW_POLICY, GEND_RECOVERY_POLICY)
GEND_MULTIVIEW_CUTOFF = 59.0
GEND_MULTIVIEW_CONTEXTS = (1.30, 1.85, 2.15)
GEND_GRACE_VIDEO_POLICY = "gend-grace-video-v1"
GEND_GRACE_VIDEO_CUTOFF = 50.0
GEND_GRACE_VIDEO_WEIGHTS = (0.8094694627902099, 0.29142849468047444, -0.09259757721237581)
GEND_GRACE_VIDEO_BOUNDARY = 0.587386718210009
STILL_PHOTO_POLICY = "gend-grace-dino-still-v1"
DINO_MODEL = "yermandy/GenD_DINOv3_L"
DINO_REVISION = "7c6ce541b303c0a10d9a509fffc0eb772bfad9cb"
DINO_WEIGHTS_SHA256 = "76d45aa5528a9f82520b8c251578248ea4569e32ea2bf5b4e7cd850bbe51f1aa"
STILL_PHOTO_DINO_WEIGHT = 0.25
STILL_PHOTO_LOG_ODDS_CUTOFF = 0.13342460924089128
GRACE_REVISION = "54d2f8c149915e9da6d800adb6ec961e290254f0"
GRACE_WEIGHTS_SHA256 = "f5b842d058de713f6ed97b21e9e98ce12751b0c3c5808a01dd31b01f7c5b5075"
GRACE_CUTOFF = 68.83637020364404
REFERENCE_MODEL = "OpenCV SFace"
REFERENCE_REVISION = "ba91a3b91d00d76e86540d4013f944bd6b514e39"
REFERENCE_CUTOFF = 0.50
REFERENCE_SCENE_CHECK = "sift-affine-v1"
REFERENCE_SCENE_CUTOFF = 0.55


def aggregate_gend_views(scores):
    probabilities = [min(.9999, max(.0001, score / 100)) for score in scores]
    mean_log_odds = sum(math.log(value / (1 - value)) for value in probabilities) / len(probabilities)
    return 100 / (1 + math.exp(-mean_log_odds))


def corroborated_gend_score(gend_score, gend_views, dino_views):
    """Keep GenD alerts and promote a tight-crop alert only with DINOv3 corroboration."""
    if gend_score is None or not dino_views or not 40 <= gend_score < GEND_MULTIVIEW_CUTOFF:
        return gend_score
    tight_crop = min(gend_views[:2])
    corroboration = min(dino_views)
    return min(tight_crop, corroboration) if tight_crop >= 75 and corroboration >= 85 else gend_score


def reviewed_gend_score(gend_score, gend_views, dino_views, grace_logit):
    """Review borderline CLIP scores using GRACE support or strong DINOv3 disagreement."""
    score = corroborated_gend_score(gend_score, gend_views, dino_views)
    if gend_score is None or not dino_views or score != gend_score:
        return score
    cutoff = GEND_MULTIVIEW_CUTOFF
    if 40 <= score < cutoff and min(gend_views[:4]) >= 55 and grace_logit is not None:
        grace = score_from_log_odds(grace_logit)
        if grace >= 75:
            return grace
    if cutoff <= score < 80 and max(dino_views) < 25:
        return min(score, *gend_views[-2:])
    return score


def deepguard_corroborated_score(gend_score, gend_views, dino_views, grace_logit, deepguard_views, *,
                                context_review=False, require_view_consensus=False, paired_review=False):
    """Promote only strong localized DeepGuard evidence supported by two other detectors."""
    score = reviewed_gend_score(gend_score, gend_views, dino_views, grace_logit)
    if (paired_review and score is not None and gend_score >= GEND_MULTIVIEW_CUTOFF
            and score >= GEND_MULTIVIEW_CUTOFF and dino_views):
        # A crop and its reflection provide a pair. Preserve strong localized
        # evidence even when wider crops dilute the face. This is a review
        # score, not a calibrated probability. Gates fitted on the 96 replays.
        pairs = [min(dino_views[i:i + 2]) for i in range(0, 6, 2)]
        support = max(pairs[0] / 85, max(pairs) / 90)
        if grace_logit is not None:
            if grace_logit >= 0:
                support = max(support, max(gend_views[:2]) / 88)
            if score_from_log_odds(grace_logit) >= 85:
                support = max(support, max(gend_views[2:]) / 90)
        if support < 1:
            return min(score, GEND_MULTIVIEW_CUTOFF * support)
    if (require_view_consensus and score is not None and gend_score >= GEND_MULTIVIEW_CUTOFF
            and score >= GEND_MULTIVIEW_CUTOFF and dino_views):
        # Require agreement in at least half of the six DINOv3 views for a direct GenD alert.
        support = sorted(dino_views, reverse=True)[2]
        if support < 80:
            return min(score, GEND_MULTIVIEW_CUTOFF * support / 80)
    if score is None or score >= GEND_MULTIVIEW_CUTOFF or not deepguard_views or grace_logit is None:
        return score
    full, crop = deepguard_views
    grace = score_from_log_odds(grace_logit)
    tight_support = grace >= 60 and min(gend_views[:2]) >= 35
    medium_support = context_review and grace >= 90 and min(gend_views[2:4]) >= 35
    if crop >= 99 and full >= 5 and (tight_support or medium_support):
        return min(crop, grace)
    return score


def log_odds(score):
    p = min(.9999, max(.0001, score / 100))
    return math.log(p / (1 - p))


def score_from_log_odds(value):
    exp = math.exp(-abs(value))
    return 100 * (1 if value >= 0 else exp) / (1 + exp)


def combine_video_scores(gend_score, grace_logit):
    """Map the fixed decision boundary to 50 and retain each model's fallback cutoff."""
    if gend_score is None and grace_logit is None:
        return None
    if gend_score is None:
        value = grace_logit - log_odds(GRACE_CUTOFF)
    elif grace_logit is None:
        value = log_odds(gend_score) - log_odds(GEND_MULTIVIEW_CUTOFF)
    else:
        a, b, bias = GEND_GRACE_VIDEO_WEIGHTS
        value = a * log_odds(gend_score) + b * grace_logit + bias - GEND_GRACE_VIDEO_BOUNDARY
    return score_from_log_odds(value)


def combine_still_photo_scores(video_score, dino_score):
    if video_score is None and dino_score is None:
        return None
    if dino_score is None:
        value = log_odds(video_score)
    elif video_score is None:
        value = log_odds(dino_score)
    else:
        weight = STILL_PHOTO_DINO_WEIGHT
        value = weight * log_odds(dino_score) + (1 - weight) * log_odds(video_score)
    return score_from_log_odds(value - STILL_PHOTO_LOG_ODDS_CUTOFF)
