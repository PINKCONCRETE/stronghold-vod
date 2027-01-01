"""One isolated, device-free ArkHarness run. Only the parent process has the answer key."""
import time

START = time.perf_counter()

import json
import os
import sys
from pathlib import Path

import numpy as np
import psutil
import yaml
from PIL import Image


def load_image(path):
    if path.suffix.lower() in {".bgr", ".pc", ".phone"}:
        return np.fromfile(path, np.uint8).reshape(720, 1280, 3)
    with Image.open(path) as image:
        if image.size != (1280, 720):
            raise ValueError(f"Expected a calibrated 1280x720 frame, got {image.size}")
        return np.asarray(image.convert("RGB"))[:, :, ::-1].copy()


def recognize(reader, api, frame, game, request):
    # The shop entry gets no hints about the level, kind or number of offers.
    if "level" not in request:
        shop = dict.fromkeys(api.SHOP_FIELDS)
        reader.read_shop(frame, shop, game, set())
        level = shop.get("level")
        slots = shop.get("slots")
        phase = shop.get("rewardPhase")
        positions = reader.shop_positions(game, level) if slots else []
    else:
        level, count = request["level"], request["count"]
        positions = reader.shop_positions(game, level, image=frame.image)
        phase = request["reward"]
        slots = None
        if positions:
            if not phase:
                slots = reader.read_shop_row(frame, game, level, False)
            else:
                slots = [None] * len(positions)
                frame.shop_evidence = {}
                for p in positions[-count:]:
                    slots[p["engineIndex"]] = reader.read_shop_slot(
                        frame, p, reward_phase=True, positions=positions)

    cards = []
    choices = []
    if slots and positions:
        choices = [i for i, _ in api.shop_reward_choices(slots, reward_phase=phase is True)]
        if "level" not in request and bool(choices) != bool(shop.get("rewardOffer")):
            raise ValueError("Reader and reward choices disagree")
        evidence = getattr(frame, "shop_evidence", {}) or {}
        for p in positions:
            i = p["engineIndex"]
            card = slots[i] or {}
            row = reader.shop_catalog.get(card.get("kind"), {}).get(card.get("id")) or {}
            raw = evidence.get(str(i), {})
            cards.append(dict(index=i, name=row.get("name"), source=raw.get("source"),
                              template=raw.get("template"), reason=raw.get("reason"),
                              chosen=i in choices))
    return dict(cards=cards, phase=phase, level=level)


def main():
    job = json.load(sys.stdin)
    root = Path(job["root"]).resolve()
    scratch = Path(job["scratch"]).resolve()
    os.chdir(root)
    sys.path.insert(0, str(root))
    # A temporary copy of the project's sample profile selects only the HUD calibration.
    config = yaml.safe_load((root / "config_example.yaml").read_text(encoding="utf-8-sig"))
    config["device"].update(controller="win32" if job["device"] == "pc" else "adb", ocr_provider="cpu")
    profile = scratch / "offline.yaml"
    profile.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf8")
    os.environ["ARK_HARNESS_CONFIG"] = str(profile)

    from tools import replay_vision as replay
    from harness import paths
    from harness.screen import read as api
    from harness.screen.device.hud import PC

    if Path(paths.ROOT).resolve() != root or PC != (job["device"] == "pc"):
        raise RuntimeError("Loaded the wrong ArkHarness or device profile")
    reader = replay.Reader(replay.GAME_DATA, replay.load_slots())
    reader.save_board_samples = False
    reader.mode_id_hint = job["mode"]
    game = reader.mode_records[job["mode"]]
    bank = getattr(reader, "reward_templates", None)
    active = bool(bank and bank.banks and bank.roi)
    if job["index"] is not None and active != job["index"]:
        raise RuntimeError("Reward template index missing, invalid or active on the wrong side")
    requests = job["requests"]
    process = psutil.Process()

    class Measure(replay.CustomRecognition):
        def __init__(self):
            super().__init__()
            self.result = None
            self.error = None

        def analyze(self, context, argv):
            try:
                warmup = [requests[i % len(requests)] for i in (0, 1, -1, 2)]
                records = []
                for i, request in enumerate(warmup + requests):
                    if i == len(warmup):
                        wall, cpu = time.perf_counter(), time.process_time()
                    image = load_image(Path(request["image"]))
                    start = time.perf_counter()
                    row = recognize(reader, api, replay.Frame(context, image), game, request)
                    end = time.perf_counter()
                    if i == 0:
                        cold = (end - START) * 1000
                    if i >= len(warmup):
                        row["ms"] = round((end - start) * 1000, 5)
                        records.append(row)
                cores = (time.process_time() - cpu) / (time.perf_counter() - wall)
                memory = process.memory_info()
                if sys.platform == "win32":
                    peak = memory.peak_wset
                else:
                    import resource
                    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    if sys.platform != "darwin":
                        peak *= 1024
                self.result = dict(records=records, peak_mib=round(peak / 2**20, 2),
                                   cold_ms=round(cold, 3), cpu_cores=round(cores, 3), index=active)
            except Exception as exc:
                self.error = exc
            return (0, 0, 1, 1)

    controller = replay.OfflineController(load_image(Path(requests[0]["image"])))
    controller.set_screenshot_use_raw_size(True)
    controller.post_connection().wait()
    probe = Measure()
    tasker = replay.session(controller=controller, log_dir=scratch / "maa").tasker
    with replay.task_recognition(tasker, "ArkReadScreen", probe):
        job_result = replay.run(tasker, "ReadScreen")
    if probe.error:
        raise probe.error
    if not probe.result or not job_result.finished("Screen.Read"):
        raise RuntimeError("Offline ReadScreen did not finish")
    # Transient predictions never enter the portable result files.
    (scratch / "readings.json").write_text(json.dumps(probe.result), encoding="utf8")


if __name__ == "__main__":
    main()
