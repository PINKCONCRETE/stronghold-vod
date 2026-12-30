"""Distinguish player-driven summon moves from a spawn, recall or inspected panel.

A summon is local to one contact. There can be several identical providers on
the board, and deployments of their operators can create or recall tokens.
Do not spend, sell or duplicate operator instances to account for them.
"""
from __future__ import annotations

from .io import field_id
from .prep_contacts import window
from .prep_paths import stable
from .prep_press import centers, dwell
from .prep_spots import adjacent


def _verify(row, contact, previous):
    a, z = contact["start"], contact["end"]
    lo, hi = row["start"]-.05, row["t"]
    if not lo < a < z < hi or a <= previous or z-a >= 5:
        raise ValueError("Overlapping or invalid summon panel")
    for q in row["actions"]+row["automatic"]:
        begin, end = window(q)
        if begin <= z+.06 and end >= a-.02:
            raise ValueError("Summon observation overlaps a known event")
        if end < a:
            lo = max(lo, end+.04)
        if begin > z:
            hi = min(hi, begin-.04)
    for key, left, right in (("before", a-.56, a), ("after", z, z+.62),
                             ("press", a-.42, a+.16), ("labels", a-.08, z+.06)):
        ts = [x["t"] for x in contact[key]]
        if ts != sorted(set(ts)) or any(not max(lo, left) < t < min(hi, right) for t in ts):
            raise ValueError("Summon frame crosses a contact boundary")
    if (not contact["labels"] or any(
            not .68 <= v["score"] <= 1 or not .10 <= v["margin"] <= 2
            or v["other"] == v["name"] or not contact["owners"].get(v["name"]) for v in contact["labels"])):
        raise ValueError("Uncorroborated summon title")
    for v in contact["labels"]:
        if "highlight" in v:
            glow = v["highlight"]
            if (not -1 <= glow["back"] < .56 or not .94 <= glow["folded"] <= 1
                    or len(glow["support"]) != 4 or not all(.35 <= z <= 1 for z in glow["support"])
                    or sum(glow["support"]) < 2.3 or v["score"] < .80 or v["margin"] < .18):
                raise ValueError("Unverified reserve highlight over spectator area")


def _press(points, frames, start):
    wall = centers(frames)
    if frames and all(f.get("camera") == "folded" for f in frames):
        hand = {s: (x, 604) for s, (x, _) in wall.items() if s.startswith("h")}
        return dwell(points, hand, start)
    if hit := dwell(points, wall, start):
        return hit
    # The edge of a hand tile extends slightly below the operator's feet.
    # Accept a brief stop here only if it stays inside the 76.8 px tile.
    stops = {}
    for slot, (x, y) in wall.items():
        if not slot.startswith("h"):
            continue
        samples = [v for v in points if .03 <= start-v["t"] <= .28 and v["score"] >= .62
                   and v["gray"] >= .28 and v["margin"] >= .06 and abs(v["x"]-x) <= 36
                   and -43 <= v["y"]-y <= 30]
        for first, last in zip(samples, samples[1:]):
            distance = max(abs(first["x"]-last["x"]), abs(first["y"]-last["y"]))
            close = all(abs(p["x"]-x) < 24 and p["score"] >= .75 and p["gray"] >= .5 for p in (first, last))
            if (.025 <= last["t"]-first["t"] <= .10 and start-last["t"] <= .21
                    and (distance <= 7 or distance <= 12 and close)):
                stops[slot] = dict(slot=slot, times=[first["t"], last["t"]], edge=True)
    if stops:
        return next(iter(stops.values())) if len(stops) == 1 else None
    # The last two pixels inside a hand tile need an unambiguous adjacent
    # vacancy and a stronger, longer stationary press.
    for slot, (x, y) in wall.items():
        if not slot.startswith("h"):
            continue
        for sign in (-1, 1):
            neighbour = "h"+str(int(slot[1:])+sign)
            if any(neighbour in f["slots"] for f in frames):
                continue
            group = [v for v in points if .03 <= start-v["t"] <= .28 and v["score"] >= .70
                     and v["margin"] >= .15 and v["gray"] >= .50
                     and 36 < sign*(v["x"]-x) <= 38 and -38 <= v["y"]-y <= 12]
            if (len(group) >= 3 and group[-1]["t"] >= start-.17 and stable([v["t"] for v in group])
                    and all(.015 <= b["t"]-a["t"] <= .075 and abs(a["y"]-b["y"]) <= 3
                            for a, b in zip(group, group[1:]))):
                stops[slot] = dict(slot=slot, times=[v["t"] for v in group], hits=group, edge=True)
    return next(iter(stops.values())) if len(stops) == 1 else None


def _support(frames):
    """Count only nearby, repeatable plaques. A single weak tick is not a landing."""
    slots = {s for f in frames for s in f["slots"]}
    result = {}
    for slot in slots:
        readings = [(f["t"], f["slots"][slot]) for f in frames if slot in f["slots"]]
        tiers = {p[0] for t, p in readings}
        if (len(tiers) == 1 and stable([t for t, _ in readings])
                and max(p[2] for t, p in readings) >= .76):
            result[slot] = readings[0][1][0]
    return result


