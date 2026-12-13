"""Reference-free GenD DINOv3 inference using data-only weights."""
import hashlib

import cv2
import torch

from forensic_engine.face_swap import YUNET_REVISION, YUNET_SHA256, verified_file
from forensic_engine.gend_face import GenDFaceDetector
from forensic_engine.detector_spec import (
    DINO_MODEL as MODEL, DINO_REVISION as REVISION, DINO_WEIGHTS_SHA256 as WEIGHTS_SHA256,
)


class DinoFaceDetector(GenDFaceDetector):
    def __init__(self, cache, device="cuda"):
        from huggingface_hub import hf_hub_download
        from safetensors import safe_open
        from transformers import DINOv3ViTConfig, DINOv3ViTImageProcessorFast, DINOv3ViTModel

        path = hf_hub_download(MODEL, "model.safetensors", revision=REVISION, cache_dir=cache / "hub")
        with open(path, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != WEIGHTS_SHA256:
                raise ValueError("GenD DINOv3 model SHA-256 mismatch.")
        landmark_url = (f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{YUNET_REVISION}"
                        "/models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
        yunet = verified_file(cache / "yunet.onnx", landmark_url, YUNET_SHA256)
        self.faces = cv2.FaceDetectorYN.create(str(yunet), "", (320, 320), .75, .3, 5000)
        config = DINOv3ViTConfig(hidden_size=1024, intermediate_size=4096, num_attention_heads=16,
                                num_hidden_layers=24, num_register_tokens=4, image_size=224,
                                patch_size=16, pos_embed_rescale=2.0, rope_theta=100.0,
                                layerscale_value=1.0, query_bias=True, key_bias=False,
                                value_bias=True, proj_bias=True)
        with torch.device("meta"):
            self.encoder = DINOv3ViTModel(config)
            self.head = torch.nn.Linear(1024, 2)
        with safe_open(path, framework="pt", device="cpu") as weights:
            prefix = "feature_extractor.backbone."
            self.encoder.load_state_dict({key.removeprefix(prefix): weights.get_tensor(key)
                                          for key in weights.keys() if key.startswith(prefix)}, assign=True)
            self.head.load_state_dict({key: weights.get_tensor(f"model.linear.{key}")
                                       for key in ("weight", "bias")}, assign=True)
        # RoPE frequencies are derived from the config and are not in the tensor file.
        from transformers.models.dinov3_vit.modeling_dinov3_vit import DINOv3ViTRopePositionEmbedding
        self.encoder.rope_embeddings = DINOv3ViTRopePositionEmbedding(config)
        self.device = torch.device(device)
        self.encoder.eval().to(self.device)
        self.head.eval().to(self.device)
        self.processor = DINOv3ViTImageProcessorFast(
            size={"height": 224, "width": 224}, resample=2, do_center_crop=False,
            image_mean=[.485, .456, .406], image_std=[.229, .224, .225],
        )

    @torch.inference_mode()
    def score_views(self, crops):
        pixels = self.processor(images=crops, return_tensors="pt").pixel_values.to(self.device)
        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        start.record()
        embedding = self.encoder(pixel_values=pixels).last_hidden_state[:, 0]
        result = self.head(torch.nn.functional.normalize(embedding)).softmax(dim=-1)[:, 1]
        end.record()
        end.synchronize()
        return [100 * value for value in result.tolist()], start.elapsed_time(end)
