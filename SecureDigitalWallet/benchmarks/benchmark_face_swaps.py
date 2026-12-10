"""Evaluate the wallet's pinned classifier on fixed pairs of genuine and face-swapped photos."""

import argparse
import hashlib
import io
import json
from html import escape
from pathlib import Path
from urllib.request import urlopen

import numpy as np
from PIL import Image


DATASET = "Sowaiba01/Deepfake"
DATASET_REVISION = "d8b189507fc026b3e0c794a06c318cb13d0c8743"
MODEL = "dima806/deepfake_vs_real_image_detection"
MODEL_REVISION = "29e4cf9efc543845610045f6ba7e88e5cf9d9301"
MODEL_WEIGHTS_SHA256 = "b38e7d3de2be44b224cb4cffe881a0c4b75f7283c5d4a2017fbadd58bd41fdef"
SAMPLE_IDS = (0, 500, 1000, 1500, 2000, 2500, 3000, 3500)
THRESHOLD_PERCENT = 50.0
ROOT = Path(__file__).resolve().parents[1]
OUTCOMES = {
    (True, True): ("TP", "Detected face swap"),
    (True, False): ("FN", "Missed face swap"),
    (False, False): ("TN", "Genuine passed"),
    (False, True): ("FP", "False alarm on genuine photo"),
}


def evaluate(score_pixels, cache, device, html_path=None):
    """Apply a probability-returning wallet scorer and print each verdict as it arrives."""
    cache.mkdir(parents=True, exist_ok=True)
    rows = []
    counts = {"TP": 0, "FN": 0, "TN": 0, "FP": 0}
    if html_path is not None:
        write_html(html_path, device, rows, counts)
    for pair in SAMPLE_IDS:
        for folder, is_swap in (("real", False), ("fake", True)):
            filename = f"{folder}_{pair:05d}.jpg"
            path = cache / filename
            if not path.exists():
                url = f"https://huggingface.co/datasets/{DATASET}/resolve/{DATASET_REVISION}/{folder}/{filename}"
                with urlopen(url, timeout=60) as response:
                    payload = response.read()
                with Image.open(io.BytesIO(payload)) as image:
                    image.verify()
                path.write_bytes(payload)
            payload = path.read_bytes()
            with Image.open(io.BytesIO(payload)) as image:
                pixels = np.asarray(image.convert("RGB").resize((224, 224), Image.Resampling.BILINEAR))
            score = round(100 * score_pixels(pixels), 2)
            flagged = score >= THRESHOLD_PERCENT
            outcome, description = OUTCOMES[is_swap, flagged]
            counts[outcome] += 1
            rows.append({
                "pair": pair, "file": filename, "truth": "face swap" if is_swap else "genuine",
                "sha256": hashlib.sha256(payload).hexdigest(), "fake_score_percent": score,
                "flagged": flagged, "outcome": outcome, "description": description,
            })
            print(f"{filename:15}  {rows[-1]['truth']:10}  {score:6.2f}%  {description}", flush=True)
            if html_path is not None:
                write_html(html_path, device, rows, counts)
    return {
        "dataset": DATASET, "dataset_revision": DATASET_REVISION, "sample_ids": SAMPLE_IDS,
        "model": MODEL, "model_revision": MODEL_REVISION, "model_weights_sha256": MODEL_WEIGHTS_SHA256,
        "device": device,
        "threshold_percent": THRESHOLD_PERCENT, "counts": counts, "rows": rows,
    }


def write_html(path, device, rows, counts):
    expected = 2 * len(SAMPLE_IDS)
    refresh = '<meta http-equiv="refresh" content="2">' if len(rows) < expected else ""
    dataset_tree = f"https://huggingface.co/datasets/{DATASET}/blob/{DATASET_REVISION}"
    body = []
    for row in rows:
        filename = row["file"]
        source_link = f"{dataset_tree}/{filename.split('_', 1)[0]}/{filename}"
        body.append(
            f'<tr><td><a href="{source_link}">{filename}</a></td><td>{row["truth"]}</td>'
            f'<td>{row["fake_score_percent"]:.2f}%</td><td class="{row["outcome"]}">{row["description"]}</td></tr>'
        )
    document = f"""<!doctype html>
<html lang="en"><meta charset="utf-8">{refresh}
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SecureDigitalWallet face-swap test</title>
<style>
body {{ font: 16px system-ui, sans-serif; color: #17283d; background: #f4f6f9; margin: 2rem auto; max-width: 52rem; padding: 0 1rem }}
table {{ border-collapse: collapse; background: white; width: 100% }}
th, td {{ padding: .55rem .7rem; text-align: left; border-bottom: 1px solid #d6dfe8 }}
th {{ background: #e6edf5 }}
.FN, .FP {{ color: #983820; font-weight: 650 }}
</style>
<h1>SecureDigitalWallet face-swap test</h1>
<p>{len(rows)} of {expected} images scored · {escape(device)} · {THRESHOLD_PERCENT:g}% cutoff</p>
<p>{counts['TP']} detected · {counts['FN']} missed · {counts['TN']} genuine passed · {counts['FP']} false alarms</p>
<table><thead><tr><th>File</th><th>Dataset label</th><th>Fake score</th><th>Result</th></tr></thead>
<tbody>{''.join(body)}</tbody></table>
<p><a href="https://huggingface.co/datasets/{DATASET}/tree/{DATASET_REVISION}">Source pairs</a> ·
<a href="https://huggingface.co/{MODEL}/tree/{MODEL_REVISION}">Pinned wallet model</a></p></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(document, encoding="utf-8")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, help="Local copy of the pinned model weights")
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks/face_swap_results.json")
    parser.add_argument("--cache", type=Path, default=ROOT / "artifacts/face_swap_samples" / DATASET_REVISION)
    parser.add_argument("--html", type=Path, help="Optional auto-refreshing report during the run")
    args = parser.parse_args()
    if args.model_dir:
        with (args.model_dir / "model.safetensors").open("rb") as weights:
            if hashlib.file_digest(weights, "sha256").hexdigest() != MODEL_WEIGHTS_SHA256:
                parser.error("The local weights do not match the pinned wallet model.")

    import torch
    from transformers import AutoModelForImageClassification

    torch.set_num_threads(3)
    model = AutoModelForImageClassification.from_pretrained(
        args.model_dir or MODEL, revision=MODEL_REVISION, use_safetensors=True
    ).eval()
    fake_index = next(int(key) for key, label in model.config.id2label.items() if "fake" in label.lower())

    @torch.inference_mode()
    def cpu_score(pixels):
        chw = (pixels.astype(np.float32).transpose(2, 0, 1) / np.float32(255) - np.float32(.5)) / np.float32(.5)
        return model(pixel_values=torch.from_numpy(chw[None])).logits.softmax(-1)[0][fake_index].item()

    result = evaluate(cpu_score, args.cache, f"CPU, PyTorch {torch.__version__}", args.html)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(result["counts"], flush=True)


if __name__ == "__main__":
    main()
