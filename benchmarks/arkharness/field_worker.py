"""CPU replay of a single, externally localized operator. Labels stay in the parent process."""
import time

START = time.perf_counter()

import importlib.util
import json
import os
import sys
from pathlib import Path

import numpy as np
import psutil

from worker import load_image, peak_mib


def infer(model, field, image, point):
    crop = model._crop(image[:, :, ::-1], point["x"], point["y"], point["scale"])
    probs, _, tiers = model._logits([crop])
    tier, gold, certainty = model._tiers([crop], probs, tiers)[0]
    empty = float(probs[0, 0])
    row = dict(occupied=empty < .5, p_empty=round(empty, 4))
    if row["occupied"]:
        p = probs[0, 1:]
        norm = p / p.sum()
        order = np.argsort(-p)[:3]
        top = [(model.vocab[int(i) + 1], round(float(norm[i]), 4)) for i in order]
        score = float(norm[order[0]])
        row.update(**model._name(top[0][0], score), top=top, confidence=round(score, 4),
                   tier=tier, gold=gold, tier_confidence=round(float(certainty), 4))
        if point["region"] == "bench":
            row["slot"] = 0
        # No other tiles in this experiment. Never credit a summon as an operator.
        row = model._check_substitute(row)
        if getattr(model, "identity_review", None):
            model.identity_review(row, crop, p)
    stable = (1 - empty >= field.FIELD_CONFIDENCE
              and row.get("tier_confidence", 0) >= field.FIELD_CONFIDENCE)
    return dict(name=row.get("operator") if field.confident_identity(row) else None,
                gold=bool(gold) if stable else None, tier=int(tier) if stable else None,
                verified=bool(row.get("templateIdentity")))


def main():
    job = json.load(sys.stdin)
    root = Path(job["root"]).resolve()
    os.chdir(root)
    sys.path.insert(0, str(root))
    os.environ["ARK_HARNESS_CONFIG"] = str(root / "config_example.yaml")
    from harness.screen.board import field

    location = root / "integrations/field-recognition"
    spec = importlib.util.spec_from_file_location("field_infer", location / "field_infer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    model = module.FieldRecognizer(str(location / "field_model.onnx"), field.field_geometry(), threads=2)
    if model._gold is None:
        raise RuntimeError("Install the matching field_gold.onnx")
    if hasattr(model, "identity_review"):
        model.identity_review = field.load_poses(model, field.IDENTITY_CONFIDENCE, field.FIELD_CONFIDENCE)
    if bool(getattr(model, "identity_review", None)) != job["artwork"]:
        raise RuntimeError("Check the checkout and its local pose index")
    records = []
    points = job["requests"]
    process = psutil.Process()
    for i, row in enumerate(points[:4] + points):
        image = load_image(Path(row["image"]))
        if i == min(4, len(points)):
            wall, cpu = time.perf_counter(), time.process_time()
        before = time.perf_counter()
        pred = infer(model, field, image, row)
        end = time.perf_counter()
        if i == 0:
            cold = (end - START) * 1000
        if i >= min(4, len(points)):
            records.append(dict(**pred, ms=round((end - before) * 1000, 5)))
    cores = (time.process_time() - cpu) / (time.perf_counter() - wall)
    print(json.dumps(dict(records=records, cold_ms=round(cold, 3), cpu_cores=round(cores, 3),
                          peak_mib=peak_mib(process))))


if __name__ == "__main__":
    main()
