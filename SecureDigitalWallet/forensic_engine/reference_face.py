"""SFace pair comparison. Face vectors remain in the inference process."""

import io
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from forensic_engine.detector_spec import REFERENCE_REVISION
from forensic_engine.face_swap import YUNET_REVISION, YUNET_SHA256, verified_file


WEIGHTS_SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
GRID, BLOCK = (7, 7), (16, 16)


def load_models(cache):
    zoo = "https://media.githubusercontent.com/media/opencv/opencv_zoo"
    sface = verified_file(cache / "sface.onnx", f"{zoo}/{REFERENCE_REVISION}/models/face_recognition_sface/"
                         "face_recognition_sface_2021dec.onnx", WEIGHTS_SHA256)
    yunet = verified_file(cache / "yunet.onnx", f"{zoo}/{YUNET_REVISION}/models/face_detection_yunet/"
                         "face_detection_yunet_2023mar.onnx", YUNET_SHA256)
    detector = cv2.FaceDetectorYN.create(str(yunet), "", (320, 320), .75, .3, 5000)
    return sface, detector, cv2.FaceRecognizerSF.create(str(sface), "")


def read_rgb(payload):
    with Image.open(io.BytesIO(payload)) as image:
        return np.asarray(ImageOps.exif_transpose(image).convert("RGB"))


def align_face(pixels, detector, recognizer):
    height, width = pixels.shape[:2]
    scale = min(1, 640 / max(width, height))
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    reduced = cv2.resize(pixels, size) if scale < 1 else pixels
    detector.setInputSize(size)
    _, faces = detector.detect(cv2.cvtColor(reduced, cv2.COLOR_RGB2BGR))
    if faces is None:
        return None
    face = max(faces, key=lambda region: region[2] * region[3]).copy()
    face[:14] /= scale
    return recognizer.alignCrop(cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR), face)


def cosine(first, second, recognizer):
    return float(np.clip(recognizer.match(first, second, cv2.FaceRecognizerSF_FR_COSINE), -1, 1))


class CudaReference:
    def __init__(self, model):
        import onnxruntime as ort
        import torch
        from numba import cuda

        if not torch.cuda.is_available() or "CUDAExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("Select an NVIDIA CUDA runtime and install onnxruntime-gpu.")
        ort.preload_dlls()
        options = ort.SessionOptions()
        options.enable_profiling = True
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(model), sess_options=options, providers=["CUDAExecutionProvider"])
        if self.session.get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("SFace could not initialize the CUDA provider.")
        self.torch, self.cuda = torch, cuda
        self.stream = torch.cuda.Stream()
        self.numba_stream = cuda.external_stream(self.stream.cuda_stream)

        @cuda.jit
        def reorder(bgr, rgb):
            x, y = cuda.grid(2)
            if x < 112 and y < 112:
                for channel in range(3):
                    rgb[0, channel, y, x] = bgr[y, x, 2 - channel]

        self.reorder = reorder

    def vector(self, crop, verify=False):
        torch = self.torch
        pinned = torch.from_numpy(np.ascontiguousarray(crop)).pin_memory()
        with torch.cuda.stream(self.stream):
            bgr = pinned.to("cuda", non_blocking=True)
            rgb = torch.empty((1, 3, 112, 112), device="cuda", dtype=torch.float32)
            self.reorder[GRID, BLOCK, self.numba_stream](
                self.cuda.as_cuda_array(bgr, sync=False), self.cuda.as_cuda_array(rgb, sync=False)
            )
            self.stream.synchronize()
        binding = self.session.io_binding()
        binding.bind_input(self.session.get_inputs()[0].name, "cuda", 0, np.float32, tuple(rgb.shape), rgb.data_ptr())
        binding.bind_output(self.session.get_outputs()[0].name, "cuda", 0)
        self.session.run_with_iobinding(binding)
        binding.synchronize_outputs()
        result = binding.copy_outputs_to_cpu()[0]
        proof = None
        if verify:
            cpu = cv2.dnn.blobFromImage(crop, 1, (112, 112), swapRB=True)
            proof = {"positions": 112 ** 2, "rgb_values": int(cpu.size),
                     "pixel_mismatches": int(np.count_nonzero(cpu != rgb.cpu().numpy()))}
        return result, proof

    def verify_profile(self):
        profile = Path(self.session.end_profiling())
        events = json.loads(profile.read_text(encoding="utf-8"))
        operations = sorted({event["args"]["op_name"] for event in events if event.get("cat") == "Node"
                             and event.get("args", {}).get("provider") == "CUDAExecutionProvider"
                             and "op_name" in event["args"]})
        profile.unlink()
        if not any("Conv" in operation for operation in operations):
            raise RuntimeError("No SFace convolution was recorded on CUDA.")
        return operations