def _match(contact, cards):
    labels = contact["labels"]
    names = {v["name"] for v in labels}
    if (len(names) != 1 or labels[-1]["t"]-labels[0]["t"] < .055
            or max(v["score"] for v in labels) < .74):
        return
    name = labels[0]["name"]
    pre, post = (adjacent(contact[s], s) for s in ("before", "after"))
    info = dict(name=name, before=[f["t"] for f in pre], after=[f["t"] for f in post],
                titles=[v["t"] for v in labels])
    glow = [v["t"] for v in labels if "highlight" in v]
    if glow:
        if len(glow) == len(labels) and (len(glow) < 4 or glow[-1]-glow[0] < .095):
            return
        info["glow"] = glow
    if any(not stable(info[key]) or len(info[key]) < 3 for key in ("before", "after")):
        return dict(info, basis="token_view")
    press = _press(contact["press"], pre, contact["start"])
    if not press:
        return dict(info, basis="token_press")
    src = press["slot"]
    info.update(press=press, origin=src)
    b, f = _support(pre), _support(post)
    if b == f:
        return dict(info, basis="token_still")
    tier = b.get(src)
    if (not tier
            or cards.get(src, {}).get("name") or cards.get(src, {}).get("tier") not in (None, tier)):
        return dict(info, basis="token_conflict")
    arrivals = [k for k in f.keys()-b.keys() if f[k] == tier and k not in cards
                and not any(k in v["slots"] for v in pre)]
    if any(src in v["slots"] for v in post):
        # A different badge at the vacated tile can be a hand exchange
        # or an immediate replenishment. Require the whole change set.
        changed = {k for k in b.keys() | f.keys() if b.get(k) != f.get(k)}
        new = f.get(src)
        if (not src.startswith("h") or not new or new == tier or len(changed) != 2
                or any(src not in v["slots"] for v in post)):
            return dict(info, basis="token_conflict")
        dest, = changed-{src}
        if dest.startswith("h") and f.get(dest) == tier and b.get(dest) == new:
            peer = cards.get(dest, {})
            if (not peer.get("name") or not peer.get("ref") or peer.get("tier") != new or src in cards
                    or any(dest not in v["slots"] or src not in v["slots"] for v in pre+post)):
                return dict(info, basis="token_conflict")
            arrivals = [dest]
            info.update(peer=peer["ref"], other=peer["name"])
        elif arrivals == [dest] and "," in dest:
            info["refill_tier"] = new
        else:
            return dict(info, basis="token_conflict")
    if len(arrivals) != 1:
        return dict(info, basis="token_arrival")
    dest = arrivals[0]
    info.update(dest=dest, tier=tier)
    if contact.get("camera") == "folded":
        if (not src.startswith("h") or not dest.startswith("h") or len(press["times"]) < 3
                or any(v.get("camera") != "folded" for v in pre+post)
                or any(k not in (src, dest) and b.get(k) != f.get(k) for k in b.keys() | f.keys())):
            return dict(info, basis="token_conflict")
        info["camera"] = "folded"
    for frames, slot in ((pre, src), (post, dest)):
        if 3*sum(slot in v["slots"] for v in frames) < 2*len(frames):
            # A hand tile can stay empty through the drop animation. Require
            # three consecutive strong readings at the tail of this contact.
            if (slot != dest or not slot.startswith("h") or frames[-1]["t"]-frames[-3]["t"] < .10
                    or any(v["slots"].get(slot, [None, None, 0])[2] < .80 for v in frames[-3:])):
                return dict(info, basis="token_arrival")
            info["late_hand"] = True
    for k in (b.keys() | f.keys())-{src, dest}:
        if b.get(k) == f.get(k):
            continue
        # A previously identified operator can be briefly covered on one side.
        unit = cards.get(k, {})
        if not unit.get("name") or b.get(k, f.get(k)) != unit["tier"] or k in b and k in f:
            return dict(info, basis="token_conflict")
        info.setdefault("blocked", []).append(k)
    if "blocked" in info:
        info["blocked"].sort()
    owners = [dict(slot=k, name=v["name"], ref=v["ref"]) for k, v in sorted(cards.items())
              if "," in k and v["name"] in contact["owners"][name] and v["tier"] == tier
              and b.get(k) == f.get(k) == tier]
    if not owners:
        return dict(info, basis="token_owner")
    return dict(info, basis="token_transfer", owners=owners)


def advance_hand(book, contact):
    """Move the identifiable operator in an exact hand swap, preserving all equipment."""
    hit = _match(contact, book.slots)
    if not hit or hit["basis"] != "token_transfer" or not hit.get("peer"):
        return
    src, dst = hit["origin"], hit["dest"]
    book.slots[src] = book.slots.pop(dst)
    book.seen[src] = book.seen[dst] = contact["end"]


