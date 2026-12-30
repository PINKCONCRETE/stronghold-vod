"""Join a copier drag, two normal copies, item loss and a zero-cost chess panel."""
from __future__ import annotations

from . import prep_mimic
from .prep_actions import event
from .prep_contacts import window
from .prep_paths import stable
from .prep_promotions import census


def _strong(poses, name):
    hits = [v for v in poses if v["top"] == name and v["passed"] and v["score"] >= .68 and v["gap"] >= .12]
    return (stable([v["t"] for v in hits])
            and not any(v["passed"] and v["top"] != name for v in poses))


def _loss(c):
    prior, after = c["before"], c["after"]
    left = prior[0]["shelf"]
    if (len(left) != 5 or not stable([v["t"] for v in prior])
            or any(v["shelf"] != left or v["slots"].get(c["slot"]) != c["tier"] for v in prior)
            or any(v["layout"] != prior[0]["layout"] for v in prior+after)):
        return
    for first, second in zip(after, after[1:]):
        right = first["shelf"]
        if len(right) != 5 or right != second["shelf"] or not .06 <= second["t"]-first["t"] <= .22:
            continue
        spent = [k for k, (x, y) in enumerate(zip(left, right)) if x is not None and x != y]
        if len(spent) == 1 and left[spent[0]] == 5:
            return dict(index=spent[0], before=left, after=right, first=first["t"], t=second["t"])
    return None


def _fast(row, q, c, other):
    fresh = c.get("fresh")
    buy = next((v for v in row["actions"] if v["id"] == c["earned"]), None)
    if not buy or not fresh:
        return False
    a, b = fresh["before"], fresh["after"]
    src = c["slot"]
    # A newly purchased operator can still be translucent. Require the
    # purchase, a unique matching arrival, two leading pose votes and a
    # separate stable post-merge sighting of its peer.
    votes = c["poses"].get(src, [])
    return (buy["name"] == c["name"] and stable(a["times"]) and stable(b["times"])
            and a["times"][-1] < buy["t_s"] < b["times"][0] < b["times"][-1] < window(q)[0]
            and len(a["slots"]) >= 3 and src not in a["slots"]
            and b["slots"] == {**a["slots"], src: c["tier"]}
            and len(fresh["obscured"]) <= 1 and src not in fresh["obscured"]
            and sum(v["top"] == c["name"] for v in votes) >= 2
            and not any(v["passed"] and v["top"] != c["name"] for v in votes)
            and any(v["slot"] == other and v["name"] == c["name"] and v["start"] > c["start"]
                    and v["t"] < c["end"] for v in row["sightings"]))


def _receded(c, row, samples):
    if sum(c["slot"] not in v["slots"] for v in c["after"]) >= 2:
        return []
    if not c.get("fresh"):
        return
    # A cost badge on an overflow item can occupy the very same hand
    # position for a few extra frames. Wait for a genuine clearance.
    cleared = []
    for v in samples:
        if not c["after"][-1]["t"] < v["t"] < c["end"] or not v.get("slots"):
            continue
        if (v["mode"] != "open" or v.get("drag") or c["slot"] in v["slots"]
                or sum(k.startswith("h") for k in v["slots"]) < 3):
            cleared = []
            continue
        cleared.append(v["t"])
        if len(cleared) == 2 and stable(cleared):
            return cleared


def _board(c):
    sites = [s for s, hits in c["poses"].items() if "," in s and _strong(hits, c["name"])
             and all(v["slots"].get(s) == c["tier"] for v in c["before"])
             and sum(v["slots"].get(s) == c["tier"] for v in c["after"]) >= 3]
    return sites[0] if len(sites) == 1 else None


def proposal(row, q, c, limits):
    """One new automatic event only if the independent observations suffice."""
    if limits.get(c["name"]) != 3 or not c.get("board"):
        return
    if any(m["proof"].get("cause") == q["id"] or m["proof"].get("grant") == c["grant"]
           for m in row["automatic"]):
        return
    choice = next(v for v in row["actions"] if v["id"] == c["grant"])
    if choice.get("parent") or choice.get("reason") not in ("insufficient_copies", "unbound_chess_offer"):
        return
    t, name = c["start"], c["name"]
    after = census(row["sightings"], t+.15, t+3.5).get(name, {})
    prior = dict(t=c["before"][-1]["t"], slots=sorted([c["slot"], c["board"]]))
    proof = dict(before=prior, after=after, required=3, grant=c["grant"], source="item_drag",
                 item=q["name"], cause=q["id"], copy_s=q["t_s"])
    return event("promote", q["t_s"], t, max(t, after.get("t", t)), name=name,
                 flags=["copier_recheck"], automatic=True, proof=proof)


