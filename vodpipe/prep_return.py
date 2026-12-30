"""Re-read names on a stable board after a late cut, with fresh instance IDs."""
from __future__ import annotations

import json
from pathlib import Path

from . import prep_bridges
from .board_frames import sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_paths import stable
from .prep_release import patch
from .prep_roster import _centers, _match
from .prep_scan import digest


def _strip(samples):
    return [v for v in samples if v["mode"] == "open" and v.get("shop") and not v.get("drag")
            and sum("," in k for k in v.get("slots", {})) >= 4]


def boundary(previous, current, left, right):
    if (previous["round"]+1 != current["round"] or current["round"] >= 14
            or previous["source"] != current["source"] or previous["game"] != current["game"]):
        return []
    a, b = _strip(left)[-2:], _strip(right)[:2]
    if (not stable([v["t"] for v in a]) or not stable([v["t"] for v in b])
            or b[0]["t"]-current["start"] > 4 or a[-1]["t"] >= previous["t"] or
            any(window(q)[0] <= b[-1]["t"] for q in current["actions"]+current["automatic"]) or
            any(q["t_s"] >= a[0]["t"] and q["action"] not in ("item_drag", "equip", "ready")
                for q in previous["actions"]+previous["automatic"])):
        return []
    clips = [dict(t=v["t"], slots={k: z for k, z in v["slots"].items() if "," in k}) for v in a+b]
    labels = [{s: (p[0], p[3]) for s, p in v["slots"].items()} for v in clips]
    if any(k != labels[0] for k in labels[1:]):
        return []
    for slot in labels[0]:
        plaques = [v["slots"][slot] for v in clips]
        if min(v[2] for v in plaques) < .76 or max(v[1] for v in plaques)-min(v[1] for v in plaques) > 4:
            return []
    return clips


def collect(cache, profile, clips, get_cap, get_model):
    if not clips:
        return []
    key = field_id([profile, clips, digest(Path(__file__)), digest(prep_bridges.__file__)])
    file = Path(cache)/(key+".json")
    if file.exists():
        payload = json.loads(load(file))
        if payload["key"] != field_id([key, payload["items"]]):
            raise ValueError("Mismatched returning roster")
        return payload["items"]
    crops, votes = [], {}
    # Seek separately. Never decode or classify the intervening battle.
    for pair in (clips[:2], clips[2:]):
        for i, (_, t, image) in enumerate(sparse(get_cap(), 0, [round(v["t"]*1000) for v in pair],
                                                pair[0]["t"]-.003, pair[-1]["t"]+.003)):
            if round(t, 3) != pair[i]["t"]:
                raise ValueError("Wrong preparation image after cut")
            slots = pair[i]["slots"]
            crops.append({s: patch(image, s, p) for s, p in slots.items()})
            if len(crops) > 2:
                centers = _centers(slots)
                for s in slots:
                    votes.setdefault(s, []).append(_match(get_model(), image, round(t, 3), s, slots, centers))
    if len(crops) != 4:
        raise ValueError("Missing boundary image")
    result = []
    labels = clips[0]["slots"]
    for s in sorted(labels):
        tier = labels[s][0]
        others = [k for k in sorted(labels) if labels[k][0] == tier and k != s]
        # Keep scores against each alternative, even a second copy of the
        # same name. Similarity to such a copy cannot establish an identity.
        alternatives = {}
        for k in others:
            both = [{s: f[s], k: f[k]} for f in crops]
            alternatives[k] = prep_bridges.score(s, both[:2], both[2:])["alternative"]
        alone = [{s: f[s]} for f in crops]
        stats = prep_bridges.score(s, alone[:2], alone[2:])
        result.append(dict(slot=s, before=[v["t"] for v in clips[:2]], after=[v["t"] for v in clips[2:]],
                           votes=votes[s], tier=tier, alternatives=alternatives, **stats))
    save(file, json.dumps(dict(key=field_id([key, result]), items=result), allow_nan=False))
    return result


def support(v, prior):
    slot = v["slot"]
    old = prior.get(slot)
    if (not old or not old.get("name") or old.get("continuity") or old["tier"] != v["tier"]
            or len(v["votes"]) != 2 or [hit["t"] for hit in v["votes"]] != v["after"]
            or not stable(v["before"]) or not stable(v["after"])
            or any(hit["top"] != old["name"] or hit["score"] < .53 for hit in v["votes"])):
        return False
    # Names, not references, may agree across two indistinguishable copies.
    rival = max((c for k, c in v["alternatives"].items() if prior.get(k, {}).get("name") != old["name"]),
                default=0.)
    return prep_bridges.supported(dict(v, alternative=rival))


def restore(book, previous, row, old, clips):
    result = []
    for v in clips:
        s = v["slot"]
        if (s in book.slots or "," not in s or not previous["start"]-.05 <= v["before"][0]
                or v["before"][-1] >= previous["t"] or v["after"][0] < row["start"]-.05
                or v["after"][-1] >= row["t"]
                or any(window(q)[0] <= v["after"][-1] for q in row["actions"]+row["automatic"])):
            raise ValueError("Misaligned returning roster")
        if not support(v, old):
            continue
        name = old[s]["name"]
        if book.tiers.get(name) != v["tier"]:
            continue
        # Do not migrate the old instance, equipment, elite status or facing.
        card = book.locate(s, name, v["tier"], v["after"][-1])
        card["continuity"] = True
        result.append(dict(v, ref=card["ref"], name=name, passed=True, reidentified=True))
    return result