def _prior(ledger, contact):
    previous = next((s for s in reversed(ledger["steps"]) if s["t_s"] < contact["start"]), None)
    if not previous:
        return ledger["initial"], {}
    cards = previous["after"].copy()
    landed = {}
    # A merger removes its inputs immediately. Its independently identified
    # output may land between this update and the next ordinary action.
    for link in ledger["landings"]:
        k = link["slot"]
        if (link["basis"] == "pose" and previous["action"] == "promote"
                and previous["id"] == link["promotion"] and previous.get("ref") == link["ref"]
                and previous["t_s"] <= link["t"] < contact["start"] and k not in cards
                and max(link["times"]) < contact["start"]):
            tier = _support(adjacent(contact["before"], "before")).get(k)
            if tier:
                cards[k] = dict(name=link["name"], tier=tier, ref=link["ref"])
                landed[k] = link["t"]
    return cards, landed


def resolve(row, ledger):
    """Replay the readout from the immediately preceding queue, never the opening."""
    previous = row["start"]-.05
    for contact in ledger.get("token_contacts", ()):
        _verify(row, contact, previous)
        previous = contact["end"]
        prior, landed = _prior(ledger, contact)
        hit = _match(contact, prior)
        if not hit:
            continue
        for captain in hit.get("owners", ()):
            if captain["slot"] in landed:
                captain["landed_s"] = landed[captain["slot"]]
        ident = field_id([row["key"], "summon", contact["start"], contact["end"]])
        yield dict(id=ident, start=contact["start"], end=contact["end"], **hit)


def replay(row, ledger):
    """Create review snapshots without inserting tokens into the operator queue."""
    contacts = {v["start"]: v for v in ledger.get("token_contacts", ())}
    hits = list(resolve(row, ledger))
    if hits != ledger.get("token_decisions", []):
        raise ValueError("Summon decision does not match its contact and provider")
    directions = ledger.get("token_aim", {})
    if not set(directions).issubset(h["id"] for h in hits if h["basis"] == "token_transfer" and "," in h["dest"]):
        raise ValueError("Direction without a confirmed summon landing")
    for hit in hits:
        a, z, name = hit["start"], hit["end"], hit["name"]
        applied = hit["basis"] == "token_transfer"
        src, dest = hit.get("origin"), hit.get("dest")
        verb, ref, flags = None, None, []
        prior, _ = _prior(ledger, contacts[a])
        before, after = prior.copy(), prior.copy()
        if applied:
            if hit.get("peer"):
                verb = "swap"
            elif src.startswith("h"):
                verb = "reorder" if dest.startswith("h") else "deploy"
            else:
                verb = "retreat" if dest.startswith("h") else "move"
            ref = "T-"+hit["id"][:10]
            token = dict(ref=ref, tier=hit["tier"], name=name, token=True)
            before[src] = after[dest] = token
            after.pop(src, None)
            if hit.get("peer"):
                after[src] = before[dest]
                flags.append("token_exchange")
            if hit.get("refill_tier"):
                flags.append("token_refill")
            if len(hit["owners"]) > 1:
                flags.append("token_multiple")
            if hit.get("blocked"):
                flags.append("token_occlusion")
        times = hit["titles"]
        view = {s: dict(times=hit[s]) for s in ("before", "after")}
        evidence = [["召唤物名称", times[0]], ["复查名称", times[-1]]]
        if hit.get("glow"):
            evidence.append(["备战区整排高亮与折叠商店", hit["glow"][len(hit["glow"])//2]])
        if hit.get("press"):
            view["press"] = hit["press"]
            evidence.append(["按下位置", hit["press"]["times"][-1]])
        for owner in hit.get("owners", ()):
            if "landed_s" in owner:
                evidence.append(["召唤者合成落地", owner["landed_s"]])
        if hit["before"]:
            evidence.append(["起点费用牌", hit["before"][0]])
        if hit["after"]:
            evidence.append(["落点复查", hit["after"][-1]])
        action = "token_move" if applied else "token_panel"
        event = dict(id=hit["id"], action=action, name=name, origin=src, dest=dest, verb=verb,
                     kind_of_card="token", before_s=min([a]+hit["before"]+times),
                     after_s=max([z]+hit["after"]+times), t_s=z, flags=flags,
                     proof=dict(drag_start=a, basis=hit["basis"]))
        summary = {k: v for k, v in hit.items()
                   if k in ("owners", "titles", "tier", "blocked", "late_hand", "refill_tier", "glow", "camera")}
        step = dict(id=hit["id"], t_s=z, action=action, name=name, origin=src, dest=dest, flags=flags,
                    applied=applied, basis=hit["basis"], before=before, after=after, ref=ref,
                    verb=verb, token=summary, evidence=view)
        if hit.get("peer") and applied:
            step.update(peer=hit["peer"], other=hit["other"])
        if hit["id"] in directions:
            from . import prep_token_aim
            aim = prep_token_aim.check(row, hit, contacts[a], directions[hit["id"]])
            summary["aim"] = aim
            step["facing"] = aim["side"]
            after[dest] = dict(after[dest], facing=aim["side"], facing_basis="summon_release")
            evidence.extend([["召唤物方向环与指针", aim["ring"][-1]], ["落地同向箭头", aim["arrows"][0]]])
        yield event, step, evidence