def validate(row, q, gear, c):
    info = prep_mimic.target(row, q, gear)
    if (not info or any(c.get(k) != v for k, v in info.items())
            or info.get("board_target") != c.get("board_target")):
        return False
    a, b = c["before"], c["after"]
    stamped = [v["t"] for v in a+b]
    src = c["slot"]
    if (len(a) < 2 or len(b) < 2 or stamped != sorted(set(stamped))
            or not row["start"]-.05 <= stamped[0] <= a[-1]["t"] < window(q)[0]
            or not q["t_s"] < b[0]["t"] < stamped[-1] < c["end"] <= row["t"]
            or not c.get("loss") or _loss(c) != c["loss"] or _board(c) != c["board"]
            or any(not {v["t"] for v in hits} <= {v["t"] for v in a} for hits in c["poses"].values())):
        return False
    if c["clear"]:
        if (not stable(c["clear"]) or not c["fresh"] or c["after"][-1]["t"] >= c["clear"][0]
                or c["clear"][-1] >= c["end"]):
            return False
    elif sum(src not in v["slots"] for v in b) < 2:
        return False
    if c["earned"]:
        return bool(c["board"] and _fast(row, q, c, c["board"]))
    if info.get("board_target"):
        # Board pose is subject to the full threshold in _board. For the
        # occluded hand copy require a prior sighting plus three matching
        # pre-drag poses, never a prediction based on the owner alone.
        hits = c["poses"].get(src, [])
        return (info["board_target"] == c["board"] and info["prior_tier"] == c["tier"]
                and len(hits) >= 3 and stable([v["t"] for v in hits])
                and all(v["top"] == c["name"] and v["passed"] and v["score"] >= .60 and v["gap"] >= .18
                        for v in hits)
                and sum(src not in v["slots"] and v["slots"].get(c["board"]) == c["tier"] for v in b) >= 4)
    return _strong(c["poses"].get(src, []), c["name"])


def panel_proposal(row, q, gear, c, limits):
    """A full hand copy can be consumed only after the replacement is confirmed.

    This is a hypothesis until the two original instances, button change,
    overflow, icon change and later pose are checked in the inventory replay.
    """
    info = prep_mimic.panel_target(row, q, gear)
    if not info or any(c.get(k) != v for k, v in info.items()) or limits.get(c["name"], 3) != 3:
        return
    board = _board(c)
    a, b = c["before"], c["after"]
    left, right = ([v["t"] for v in side] for side in (a, b))
    src, name = c["slot"], c["name"]
    if (not board or len(a) < 3 or len(b) < 5 or left+right != sorted(set(left+right))
            or not stable(left) or not stable(right)
            or not max(row["start"]-.05, window(q)[0]-.4) < left[0] < left[-1] < window(q)[0]
            or not c["start"] < right[0] < right[-1] < c["end"]
            or not 1.16 <= right[0]-c["panel_s"] <= 1.25
            or any(v["slots"].get(src) != c["tier"] for v in a)
            or any(src in v["slots"] or v["slots"].get(board) != c["tier"] for v in b)):
        return
    for k in (src, board):
        hits = c["poses"].get(k, [])
        if [v["t"] for v in hits] != left or not _strong(hits, name):
            return
    votes = c["survivors"].get(board, [])
    if ([v["t"] for v in votes] != right or any(v["top"] != name for v in votes)
            or any(v["passed"] and v["top"] == name for k, hits in c["survivors"].items()
                   if k != board for v in hits)):
        return
    stamps = [v["t"] for v in votes[1:] if v["passed"] and v["score"] >= .60 and v["gap"] >= .12]
    if len(stamps) < 3 or not stable(stamps) or any(y-x > .08 for x, y in zip(stamps, stamps[1:])):
        return
    flags = ["copier_recheck", "replacement_dialog"]
    proof = dict(source="item_drag", cause=q["id"], item=q["name"], copy_s=q["t_s"],
                 panel_s=c["panel_s"], grant=c["grant"], offer_s=c["start"], required=3,
                 before=dict(t=left[-1], slots=sorted([src, board])),
                 after=dict(slots=[board], times=stamps, t=stamps[-1]), observed_tier=c["tier"])
    if name not in limits:
        proof["rule"] = "observed"
        flags.append("missing_catalogue")
    return event("promote", q["t_s"], right[0], stamps[-1], name=name, flags=flags, automatic=True, proof=proof)


