"""Optional review aid for dark battle poses. Never casts an identity vote."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path

import cv2
import numpy as np

from .board_flags import risks
from .board_geometry import close_to
from .concealment import paired
from .io import jsonl
from .poses import visible_patch


@lru_cache(maxsize=8)
def _read(path):
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape != (720, 1280, 3):
        raise ValueError("Missing or invalid registered board image")
    return image


def _tiles(folder, r, c, shadow):
    frames = [f for f in r["frames"] if f.get("image") and f["view"]
              and close_to(f["bars"].get(c["cell"]), c["xy"])]
    if shadow:
        frames = [f for f in frames if f["dt"] in c["effect"]["times"]]
    elif c["battle_pair"]:
        frames = [f for f in frames if f["dt"] in c["battle_pair"]]
    for f in frames:
        image = _read(folder/r["key"]/f["image"])
        roi, mask, scale = visible_patch(image, f["bars"][c["cell"]], c["cell"], f["bars"])
        if shadow:
            alpha = np.clip((126-roi.mean(2).astype(np.float32))/23, 0, 1)
            mask *= cv2.erode(alpha, np.ones((2, 2), np.uint8))
        patch = cv2.GaussianBlur(np.dstack((roi, mask)), (5, 5), scale*.95)
        y, x = np.ogrid[:30, :24]
        focus = np.where((abs(x-11.5) < 9.5) & (y >= 3) & (y <= 23), 1., .42)
        crops = []
        for dx, dy in (product((-2, 0, 2), (-3, -1, 1, 3)) if shadow else [(0, 0)]):
            mat = np.float32([[2*scale, 0, 68+dx-23*scale-.5], [0, 2*scale, 126+dy-79*scale-.5]])
            tile = cv2.warpAffine(patch, mat, (24, 30), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            tile[:, :, 3] *= focus
            crops.append(tile)
            if shadow:
                crops.append(tile[:, ::-1])
        yield f, crops


def _bank(crops):
    z = np.asarray(crops, dtype=np.float32).reshape(-1, 720, 4)
    a, t = z[:, :, 3], (z[:, :, :3]-120)/80
    return tuple(np.ascontiguousarray(x) for x in
                 (a, a*t.sum(2), a*(t*t).sum(2), (a[:, :, None]*t).reshape(len(t), -1)))


def _similarity(crops, bank):
    """Weighted, locally centered correlation under both visibility masks."""
    a, at, att, t = bank
    z = np.asarray(crops, dtype=np.float32).reshape(-1, 720, 4)
    b, x = z[:, :, 3], (z[:, :, :3]-58)/30
    w = np.maximum(b@a.T*3, .0001)
    sx, st = (x.sum(2)*b)@a.T, b@at.T
    xx, tt = ((x*x).sum(2)*b)@a.T, b@att.T
    xt = (x*b[:, :, None]).reshape(len(x), -1)@t.T
    denominator = np.sqrt(np.maximum(xx-sx*sx/w, 1e-4)*np.maximum(tt-st*st/w, 1e-4))
    corr = (xt-sx*st/w)/denominator
    coverage = w/np.maximum((b.sum(1)[:, None]+a.sum(1)[None, :])*1.5, 1e-4)
    scores = np.clip(corr, -1, 1)*np.minimum(1, coverage/.66)
    scores[(w < 450) | (coverage < .42)] = -1
    return scores.max(0)


def peers(boards, out):
    """Rank other recordings only. All labels are looked up after retrieval."""
    folder = Path(out)/"board"
    matches = []
    boards = list(boards)
    indexed = None
    try:
        for source in sorted({r["source"] for r in boards if r["tier"] == "II"}):
            queries = [(r, c) for r in boards if r["source"] == source
                       and r["tier"] == "II" and r["origin"] != "late_view"
                       for c in r["cells"] if c["route"] == "bond_dim" and c["kind"] != "shield"
                       and (c["review"] or c["reason"] == "prep_only")]
            if not queries:
                continue
            if indexed is None:
                # Decode each reference once, even when several source videos
                # contain dark cells. Only retain small features, not frames.
                indexed = []
                for r in boards:
                    if r["origin"] == "late_view" or r["tier"] not in ("I", "grey", "not_seen"):
                        continue
                    for c in r["cells"]:
                        if (c["route"] != "standard" or c["reason"] not in ("corroborated", "battle", "prep_only")
                                or risks(c)):
                            continue
                        for f, tiles in _tiles(folder, r, c, False):
                            indexed.append(((r, c, f), tiles[0]))
            refs, crops = [], []
            for ref, tile in indexed:
                if ref[0]["source"] != source:
                    refs.append(ref)
                    crops.append(tile)
            if not refs:
                continue
            bank = _bank(crops)
            del crops
            for r, c in queries:
                counts = defaultdict(list)
                for f, tiles in _tiles(folder, r, c, True):
                    scores = _similarity(tiles, bank)
                    j = int(scores.argmax())
                    if scores[j] < .55:
                        continue
                    other, cell, _ = refs[j]
                    counts[other["key"], cell["cell"]].append((float(scores[j]), j, f["dt"]))
                stable = [seq for seq in counts.values() if max(seq)[0] >= .70
                          and paired([dt for _, _, dt in seq])]
                if not stable:
                    continue
                seq = max(stable, key=lambda seq: (len(seq), max(seq)[0]))
                score, j, dt = max(seq)
                other, candidate, frame = refs[j]
                # This auxiliary suggestion is kept out of boards.jsonl.
                peer = dict(key=other["key"], game=other["game"], round=other["round"],
                            basis=candidate["reason"],
                            cell=candidate["cell"], label=candidate["name"], dt=dt,
                            image=frame["image"], xy=frame["bars"][candidate["cell"]],
                            t=frame["t"], count=len(seq), score=round(score, 3))
                matches.append(dict(key=r["key"], cell=c["cell"], peer=peer))
            del bank
    finally:
        _read.cache_clear()
    jsonl(Path(out)/"board_neighbors.jsonl", matches)
    return matches
