"""Pinned DeepGuard EfficientNet-B4 face-swap detector and CPU/CUDA preprocessing."""

import hashlib
import io
import time
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np
import timm
import torch
from PIL import Image, ImageOps

from forensic_engine.detector_spec import FACE_SWAP_MODEL as MODEL_NAME, FACE_SWAP_REVISION as MODEL_REVISION
from forensic_engine.detector_spec import FACE_SWAP_WEIGHTS_SHA256 as MODEL_SHA256

YUNET_REVISION = "f12e12798e8314f7c074a6656816c048dcc95b7a"
YUNET_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
SIZE = 224
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
BLOCK = (16, 16, 1)
GRID = (14, 14, 2)


def verified_file(path, url, expected_digest):
    if not path.is_file():
        with urlopen(url, timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected_digest:
            raise ValueError(f"Download failed SHA-256 verification for {path.name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    with path.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != expected_digest:
            raise ValueError(f"Unexpected SHA-256 for {path.name}")
    return path


def elapsed_ms(start):
    return (time.perf_counter() - start) * 1000


class FaceSwapDetector:
    def __init__(self, cache, device="cpu"):
        cache = Path(cache)
        checkpoint_name = "efficientnet_b4_deepguard_v2.pth"
        model_url = f"https://huggingface.co/{MODEL_NAME}/resolve/{MODEL_REVISION}/{checkpoint_name}"
        yunet_url = (
            f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{YUNET_REVISION}"
            "/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
        )
        model_path = verified_file(cache / checkpoint_name, model_url, MODEL_SHA256)
        yunet_path = verified_file(cache / "yunet.onnx", yunet_url, YUNET_SHA256)
        self.faces = cv2.FaceDetectorYN.create(str(yunet_path), "", (320, 320), 0.75, 0.3, 5000)
        self.model = DeepGuard()
        checkpoint = torch.load(model_path, weights_only=True, map_location="cpu")
        self.model.load_state_dict(checkpoint)
        self.model.eval().to(device)
        self.device = device
        if device == "cuda":
            self.configure_cuda()

    def configure_cuda(self):
        from numba import cuda

        self.stream = torch.cuda.Stream()
        self.numba_stream = cuda.external_stream(self.stream.cuda_stream)
        self.cuda = cuda

        @cuda.jit
        def normalize(rgb, out):
            x, y, view = cuda.grid(3)
            if x < out.shape[3] and y < out.shape[2]:
                for channel in range(3):
                    out[view, channel, y, x] = (
                        np.float32(rgb[view, y, x, channel]) / np.float32(255) - MEAN[channel]
                    ) / STD[channel]

        self.normalize = normalize

    def prepare(self, image_bytes):
        with Image.open(io.BytesIO(image_bytes)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
        width, height = image.size
        scale = min(1, 960 / max(width, height))
        reduced = image.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.BILINEAR)
        self.faces.setInputSize(reduced.size)
        _, faces = self.faces.detect(cv2.cvtColor(np.asarray(reduced), cv2.COLOR_RGB2BGR))
        if faces is None:
            return None
        x, y, w, h = max(faces, key=lambda face: face[2] * face[3])[:4] / scale
        left, top = max(0, int(x - w * .25)), max(0, int(y - h * .25))
        right, bottom = min(width, int(x + w * 1.25)), min(height, int(y + h * 1.25))
        if right <= left or bottom <= top:
            return None
        crop = image.crop((left, top, right, bottom))
        return np.stack([np.asarray(view.resize((SIZE, SIZE), Image.Resampling.BILINEAR)) for view in (image, crop)])

    @staticmethod
    def cpu_tensor(pixels):
        normalized = (pixels.astype(np.float32) / np.float32(255) - MEAN) / STD
        return torch.from_numpy(np.ascontiguousarray(normalized.transpose(0, 3, 1, 2)))

    @torch.inference_mode()
    def score(self, pixels, verify_pixels=False):
        start = time.perf_counter()
        if self.device == "cpu":
            tensor = self.cpu_tensor(pixels)
            preprocess = elapsed_ms(start)
            clock = time.perf_counter()
            probabilities = self.model(tensor).sigmoid().tolist()
            return min(probabilities), {"preprocess_ms": preprocess, "inference_ms": elapsed_ms(clock),
                                        "total_ms": elapsed_ms(start), "view_scores": probabilities}

        pinned = torch.from_numpy(pixels.copy()).pin_memory()
        stage = elapsed_ms(start)
        with torch.cuda.stream(self.stream):
            clock = time.perf_counter()
            rgb = pinned.to("cuda", non_blocking=True)
            tensor = torch.empty((2, 3, SIZE, SIZE), dtype=torch.float32, device="cuda")
            self.stream.synchronize()
            h2d = elapsed_ms(clock)
            clock = time.perf_counter()
            self.normalize[GRID, BLOCK, self.numba_stream](
                self.cuda.as_cuda_array(rgb, sync=False), self.cuda.as_cuda_array(tensor, sync=False)
            )
            self.stream.synchronize()
            preprocess = elapsed_ms(clock)
            clock = time.perf_counter()
            probabilities = self.model(tensor).sigmoid()
            self.stream.synchronize()
            inference = elapsed_ms(clock)
            clock = time.perf_counter()
            view_scores = probabilities.tolist()
            metrics = {"host_pin_ms": stage, "h2d_ms": h2d, "kernel_ms": preprocess,
                       "inference_ms": inference, "d2h_ms": elapsed_ms(clock), "total_ms": elapsed_ms(start)}
            if verify_pixels:
                diff = (tensor.cpu() - self.cpu_tensor(pixels)).abs()
                metrics["pixel_check"] = {
                    "positions": 2 * SIZE * SIZE, "rgb_values": diff.numel(),
                    "above_1e-6": int((diff > 1e-6).count_nonzero()), "max_error": diff.max().item(),
                }
            return min(view_scores), {**metrics, "view_scores": view_scores}


class DeepGuard(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.backbone = timm.create_model("efficientnet_b4", pretrained=False, num_classes=0, global_pool="avg")
        self.head = torch.nn.Sequential(
            torch.nn.Linear(self.backbone.num_features, 512), torch.nn.GELU(), torch.nn.Dropout(.3),
            torch.nn.Linear(512, 128), torch.nn.GELU(), torch.nn.Dropout(.2), torch.nn.Linear(128, 1),
        )

    def forward(self, images):
        return self.head(self.backbone(images)).squeeze(1)
