"""Single-image GenD CLIP classification with a pinned, data-only checkpoint."""
import hashlib
import io
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image, ImageOps

from forensic_engine.detector_spec import (
    GEND_CUTOFF as CUTOFF, GEND_MODEL as MODEL, GEND_MULTIVIEW_CONTEXTS as MULTIVIEW_CONTEXTS,
    GEND_REVISION as REVISION, aggregate_gend_views as aggregate_views,
)
from forensic_engine.face_swap import YUNET_REVISION, YUNET_SHA256, verified_file


WEIGHTS_SHA256 = "d76f0bdfd74a29fe1b1c1b84a80ac92486993e426878e8c7a3944281fbb96833"
LANDMARK_TEMPLATE = np.array([[.34, .46], [.66, .46], [.50, .64], [.37, .82], [.63, .82]], np.float32)


class GenDFaceDetector:
    def __init__(self, cache, device="cuda"):
        from huggingface_hub import hf_hub_download
        from safetensors import safe_open
        from transformers import CLIPImageProcessor, CLIPVisionConfig, CLIPVisionModel

        cache = Path(cache)
        url = (f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{YUNET_REVISION}/"
               "models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
        yunet = verified_file(cache / "yunet.onnx", url, YUNET_SHA256)
        self.faces = cv2.FaceDetectorYN.create(str(yunet), "", (320, 320), .75, .3, 5000)
        path = hf_hub_download(MODEL, "model.safetensors", revision=REVISION, cache_dir=cache / "hub")
        with open(path, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != WEIGHTS_SHA256:
                raise ValueError("GenD model SHA-256 mismatch.")
        config = CLIPVisionConfig(hidden_size=1024, intermediate_size=4096, num_hidden_layers=24,
                                  num_attention_heads=16, patch_size=14, image_size=224, hidden_act="quick_gelu")
        self.encoder = CLIPVisionModel(config)
        self.head = torch.nn.Linear(1024, 2)
        with safe_open(path, framework="pt", device="cpu") as weights:
            prefix = "feature_extractor."
            self.encoder.load_state_dict({key.removeprefix(prefix): weights.get_tensor(key)
                                          for key in weights.keys() if key.startswith(prefix + "vision_model.")})
            self.head.load_state_dict({key: weights.get_tensor(f"model.linear.{key}") for key in ("weight", "bias")})
        self.device = torch.device(device)
        self.encoder.eval().to(self.device)
        self.head.eval().to(self.device)
        self.processor = CLIPImageProcessor()

    def prepare(self, payload):
        views = self.prepare_views(payload, (1.3,))
        return None if views is None else views[0]

    def recover_views(self, payload, contexts):
        """Retry face alignment at alternate scales after the standard detector abstains."""
        try:
            for size, confidence in ((640, .45), (960, .40), (320, .38)):
                self.faces.setScoreThreshold(confidence)
                crops = self.prepare_views(payload, contexts, max_face_side=size, allow_upscale=True)
                if crops is not None:
                    return crops
        finally:
            self.faces.setScoreThreshold(.75)
        return None

    def prepare_views(self, payload, contexts, *, max_face_side=640, allow_upscale=False):
        with Image.open(io.BytesIO(payload)) as image:
            rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
        height, width = rgb.shape[:2]
        scale = min(3 if allow_upscale else 1, max_face_side / max(width, height))
        size = max(1, round(width * scale)), max(1, round(height * scale))
        smaller = cv2.resize(rgb, size) if scale != 1 else rgb
        self.faces.setInputSize(size)
        _, faces = self.faces.detect(cv2.cvtColor(smaller, cv2.COLOR_RGB2BGR))
        if faces is None:
            return None
        face = max(faces, key=lambda item: item[2] * item[3])
        landmarks = face[4:14].reshape(5, 2) / scale
        size = 256
        crops = []
        for context in contexts:
            destination = (LANDMARK_TEMPLATE + (context - 1) / 2) * (size / context)
            transform, _ = cv2.estimateAffinePartial2D(landmarks, destination, method=cv2.LMEDS)
            if transform is None:
                return None
            crops.append(cv2.warpAffine(rgb, transform, (size, size), flags=cv2.INTER_LINEAR))
        return crops

    @torch.inference_mode()
    def score(self, crop):
        scores, inference_ms = self.score_views([crop])
        return scores[0], inference_ms

    def score_multiview(self, crops):
        views = [view for crop in crops for view in (crop, np.ascontiguousarray(crop[:, ::-1]))]
        scores, inference_ms = self.score_views(views)
        return aggregate_views(scores), inference_ms, scores

    @torch.inference_mode()
    def score_views(self, crops):
        pixels = self.processor(images=crops, return_tensors="pt").pixel_values.to(self.device)
        if self.device.type == "cuda":
            start = torch.cuda.Event(enable_timing=True)
            stop = torch.cuda.Event(enable_timing=True)
            start.record()
        embedding = self.encoder(pixel_values=pixels).pooler_output
        scores = self.head(torch.nn.functional.normalize(embedding)).softmax(dim=-1)[:, 1]
        inference_ms = None
        if self.device.type == "cuda":
            stop.record()
            stop.synchronize()
            inference_ms = start.elapsed_time(stop)
        return [100 * value for value in scores.tolist()], inference_ms
