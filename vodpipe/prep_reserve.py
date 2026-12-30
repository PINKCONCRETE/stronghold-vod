"""Do not restore an old reserve sighting over a later verified hand move."""
from __future__ import annotations

from .prep_contacts import actions, window
from .prep_paths import stable


def boundary(last, steps, final, row, additional=()):
    # A long folded-shop interval can leave the most recent *named* hand
    # reading several gestures behind. A later move invalidates that reading
    # even if no evidence allows the new position to be retained.
    kept, candidates = [], []
    for sight in last["reserve"]:
        s = sight["slot"]
        if s in final or "t" not in sight:
            kept.append(sight)
            continue
        changes = [step for step in steps if step.get("applied") and step["t_s"] > sight["t"]
                   and s in step["before"] and s not in step["after"]]
        if not changes or changes[-1]["before"][s].get("name") != sight["name"]:
            kept.append(sight)
            continue
        move = changes[-1]
        dst, name = move.get("dest"), sight["name"]
        if (move.get("verb") != "reorder" or move.get("origin") != s or not dst or not dst.startswith("h")
                or not name or move.get("name") != name or dst not in final
                or final[dst].get("name") != name or final[dst].get("ref") != move.get("ref")
                or final[dst].get("tier") != sight.get("tier")):
            continue
        post = move["evidence"]["after"]
        if (not stable(post["times"]) or post["times"][0] <= move["t_s"] or s in post["slots"]
                or post["slots"].get(dst) != sight["tier"] or post["times"][-1] >= last["t"]):
            continue
        candidates.append((move, sight))
    occupied = {s["slot"] for s in kept}
    until = min([row["t"], *[window(e)[0] for e in actions(row)+row["automatic"]+list(additional)]])
    links = []
    for move, old in candidates:
        slot, src, name = move["dest"], move["origin"], move["name"]
        if slot in occupied or not final[slot].get("ref"):
            continue
        hits = [v for v in row["sightings"] if v["slot"] in (slot, src) and
                row["start"]-.05 <= v["start"] <= v["t"] < until]
        if not hits or any(v["slot"] != slot or v["name"] != name or v["tier"] != old["tier"] for v in hits):
            continue
        hits = sorted({v["t"] for v in hits})
        if len(hits) >= 2 and stable(hits[:2]):
            links.append(dict(slot=slot, prior=src, ref=move["ref"], name=name, tier=old["tier"], passed=True,
                              hand_move=move["id"], before=move["evidence"]["after"]["times"], after=hits[:2]))
            occupied.add(slot)
    return kept, links


def attach(book, old, links):
    for v in links:
        slot = v["slot"]
        if slot in book.slots or v["prior"] in book.slots:
            raise ValueError("Reserve continuity overlaps a known instance")
        book.slots[slot] = dict(old[slot], continuity=True)
        book.seen[slot] = v["after"][-1]