def panel_view(view, merge):
    """Restrict the shelf comparison to the first overflow run, before the survivor check."""
    data = view.get("replacement") or {}
    check = data.get("check") or {}
    if not merge or not merge["proof"].get("panel_s") or not check.get("filled_pairs"):
        return {k: v for k, v in view.items() if k != "panel_copy"}
    bound = merge["t_s"]
    filled = [x for x in check["after"] if x["capacity"] == "overflow"
              and x["t"] <= merge["proof"]["panel_s"]+1.15 and x["t"] < bound]
    if len(filled) < 3:
        return {k: v for k, v in view.items() if k != "panel_copy"}
    clipped = dict(check, after=filled, pairs=check["filled_pairs"])
    return dict(view, replacement=dict(check=clipped, until=bound,
                                       samples=[s for s in data["samples"] if s["t"] < bound]))


def item_landing(q):
    p = q["proof"]
    return dict(slot=p["after"]["slots"][0], times=p["after"]["times"], sites=p["before"]["slots"],
                tier=p["observed_tier"], copy_pose=True)


def matched_landing(q, step, landings, sightings):
    """The regular roster may have already located the elite before the dense pass ends."""
    expected = item_landing(q)
    landed = [v for v in landings if v["promotion"] == q["id"]]
    if len(landed) != 1:
        return False
    p, = landed
    if (p["basis"] != "pose" or p["ref"] != step.get("ref") or p["slot"] != expected["slot"]
            or p["name"] != q["name"] or not p["times"] or p["t"] != p["times"][-1]):
        return False
    if p.get("proof"):
        return p["proof"] == expected and p["times"] == expected["times"]
    return (q["t_s"] < p["times"][0] < p["t"] <= expected["times"][-1]
            and any(v["name"] == p["name"] and v["slot"] == p["slot"] and v["tier"] == expected["tier"]
                    and [v["start"], v["t"]] == p["times"] and v["hits"] >= 2 for v in sightings))


def prepare(row, samples, observations, views, gear, limits):
    extra = []
    by_id = {q["id"]: q for q in row["actions"]}
    items = {q["id"]: q for q in gear.get("items", [])}
    for key, raw in observations.items():
        q = by_id[key]
        if "panel_s" in raw:
            if (automatic := panel_proposal(row, q, items[key], raw, limits)):
                views[key]["panel_copy"] = raw
                extra.append(automatic)
            continue
        c = dict(raw, board=_board(raw), loss=_loss(raw), clear=_receded(raw, row, samples))
        if c["clear"] is None or not validate(row, q, items[key], c):
            continue
        prior = next((v for v in row["automatic"] if v["proof"].get("cause") == key), None)
        if prior:
            if (prior["name"] != c["name"] or prior["proof"]["grant"] != c["grant"]
                    or prior["proof"].get("source") != "item_drag"
                    or c["slot"] not in prior["proof"].get("before", {}).get("slots", [])):
                continue
        else:
            automatic = proposal(row, q, c, limits)
            if not automatic:
                continue
            extra.append(automatic)
        views[key]["copier"] = c
        if c["fresh"]:
            sale = views[c["earned"]]
            for side in ("before", "after"):
                raw_side = sale[side]
                update = c["fresh"][side]
                sale[side] = dict(raw_side, **update, names={k: v for k, v in raw_side["names"].items()
                                  if k in update["slots"] and set(v["times"]).issubset(update["times"])})
            sale["rapid_buy"] = key
    return extra


