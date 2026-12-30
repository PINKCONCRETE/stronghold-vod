"""Build a private, portable catalogue for the controls and optional studio assets."""
from __future__ import annotations

import base64
import importlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np

from .faces import unresolved
from .digits import _alphabet
from .io import load, save
from .templates import Library, REVIEWS, RULES, SCHEMA

VIEWS = {"avatar": "头像", "avatarE2": "精二头像", "portrait": "立绘",
         "portraitE2": "精二立绘", "front": "正面小人", "back": "背面小人"}
ICONS = {"items": ("道具", "iconId"), "tokens": ("召唤物与装置", "tokenId"),
         "bonds": ("盟约", "bondId"), "bands": ("策略", "bandId")}


def thumbnail(im, width=76, height=90):
    if im is None or im.size == 0:
        return None
    if im.ndim == 3 and im.shape[2] == 4:
        # Align the visible sprite. Keep dark and light silhouettes legible.
        x, y, w, h = cv2.boundingRect((im[:, :, 3] > 12).astype(np.uint8))
        if not w or not h:
            return None
        im = im[y:y+h, x:x+w]
    factor = min(width/im.shape[1], height/im.shape[0], 1)
    size = tuple(max(1, round(d*factor)) for d in im.shape[1::-1])
    small = cv2.resize(im, size, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".webp", small, [cv2.IMWRITE_WEBP_QUALITY, 84])
    if not ok:
        raise ValueError("Could not create local thumbnail")
    return base64.b64encode(data).decode("ascii")


def preview(file, *size):
    if not file.is_file():
        return None
    im = cv2.imdecode(np.fromfile(file, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    return thumbnail(im, *size)


def empty():
    return dict(version=None, people=[], stages=[], themes=[], icons=[], vocabulary=[], cards={})


def inventory(root):
    """Use the trusted adapter's existing local catalogue. Never render or fetch new poses."""
    if root is None:
        return empty()
    root = Path(root).resolve()
    if not (root / "visual_assets.py").is_file():
        raise ValueError("The optional studio must supply visual_assets.py")
    result = empty()
    sys.path.insert(0, str(root))
    try:
        assets = importlib.import_module("visual_assets")
        if Path(assets.__file__).resolve() != root / "visual_assets.py":
            raise ValueError("Unexpected visual resource reader")
        result["version"] = assets.DATA.name
        read = lambda name: json.loads(load(assets.DATA / (name + ".json")))
        result["vocabulary"] = sorted(assets.dictionary())
        primary = {x["charId"] for x in read("chess").values()
                   if not x.get("isHidden") and not x.get("isGolden") and x.get("charId")}
        backups = {x["charId"] for x in read("backups")["units"].values()}
        wardrobe = {}
        for uid, name, skin, item in assets.catalogue():
            role = "常规" if uid in primary else "支援" if uid in backups else "隐藏"
            record = wardrobe.setdefault((uid, skin), dict(
                id=f"unit/{uid}/{skin}", uid=uid, name=name, skin=skin, role=role, images={}))
            for key in ("avatar", "avatarE2", "portrait", "portraitE2"):
                if item.get(key):
                    photo = preview(assets.resource(item[key]))
                    if photo:
                        record["images"][key] = photo
        for row in assets.battle_assets():
            key = (row["uid"], row["skin"])
            try:
                path = assets.CACHE / "poses" / (assets.pose_key(row) + ".npz")
                if key not in wardrobe or not path.is_file():
                    continue
                with np.load(path, allow_pickle=False) as data:
                    pose = thumbnail(data["rgba"], 92, 98)
            except FileNotFoundError:
                continue
            if pose:
                wardrobe[key]["images"][row["face"]] = pose
        result["people"] = list(wardrobe.values())
        stages = {k: dict(id="map/"+k, name=v["name"], images={})
                  for k, v in read("stages").items() if v.get("active")}
        reference = root / "cache/context_frames_v1/terrain.npz"
        if reference.is_file():
            with np.load(reference, allow_pickle=False) as data:
                for key in data.files:
                    number, mode = key.split("_", 1)
                    stage = stages.get("act3autochess_m"+number)
                    if stage and mode in ("shop", "battle"):
                        stage["images"][mode] = thumbnail(data[key], 320, 180)
        result["stages"] = list(stages.values())
        for uid, title, rect, frames in assets.themes():
            images = {p.stem.removeprefix("chess_frame_"): preview(p, 88, 120) for p in frames}
            result["themes"].append(dict(id="theme/"+uid, name=title, rect=rect, images=images))
        manifest = json.loads(load(assets.SIM / "data/assets.json"))
        for group, (label, field) in ICONS.items():
            grouped = {}
            for row in read(group).values():
                if row.get("isGolden") or not row.get(field):
                    continue
                key = row[field]
                grouped.setdefault(key, set()).add(row["name"])
            for key, names in grouped.items():
                url = manifest.get(group, {}).get(key)
                if group == "tokens" and url:
                    url = url.get("avatar")
                icon = preview(assets.resource(url)) if url else None
                result["icons"].append(dict(id=group+"/"+key, name=" / ".join(sorted(names)),
                                            group=label, images={"icon":icon} if icon else {}))
        if (root / "studio_frame.py").is_file():
            sf = importlib.import_module("studio_frame")
            if Path(sf.__file__).resolve() != root / "studio_frame.py":
                raise ValueError("Unexpected card reader")
            bank = sf.portraits()
            if bank:
                from collections import Counter
                result["cards"] = dict(Counter(str(s) for s in bank[1]))
    finally:
        sys.path.pop(0)
    return result


def build(controls, out, settings=None, studio=None, batch=None):
    bank = Library(controls, settings)
    source = inventory(studio)
    cues = list(bank.listing())
    misses = unresolved(batch)
    digits = [dict(value=n, samples=[
        thumbnail((255 * v.reshape(30,24) / v.max()).astype(np.uint8)) for v in shapes
    ]) for n,shapes in enumerate(_alphabet())]
    data = dict(schema=SCHEMA, bank=bank.digest, rules=RULES, statuses=REVIEWS, views=VIEWS,
                cues=cues, digits=digits, reviews=bank.reviews, labels=list(bank.labels.rows.values()),
                misses=misses, source=source)
    # No paths, raw assets or frame timestamps in the counts/index file.
    index = dict(version=source["version"], bank=bank.digest,
                 digits={n:len(r["samples"]) for n,r in enumerate(digits)},
                 cues=[dict(id=c["id"], group=c["group"], live=c["live"],
                            count=len(c["samples"]), active=sum(s["enabled"] for s in c["samples"]))
                       for c in cues],
                 misses=len(misses), shop_samples=source["cards"])
    for group in ("people", "themes", "stages", "icons"):
        index[group] = [dict(row, images=sorted(k for k, v in row["images"].items() if v))
                        for row in source[group]]
    page = load(Path(__file__).with_name("atlas.html"))
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    save(Path(out)/"index.html", page.replace("/*ATLAS_DATA*/", raw.replace("<", r"\u003c")))
    save(Path(out)/"registry.json", json.dumps(index, ensure_ascii=False, indent=2))
    return index
