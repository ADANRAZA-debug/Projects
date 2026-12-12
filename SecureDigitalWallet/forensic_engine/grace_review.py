"""Pinned reference-free GRACE student running on the ONNX CUDA provider."""
import io
import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from forensic_engine.face_swap import YUNET_REVISION, YUNET_SHA256, verified_file
from forensic_engine.detector_spec import GRACE_CUTOFF as CUTOFF, GRACE_REVISION as REVISION
from forensic_engine.detector_spec import GRACE_WEIGHTS_SHA256 as WEIGHTS_SHA256

MODEL = "grace-cap/grace-deepfake-models"
TEMPERATURE = 1.3914392618007796


class GraceReview:
    def __init__(self, cache, *, profile=False):
        import onnxruntime as ort

        model = verified_file(cache / "grace_student.onnx",
                              f"https://huggingface.co/{MODEL}/resolve/{REVISION}/v2_full_ffpp/grace_student.onnx",
                              WEIGHTS_SHA256)
        landmark_model = verified_file(
            cache / "yunet.onnx",
            f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{YUNET_REVISION}"
            "/models/face_detection_yunet/face_detection_yunet_2023mar.onnx", YUNET_SHA256,
        )
        self.detector = cv2.FaceDetectorYN.create(str(landmark_model), "", (320, 320), .75, .3, 5000)
        ort.preload_dlls()
        options = ort.SessionOptions()
        options.enable_profiling = profile
        options.profile_file_prefix = str(cache / "grace-profile")
        self.session = ort.InferenceSession(str(model), sess_options=options, providers=["CUDAExecutionProvider"])
        if self.session.get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("GRACE could not initialize its CUDA provider")

    def finish_profile(self):
        path = Path(self.session.end_profiling())
        devices = Counter((event["args"].get("provider"), event["args"].get("op_name"))
                          for event in json.loads(path.read_bytes()) if event.get("args", {}).get("provider"))
        if not any(provider == "CUDAExecutionProvider" and "Conv" in op for provider, op in devices):
            raise RuntimeError("The GRACE profile did not show convolution on CUDA")
        return {f"{provider}:{op}": count for (provider, op), count in devices.items()}

    def logit(self, data):
        with Image.open(io.BytesIO(data)) as image:
            rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
        h, w = rgb.shape[:2]
        scale = min(1, 640 / max(w, h))
        size = max(1, round(w * scale)), max(1, round(h * scale))
        small = cv2.resize(rgb, size) if scale < 1 else rgb
        self.detector.setInputSize(size)
        _, faces = self.detector.detect(cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
        if faces is None:
            return None
        face = max(faces, key=lambda item: item[2] * item[3])
        x, y, w, h = face[:4] / scale
        left, right = sorted(face[4:8].reshape(2, 2), key=lambda pt: pt[0])
        angle = float(np.degrees(np.arctan2(right[1] - left[1], right[0] - left[0])))
        center = (float(x + w / 2), float(y + h / 2))
        matrix = cv2.getRotationMatrix2D(center, angle, 224 / (max(w, h) * 1.02))
        matrix[:, 2] += [112 - center[0], 112 - center[1]]
        crop = cv2.warpAffine(rgb, matrix, (224, 224), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)
        tensor = np.ascontiguousarray((crop.astype(np.float32) / np.float32(255)).transpose(2, 0, 1)[None])
        return self.session.run(["logit"], {self.session.get_inputs()[0].name: tensor})[0].item() / TEMPERATURE