def apply(q, view, book):
    c = view["copier"]
    drop = c.get("board_target", c["slot"])
    target = book.slots.get(drop)
    if (not target or target["name"] != c["name"] or target.get("elite") or book.items.get(q["name"]) != 5
            or target["tier"] != c["tier"] or c["earned"] and target.get("received") != c["earned"]):
        return
    normal = {s for s, v in book.slots.items() if v["name"] == c["name"] and not v.get("elite")}
    if (len(normal) != 2 or c["board"] and c["board"] not in normal or c["slot"] not in normal
            or book.slots[c["slot"]].get("tier") != c["tier"] or drop not in (c["board"], c["slot"])):
        return
    loss = c["loss"]
    source = book.slots.get(f't{loss["index"]}')
    if source and (source["tier"] != 5 or source.get("name") not in (None, q["name"])):
        return
    layout = c["before"][0]["layout"]
    prior = dict(view["before"], layout=layout, shelf=loss["before"])
    used = dict(slot=drop, target=c["name"], supported=True, consumable=True, item_tier=5,
                removed_x=layout+74*loss["index"])
    result = book.equip(dict(q, target_name=c["name"]), dict(loadout=used), dict(view, before=prior), q["t_s"])
    if result["applied"]:
        result["flags"].append("copier_spent")
        result["effective_s"] = loss["t"]
    return result


def reward_hand(q, view, recent):
    """Use the confirmed post-merge hand while a long choice covers the HUD."""
    if (len(recent) != 2 or q["action"] != "reward" or not q.get("name") or not view
            or view["before"]["times"] or not stable(view["after"]["times"])):
        return
    used, merged = recent
    c = (used.get("evidence") or {}).get("copier")
    if (not c or c["grant"] != q["id"] or not used["applied"] or used["basis"] != "consumed"
            or not merged["applied"] or merged["basis"] != "merge" or not merged.get("sources")
            or merged["sources"][-1].get("cause") != used["id"] or c["start"] != merged["t_s"]):
        return
    expected = {k: v["tier"] for k, v in merged["after"].items() if k.startswith("h")}
    after = view["after"]
    seen = {k: v for k, v in after["slots"].items() if k.startswith("h")}
    added = seen.keys()-expected.keys()
    if (len(expected) < 3 or len(added) != 1 or any(seen.get(k) != tier for k, tier in expected.items())
            or after["names"].get(next(iter(added)), {}).get("name") != q["name"]):
        return
    run = []
    for f in reversed(c["after"]):
        if not max(merged["t_s"], q["t_s"]-4.) < f["t"] < q["t_s"]:
            continue
        visible = {k: v for k, v in f["slots"].items() if k.startswith("h")}
        if visible.keys()-expected.keys():
            return
        if visible != expected or run and run[-1]-f["t"] > .18:
            run = []
        if visible == expected:
            run.append(f["t"])
            if len(run) >= 3 and stable(run[::-1]):
                return dict(times=run[::-1], slots=expected, after_copier=used["id"])


def witness(q, c):
    if not c.get("board") or c["clear"] or q["proof"]["after"]:
        return
    # A badge just outside the nominal boss grid can be re-read in the
    # wider edge region. Use the same duration and anchors as normal landings.
    start = q["t_s"]
    seen = []
    for v in c["after"]:
        if not start+.32 <= v["t"] < start+1.65 or seen and v["t"]-seen[-1]["t"] < .145:
            continue
        if c["slot"] in v["slots"] or v["slots"].get(c["board"]) != c["tier"]:
            return
        seen.append(v)
        if len(seen) == 4:
            break
    times = [v["t"] for v in seen]
    if len(times) < 4 or times[-1]-times[0] < .45 or any(b-a > .33 for a, b in zip(times, times[1:])):
        return
    plaques = [v["plaques"][c["board"]] for v in seen]
    if (min(v[1] for v in plaques) < .78 or len({v[2] for v in plaques}) > 1
            or max(v[0] for v in plaques)-min(v[0] for v in plaques) > 3):
        return
    sites = sorted((c["board"], c["slot"]))
    anchors = [s for s, rank in seen[0]["slots"].items() if s not in sites
               and all(v["slots"].get(s) == rank for v in seen)]
    if len(anchors) >= 2 and any(s.startswith("h") for s in anchors):
        return dict(times=times, slot=c["board"], tier=c["tier"], sites=sites, anchors=sorted(anchors),
                    copier=True)
