"""Model identities shared by wallet manifests and the face-swap worker."""

LEGACY_MODEL = "dima806/deepfake_vs_real_image_detection"
FACE_SWAP_MODEL = "Sowaiba01/deepguard-ai"
FACE_SWAP_REVISION = "d2527973ab262a4db398c6f1ff86a2a0f9b84747"
GEND_MODEL = "yermandy/GenD_CLIP_L_14"
GEND_REVISION = "891ce014a0308386c4d7d25b3dcf436a22db5504"
GEND_CUTOFF = 50.0
GEND_MULTIVIEW_POLICY = "multiview-log-odds-v1"
GEND_MULTIVIEW_CUTOFF = 59.0
REFERENCE_MODEL = "OpenCV SFace"
REFERENCE_REVISION = "ba91a3b91d00d76e86540d4013f944bd6b514e39"
REFERENCE_CUTOFF = 0.50
REFERENCE_SCENE_CHECK = "sift-affine-v1"
REFERENCE_SCENE_CUTOFF = 0.55
