"""Optional outcome checks. Read final portraits without feeding the opening scan."""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path

import cv2
import numpy as np

from .board_flags import snapshots
from .board_frames import sparse
from .board_scan import bounded_jobs, write_frame
from .io import field_id, jsonl, records
from .scan import check_jobs, video


# Rectangles are in the same registered 720p view as the board sensor.
AREAS = {"finish": (674, 331, 810, 369, 16),
         "complete": (194, 223, 383, 278, 20),
         "total": (98, 314, 185, 378, 15),
         "next": (1026, 650, 1142, 690, 25)}


class EndCues:
    def __init__(self, path):
        self.templates = {}
        self.back = None
        emblems = Path(path).with_name("emblems.npz")
        if emblems.is_file():
            with np.load(emblems, allow_pickle=False) as z:
                back = z.get("back")
                if (not isinstance(back, np.ndarray) or back.dtype != np.uint8
                        or back.shape != (46, 50, 3) or not np.ptp(back)):
                    raise ValueError("Invalid spectator return control")
                self.back = back
        with np.load(path, allow_pickle=False) as z:
            for name, (x, y, right, bottom, _) in AREAS.items():
                ref = z.get(name)
                if (not isinstance(ref, np.ndarray) or ref.dtype != np.uint8
                        or ref.shape != (bottom-y, right-x) or not np.ptp(ref)):
                    raise ValueError(f"Invalid grayscale outcome template: {name}")
                self.templates[name] = ref
            if "total14" in z:
                alt = z["total14"]
                if alt.shape != self.templates["total"].shape or alt.dtype != np.uint8 or not np.ptp(alt):
                    raise ValueError("Invalid grayscale outcome template: total14")
                self.templates["total14"] = alt

    def score(self, image, name):
        x, y, right, bottom, pad = AREAS["total" if name == "total14" else name]
        gray = cv2.cvtColor(image[y-pad:bottom+pad, x-pad:right+pad], cv2.COLOR_BGR2GRAY)
        score = cv2.matchTemplate(gray, self.templates[name], cv2.TM_CCOEFF_NORMED)
        return float(score.max())

    def hit(self, image, name):
        return self.score(image, name) >= .85

    def cleared(self, image):
        score15 = self.score(image, "total")
        score14 = self.score(image, "total14") if "total14" in self.templates else 0.
        if max(score14, score15) < .85 or abs(score14-score15) < .10:
            return None
        return 15 if score15 > score14 else 14

    def spectator_finish(self, image):
        """Inverted text on an orange spectator banner is a separate event."""
        if self.back is None:
            return None
        x, y, right, bottom, pad = AREAS["finish"]
        roi = image[y-pad:bottom+pad, x-pad:right+pad]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        scores = cv2.matchTemplate(gray, self.templates["finish"], cv2.TM_CCOEFF_NORMED)
        value, _, (u, v), _ = cv2.minMaxLoc(scores)
        if value > -.85:
            return None
        patch = roi[v:v+bottom-y, u:u+right-x]
        b, g, r = cv2.split(patch.astype(np.int16))
        if ((r > 160) & (r-g > 55) & (g-b > 12)).mean() < .40:
            return None
        score = cv2.matchTemplate(image[162:454, 70:151], self.back, cv2.TM_CCOEFF_NORMED).max()
        if score < .90:
            return None
        return dict(offset=[u-pad, v-pad], score=round(-value, 4), back=round(float(score), 4))


def observe_spectator(frames, cues, evidence):
    """Pass frames through unchanged. Never let an inverted marker open cards."""
    previous = None
    for t, im in frames:
        if not evidence:
            fit = cues.spectator_finish(im)
            if fit and previous and .15 <= t-previous[0] <= .65:
                delta = [abs(a-b) for a, b in zip(fit["offset"], previous[2]["offset"])]
                if max(delta) <= 2:
                    evidence.update(t=round(previous[0], 3), confirmed=round(t, 3),
                                    frame=previous[1], matches=[previous[2], fit])
            previous = (t, im, fit) if fit else None
        yield t, im


def collect(frames, cues, last_round):
    """Two repeated end prompts, then a continuous sequence of final cards.

    A win banner, teammate's fight or another round is never a source of
    identities. Stop at the first confirmed card screen even if it disappears.
    """
    last = finish = cleared = None
    cards = []
    for now, im in frames:
        if finish is None:
            if not cues.hit(im, "finish"):
                last = None
                continue
            if last is not None and .15 <= now-last[0] <= .65:
                finish = last
                if not last_round:
                    break
            last = (now, im)
            continue
        if now-finish[0] > 60:
            break
        total = cues.cleared(im) if cues.hit(im, "complete") and cues.hit(im, "next") else None
        if total is None:
            if len(cards) >= 3:
                break
            cards.clear()
            continue
        if cards and (total != cleared or not .15 <= now-cards[-1][0] <= .65):
            if len(cards) >= 3:
                break
            cards.clear()
        cleared = total
        cards.append((now, im))
        if len(cards) >= 16:
            break
    return finish, cards if len(cards) >= 3 else []


def clean_index(cards):
    """Pick an actual observation near the temporal median, never a composite."""
    zone = [im[105:409, 751:1209] for _, im in cards]
    median = np.median(np.stack(zone), axis=0).astype(np.uint8)

    def distance(index):
        diff = cv2.absdiff(zone[index], median)
        return (diff.max(2) > 40).mean(), diff.mean()

    return min(range(len(cards)), key=distance)


