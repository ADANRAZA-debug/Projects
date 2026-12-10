"""Reproduce the GRACE face-swap evaluation on CPU or NVIDIA CUDA."""
import argparse
import hashlib
import io
import json
import math
import statistics
import subprocess
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote

import cv2
import numpy as np
import torch
from PIL import Image, ImageOps

from forensic_engine.face_swap import verified_file, YUNET_REVISION, YUNET_SHA256


ROOT = Path(__file__).resolve().parent
MODEL = "grace-cap/grace-deepfake-models"
REVISION = "54d2f8c149915e9da6d800adb6ec961e290254f0"
ONNX_SHA256 = "f5b842d058de713f6ed97b21e9e98ce12751b0c3c5808a01dd31b01f7c5b5075"
TEMPERATURE = 1.3914392618007796
THRESHOLD = 68.83637020364404
DATASETS = {
    "fresh_photos": ("Sowaiba01/Deepfake", "d8b189507fc026b3e0c794a06c318cb13d0c8743"),
    "rtfs": ("kontur-ai/rtfs-10k", "83063ae33220e8da968587d4365bd986c7005835"),
}
GRID, BLOCK = (14, 14), (16, 16)


def load_image(entry, cache):
    dataset, revision = DATASETS[entry["dataset"]]
    path = cache / entry["dataset"] / Path(entry["source"]).name
    url = f"https://huggingface.co/datasets/{dataset}/resolve/{revision}/{quote(entry['source'])}"
    verified_file(path, url, entry["source_sha256"])
    if path.suffix == ".mp4":
        capture = cv2.VideoCapture(str(path))
        try:
            capture.set(cv2.CAP_PROP_POS_FRAMES, round(capture.get(cv2.CAP_PROP_FPS)))
            ok, frame = capture.read()
            if not ok:
                raise ValueError(f"Could not read the one-second frame from {path.name}")
        finally:
            capture.release()
        pixels = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    else:
        with Image.open(io.BytesIO(path.read_bytes())) as image:
            pixels = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    if hashlib.sha256(pixels.tobytes()).hexdigest() != entry["rgb_sha256"]:
        raise ValueError(f"Decoded pixel digest differs for {entry['file']}. Use the documented OpenCV and Pillow versions.")
    return pixels


def crop_face(pixels, detector):
    height, width = pixels.shape[:2]
    scale = min(1, 640 / max(width, height))
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    reduced = cv2.resize(pixels, size) if scale < 1 else pixels
    detector.setInputSize(size)
    _, faces = detector.detect(cv2.cvtColor(reduced, cv2.COLOR_RGB2BGR))
    if faces is None:
        return None
    face = max(faces, key=lambda region: region[2] * region[3])
    x, y, width, height = face[:4] / scale
    left_eye, right_eye = sorted(face[4:8].reshape(2, 2), key=lambda point: point[0])
    angle = math.degrees(math.atan2(right_eye[1] - left_eye[1], right_eye[0] - left_eye[0]))
    center = (x + width / 2, y + height / 2)
    matrix = cv2.getRotationMatrix2D(center, angle, 224 / (max(width, height) * 1.02))
    matrix[:, 2] += [112 - center[0], 112 - center[1]]
    return cv2.warpAffine(pixels, matrix, (224, 224), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)


def cpu_input(crop):
    return np.ascontiguousarray((crop.astype(np.float32) / np.float32(255)).transpose(2, 0, 1)[None])


def score_percent(logit):
    return 100 * float(torch.sigmoid(torch.tensor(logit / TEMPERATURE, dtype=torch.float64)))


class CudaScorer:
    def __init__(self, path):
        import onnxruntime as ort
        from numba import cuda

        if not torch.cuda.is_available() or "CUDAExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("An NVIDIA CUDA runtime and onnxruntime-gpu are required.")
        ort.preload_dlls()
        options = ort.SessionOptions()
        options.enable_profiling = True
        self.session = ort.InferenceSession(str(path), sess_options=options, providers=["CUDAExecutionProvider"])
        if self.session.get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("ONNX Runtime could not initialize its CUDA provider.")
        self.cuda = cuda
        self.stream = torch.cuda.Stream()
        self.numba_stream = cuda.external_stream(self.stream.cuda_stream)

        @cuda.jit
        def normalize(rgb, chw):
            x, y = cuda.grid(2)
            if x < 224 and y < 224:
                for channel in range(3):
                    chw[0, channel, y, x] = np.float32(rgb[y, x, channel]) / np.float32(255)

        self.normalize = normalize

    def run(self, crop, verify_pixels=False):
        start = time.perf_counter()
        pinned = torch.from_numpy(crop.copy()).pin_memory()
        with torch.cuda.stream(self.stream):
            transfer_started = time.perf_counter()
            rgb = pinned.to("cuda", non_blocking=True)
            chw = torch.empty((1, 3, 224, 224), device="cuda", dtype=torch.float32)
            self.stream.synchronize()
            normalize_started = time.perf_counter()
            self.normalize[GRID, BLOCK, self.numba_stream](
                self.cuda.as_cuda_array(rgb, sync=False), self.cuda.as_cuda_array(chw, sync=False)
            )
            self.stream.synchronize()
        binding = self.session.io_binding()
        binding.bind_input(self.session.get_inputs()[0].name, "cuda", 0, np.float32, tuple(chw.shape), chw.data_ptr())
        binding.bind_output("logit", "cuda", 0)
        inference_started = time.perf_counter()
        self.session.run_with_iobinding(binding)
        binding.synchronize_outputs()
        copy_started = time.perf_counter()
        result = binding.copy_outputs_to_cpu()[0].item()
        elapsed = time.perf_counter()
        timings = {
            "host_pin_ms": 1000 * (transfer_started - start),
            "h2d_ms": 1000 * (normalize_started - transfer_started),
            "kernel_and_binding_ms": 1000 * (inference_started - normalize_started),
            "inference_ms": 1000 * (copy_started - inference_started),
            "d2h_ms": 1000 * (elapsed - copy_started),
            "total_ms": 1000 * (elapsed - start),
        }
        pixel_check = None
        if verify_pixels:
            error = np.abs(chw.cpu().numpy() - cpu_input(crop))
            pixel_check = {"positions": 224 ** 2, "rgb_values": int(error.size),
                           "above_1e-6": int((error > 1e-6).sum()), "max_error": float(error.max())}
        return result, timings, pixel_check


