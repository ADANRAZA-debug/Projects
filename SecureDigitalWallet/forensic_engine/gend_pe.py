"""Reference-free GenD candidate combining CLIP and the companion PE encoder."""

import hashlib
import math

import timm
import torch
from huggingface_hub import hf_hub_download
from PIL import Image
from safetensors import safe_open

from forensic_engine.gend_face import GenDFaceDetector, MULTIVIEW_CONTEXTS


MODEL = "yermandy/GenD_PE_L"
REVISION = "4fd5a38cf071af2640d314110826ed5cd25cab88"
WEIGHTS_SHA256 = "e2367f8db3a6b76f8d5cc5857f1ed0ea0993b33c9e1f428d3b06e5ca95de2213"
PE_CONTEXTS = (1.1, 1.3, 1.55, 1.85)
# Nonnegative ridge logistic fit on the earlier, disjoint 48-image development cohort.
FUSION_WEIGHTS = (.762238306781, .210945109003, -.878242323066)
CUTOFF = 50.0


def fuse_views(clip_scores, pe_scores):
    def mean_logit(scores):
        p = [min(.9999, max(.0001, score / 100)) for score in scores]
        return sum(math.log(value / (1 - value)) for value in p) / len(p)

    a, b, bias = FUSION_WEIGHTS
    logit = a * mean_logit(clip_scores) + b * mean_logit(pe_scores) + bias
    return 100 / (1 + math.exp(-logit))


class GenDFusionDetector:
    def __init__(self, cache):
        self.clip = GenDFaceDetector(cache)
        path = hf_hub_download(MODEL, "model.safetensors", revision=REVISION, cache_dir=cache / "hub")
        with open(path, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != WEIGHTS_SHA256:
                raise ValueError("GenD PE model SHA-256 mismatch.")
        self.pe = timm.create_model("vit_pe_core_large_patch14_336", pretrained=False, dynamic_img_size=True)
        config = timm.data.resolve_model_data_config(self.pe)
        self.transform = timm.data.create_transform(**{**config, "input_size": (3, 224, 224)}, is_training=False)
        self.pe.head = torch.nn.Identity()
        self.head = torch.nn.Linear(1024, 2)
        with safe_open(path, framework="pt", device="cpu") as weights:
            prefix = "feature_extractor.backbone."
            self.pe.load_state_dict({k.removeprefix(prefix): weights.get_tensor(k)
                                     for k in weights.keys() if k.startswith(prefix)})
            self.head.load_state_dict({k: weights.get_tensor(f"model.linear.{k}") for k in ("weight", "bias")})
        self.pe.eval().to("cuda")
        self.head.eval().to("cuda")

    @torch.inference_mode()
    def score_pe(self, crops):
        pixels = torch.stack([self.transform(Image.fromarray(crop)) for crop in crops]).to("cuda")
        embeddings = self.pe(pixels)
        scores = self.head(torch.nn.functional.normalize(embeddings)).softmax(-1)[:, 1]
        return [score * 100 for score in scores.tolist()]

    def score_pair(self, payload):
        contexts = (*MULTIVIEW_CONTEXTS, *PE_CONTEXTS)
        crops = self.clip.prepare_views(payload, contexts)
        baseline = clip_scores = None
        if crops is not None:
            baseline, _, clip_scores = self.clip.score_multiview(crops[:len(MULTIVIEW_CONTEXTS)])
        recovered = False
        if crops is None:
            crops = self.clip.recover_views(payload, contexts)
            recovered = crops is not None
        if crops is None:
            return {"before_score": baseline, "after_score": None, "landmark_recovery": False}
        if clip_scores is None:
            _, _, clip_scores = self.clip.score_multiview(crops[:len(MULTIVIEW_CONTEXTS)])
        pe_scores = self.score_pe(crops[len(MULTIVIEW_CONTEXTS):])
        return {"before_score": baseline, "after_score": fuse_views(clip_scores, pe_scores),
                "clip_scores": clip_scores, "pe_scores": pe_scores, "landmark_recovery": recovered}