def roster(snapshot, slots):
    """Multiset comparison only. No coordinates or directions come from cards."""
    if not slots or snapshot.get("opening_warning"):
        return None
    opening = Counter(c["name"] for c in snapshot["cells"]
                      if c["kind"] == "operator" and c["name"])
    named = Counter(c["name"] for c in slots if not c["empty"] and c["name"])
    unclear = sum(not c["empty"] and not c["name"] for c in slots)
    return dict(opening=sum(opening.values()), cards=sum(named.values()), unreadable=unclear,
                same=sum((opening & named).values()), only_opening=list((opening-named).elements()),
                only_cards=list((named-opening).elements()),
                equal=bool(named and opening == named and not unclear))


def observe(cap, job, raw, snapshot, cues, reader, out):
    item = dict(game=job["game"], round=job["round"], source=job["source"],
                board_key=raw["key"], finish=None, cards=None, comparison=None)
    if raw["t"] is None or raw["origin"] == "unconfirmed":
        return dict(item, status="missing_anchor")
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Video FPS unavailable")
    first = float(raw["t"])
    limit = min(first+180, cap.get(cv2.CAP_PROP_FRAME_COUNT)/fps, job.get("until", math.inf))
    if not math.isfinite(first) or not job["start"] <= first < limit:
        raise ValueError("Battle anchor outside the recording or round")
    steps = range(0, math.ceil((limit-first)*1000), 400)
    frames = ((t, im) for _, t, im in sparse(cap, first, steps, job["start"], limit))
    spectator = {}
    finish, cards = collect(observe_spectator(frames, cues, spectator), cues, job["round"] == 15)
    if not finish and not spectator:
        return dict(item, status="no_finish")
    # The output name is derived from validated integer game/round numbers.
    prefix = f"g{job['game']:03d}-r{job['round']:02d}"
    path = out/"end"
    path.mkdir(parents=True, exist_ok=True)
    if spectator:
        write_frame(path/(prefix+"-spectator.jpg"), spectator.pop("frame"))
        item["spectator_finish"] = dict(spectator, image="end/"+prefix+"-spectator.jpg")
    if not finish:
        return dict(item, status="spectator_end")
    write_frame(path/(prefix+"-finish.jpg"), finish[1])
    item["finish"] = dict(t=round(finish[0], 3), image="end/"+prefix+"-finish.jpg")
    if not cards:
        return dict(item, status="end_only" if job["round"] == 14 else "no_cards")
    # Avoid the entrance and exit animations when the result lingers.
    edge = 1 if len(cards) >= 6 else 0
    left, right = edge, len(cards)-edge-1
    middle = left+1+clean_index(cards[left+1:right])
    indices = [left, middle, right]
    slots = reader.read([cards[i][1] for i in indices])
    write_frame(path/(prefix+"-cards.jpg"), cards[middle][1][88:422, 740:1216])
    item["cards"] = dict(t=round(cards[middle][0], 3), image="end/"+prefix+"-cards.jpg",
                         cleared=cues.cleared(cards[middle][1]),
                         times=[round(cards[i][0], 3) for i in indices], slots=slots)
    item["comparison"] = roster(snapshot, slots)
    return dict(item, status="cards")


def source_for(row, job):
    """Reject stale scan results, reindexed cuts and replaced video files."""
    if job is None or job["source"] != row["source"]:
        raise ValueError("Supply the jobs used to create these boards")
    if "through" in row:
        if "frames" not in row or "t" in row:
            raise ValueError("Only a shop can have an adjusted opening boundary")
        from .prep_windows import effective
        job = effective(job, row["through"])
    source = Path(job["video"]).resolve()
    info = source.stat()
    key = field_id([row["profile"], job, info.st_size, info.st_mtime_ns])
    if row["key"] != key:
        raise ValueError("Board key does not match the recording and round boundaries")
    return source


def verify_endings(jobs, out, folder):
    """Use the same clips and round boundaries as the current scan."""
    from .board_cards import CardReader
    out = Path(out)
    check_jobs(jobs)
    raw = records(out/"boards.jsonl")
    safe = records(out/"board_snapshots.jsonl")
    if list(snapshots(raw)) != safe:
        raise ValueError("Opening snapshots do not match this batch")
    lookup = {(j["game"], j["round"]): j for j in bounded_jobs(jobs, jobs)}
    cues = EndCues(Path(folder)/"end.npz")
    reader = CardReader(Path(folder)/"cards.npz")
    result = []
    path = cap = None
    try:
        for row, snapshot in zip(raw, safe):
            if row["round"] not in (14, 15):
                continue
            job = lookup.get((row["game"], row["round"]))
            source = source_for(row, job)
            if source != path:
                if cap is not None:
                    cap.release()
                cap = video(source)
                path = source
            item = observe(cap, job, row, snapshot, cues, reader, out)
            result.append(item)
            print("G%02d R%02d" % (row["game"], row["round"]), item["status"], flush=True)
    finally:
        if cap is not None:
            cap.release()
    jsonl(out/"board_end.jsonl", result)
    return dict(Counter(x["status"] for x in result))