def benchmark(cache, device, output):
    import onnxruntime as ort

    url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/v2_full_ffpp/grace_student.onnx"
    model = verified_file(cache / "grace_student.onnx", url, ONNX_SHA256)
    yunet_url = (f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{YUNET_REVISION}"
                 "/models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
    yunet = verified_file(cache / "yunet.onnx", yunet_url, YUNET_SHA256)
    detector = cv2.FaceDetectorYN.create(str(yunet), "", (320, 320), .75, .3, 5000)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    cpu = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    cuda = CudaScorer(model) if device == "cuda" else None
    report = {"model": MODEL, "revision": REVISION, "weights_sha256": ONNX_SHA256, "device": device,
              "temperature": TEMPERATURE, "threshold_percent": THRESHOLD,
              "onnxruntime": ort.__version__, "opencv": cv2.__version__, "rows": []}
    if cuda:
        report.update(gpu=torch.cuda.get_device_name(0), torch_cuda=torch.version.cuda,
                      providers=cuda.session.get_providers(), grid=GRID, block=BLOCK,
                      nvidia_smi=subprocess.check_output(["nvidia-smi"], text=True))
        print(report["nvidia_smi"], flush=True)
        blank = np.zeros((224, 224, 3), dtype=np.uint8)
        cuda.run(blank)
        cpu.run(["logit"], {cpu.get_inputs()[0].name: cpu_input(blank)})
    entries = json.loads((ROOT / "grace_fresh_selection.json").read_text(encoding="utf-8"))
    for entry in entries:
        crop = crop_face(load_image(entry, cache), detector)
        row = {**entry, "score_percent": None, "decision": "unsupported"}
        if crop is not None:
            start = time.perf_counter()
            tensor = cpu_input(crop)
            cpu_logit = cpu.run(["logit"], {cpu.get_inputs()[0].name: tensor})[0].item()
            score = score_percent(cpu_logit)
            if cuda:
                row["cpu_total_ms"] = (time.perf_counter() - start) * 1000
                runs = [cuda.run(crop, verify_pixels=index == 0 and "pixel_check" not in report) for index in range(3)]
                score = score_percent(statistics.median(run[0] for run in runs))
                row["cuda_ms"] = {key: statistics.median(run[1][key] for run in runs) for key in runs[0][1]}
                row["cpu_cuda_delta_pp"] = abs(score - score_percent(cpu_logit))
                if runs[0][2] is not None:
                    report["pixel_check"] = runs[0][2]
            flagged = score >= THRESHOLD
            row["score_percent"] = round(score, 2)
            row["decision"] = {(True, True): "TP", (True, False): "FN",
                               (False, True): "FP", (False, False): "TN"}[entry["is_swap"], flagged]
        print(entry["dataset"], entry["file"], row["score_percent"], row["decision"], flush=True)
        report["rows"].append(row)
    report["summary"] = {group: dict(Counter(row["decision"] for row in report["rows"] if row["dataset"] == group))
                         for group in DATASETS}
    if cuda:
        profile = Path(cuda.session.end_profiling())
        events = json.loads(profile.read_text(encoding="utf-8"))
        cuda_ops = Counter(event["args"]["op_name"] for event in events if event.get("cat") == "Node"
                           and event.get("args", {}).get("provider") == "CUDAExecutionProvider"
                           and "op_name" in event["args"])
        if not any("Conv" in operation for operation in cuda_ops):
            raise RuntimeError("The ONNX profile did not record GRACE convolutions on CUDA.")
        report["profiled_cuda_operations"] = dict(cuda_ops)
        profile.unlink()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--cache", type=Path, default=Path("artifacts/grace_cache"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/grace_comparison.json"))
    args = parser.parse_args()
    benchmark(args.cache, args.device, args.output)


if __name__ == "__main__":
    main()
