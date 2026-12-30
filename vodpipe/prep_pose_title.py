"""Re-identify an unreadable drag panel by an earlier, visible hand deployment.

Use only same-round raw panels. These tentative labels never enter PanelBook.
"""
from __future__ import annotations

from collections import defaultdict

from .prep_contacts import actions, window
from .prep_paths import _cross, _unique_exchange, resolve, stable
from .prep_titles import read, signature


def _deployment(q, v):
    src, dst = q.get("origin"), q.get("dest")
    if (q["action"] != "move" or q.get("verb") != "deploy" or q.get("name")
            or q["proof"].get("name_frames") or not (src or "").startswith("h") or "," not in (dst or "")
            or q["proof"]["left"] != [src] or q["proof"]["right"] != [dst] or v.get("title") or v.get("letter")):
        return
    pre, post = v["before"], v["after"]
    pose = pre["names"].get(src, {})
    a, b = pre["slots"], post["slots"]
    if (pose.get("name") and stable(pose["times"]) and stable(pre["times"]) and stable(post["times"])
            and a.get(src) and dst not in a and {k: t for k, t in a.items() if k != src} | {dst: a[src]} == b
            and post["names"].get(dst, {}).get("name") in (None, pose["name"])):
        return pose["name"]


def _quality(hits):
    def best(h):
        return min(h["icon"], h["text"], h["first"])
    return (len(hits) >= 3 and len({h["anchor"]["t"] for h in hits}) >= 2
            and all(.88 <= best(h) and max(h["icon"], h["text"], h["first"]) <= 1
                    and h["margin"] >= .15 for h in hits)
            and sum(best(h) >= .95 for h in hits) >= 2
            and hits[-1]["t"]-hits[0]["t"] >= .15)


def collect(row, panels, views):
    """Retrieve candidates only. Whether the instance is still there is checked during play."""
    bank = defaultdict(list)
    for q in actions(row):
        key = q["id"]
        if len(panels.get(key, ())) < 3:
            continue
        v = views[key]
        name = _deployment(q, v)
        if name:
            bank[name].extend((dict(id=key, t=t), signature(crop)) for t, crop in panels[key])
        elif (bank and q["action"] == "drag" and not q.get("name") and "," in (q.get("dest") or "")
              and not v.get("title") and v["compass"].get("agreed")):
            pair = read(bank, [(t, signature(crop)) for t, crop in panels[key]], False)
            if pair and _quality(pair["hits"]) and len({h["anchor"]["id"] for h in pair["hits"]}) == 1:
                v["paired_title"] = pair


def recover(q, v, slots, prior, proof, ref):
    """Require two agreeing sprites, continuity and an exclusive, directional exchange."""
    pair = v["paired_title"]
    name, hits = pair["name"], pair["hits"]
    if (q["action"] != "drag" or q.get("name") or q["proof"].get("name_frames")
            or v.get("title") or v.get("letter") or not ref or not prior or not proof
            or not name or _deployment(prior, proof) != name or not _quality(hits)):
        return
    a, z = window(q)
    start, end = window(prior)
    if (end >= a or [h["t"] for h in hits] != sorted({h["t"] for h in hits})
            or any(h["anchor"]["id"] != prior["id"] or not start-.05 <= h["anchor"]["t"] <= end+.05
                   or not a-.05 <= h["t"] <= z+.05 for h in hits)):
        return
    pre, post, aim = v["before"], v["after"], v["compass"]
    src, dst = prior["dest"], q.get("dest")
    card, peer = slots.get(src, {}), slots.get(dst, {})
    ranks, patch = pre["slots"], v["changes"]
    pose = pre["names"].get(src, {})
    if (not dst or "," not in dst or src == dst or not ranks.get(src) or ranks[src] != ranks.get(dst)
            or any(not stable(side["times"]) for side in (pre, post)) or ranks != post["slots"]
            or pre.get("camera") != post.get("camera") or card.get("ref") != ref or card.get("name") != name
            or pose.get("name") != name or not stable(pose["times"]) or peer.get("name") in (None, name)
            or peer.get("tier") != ranks[dst] or card.get("tier") != ranks[src]
            or not aim["agreed"] or aim["conflict"] or aim["dest"] != dst or not aim["facing"]
            or aim["selected"] != aim["landed"] or aim["selected"] != aim["facing"]
            or any(len(aim[k]) < 3 or any(d != aim["facing"] for _, d in aim[k]) for k in ("prompts", "arrows"))
            or not _unique_exchange(ranks, ranks, patch, src, dst) or not _cross(patch, src, dst)):
        return
    path = resolve(dict(q, name=name), v, slots)
    if path["basis"] == "unconfirmed_swap" and not path["flags"] and path["origin"] == src and path["dest"] == dst:
        return dict(path, basis="paired_swap", verb="swap", applied=True, other=peer["name"],
                    flags=["name_from_pair"], facing=aim["facing"])


def validate(q, step, events, steps):
    pair = step["evidence"].get("paired_title")
    if not pair or not pair.get("hits"):
        raise ValueError("Missing paired panels")
    key = pair["hits"][0]["anchor"]["id"]
    old = steps[key]
    original = next(e for e in events if e["id"] == key)
    result = recover(q, step["evidence"], step["before"], original, old["evidence"], old.get("ref"))
    if (not result or any(step.get(k) != val for k, val in result.items())
            or old["basis"] != "transfer" or not old["applied"] or old.get("name") != step["name"]
            or old["ref"] != step.get("ref") or step["after"][step["dest"]]["ref"] != old["ref"]
            or step["before"][step["dest"]]["ref"] != step.get("peer")
            or step["after"][step["origin"]]["ref"] != step["peer"]):
        raise ValueError("Unsupported paired panel swap")
    hit = max(pair["hits"], key=lambda h: h["text"])
    return [["首次部署详情", hit["anchor"]["t"]], ["再次拖动同一详情", hit["t"]]]
