"""A final selection after browsing multiple zero-cost cards needs a visible receipt."""
from __future__ import annotations

import json
from pathlib import Path

from .board_frames import gray, sparse
from .io import field_id, load, save
from .prep_contacts import window
from .prep_obscured import visible
from .prep_paths import stable
from .prep_read import positions
from .prep_roster import _match
from .prep_scan import digest


def candidates(row, samples):
    observed = {s["t"]: s["reward"] for s in samples if s.get("reward")}
    for q in row["actions"]:
        if (q["action"] != "reward_window" or q.get("kind_of_card") != "chess"
                or q["flags"] != ["selection_unseen"] or not q["proof"].get("cleared")
                or q.get("name") or q.get("slot") is not None or len(set(q["options"])) != 3):
            continue
        hits = []
        for t in q["proof"]["covers"]:
            offers = observed.get(t, [])
            if (offers.count("#") != 1 or len(offers) != 3
                    or any(x not in (None, "#", y) for x, y in zip(offers, q["options"]))):
                break
            hits.append(dict(t=t, slot=offers.index("#")))
        if (len(hits) == len(q["proof"]["covers"]) and len({v["slot"] for v in hits}) >= 2
                and hits[-1]["slot"] == hits[-2]["slot"] and hits[-1]["t"] == q["t_s"]
                and .06 <= hits[-1]["t"]-hits[-2]["t"] <= .16):
            yield q, hits


def _limit(row, q):
    return min([min(e["proof"].get("panels") or [window(e)[0]]) for e in row["actions"]+row["automatic"]
                if e["t_s"] > q["t_s"]]+[row["t"], q["t_s"]+.94])


def _returning_edge(row, q, tier):
    """The left detail pane may also clip the fourth reserve slot."""
    start, stop = q["before_s"], _limit(row, q)
    old = [v for v in row["sightings"] if v["slot"] == "h3" and start <= v["t"] < q["t_s"]]
    later = [v for v in row["sightings"] if v["slot"] == "h3" and q["t_s"] < v["t"] < stop]
    if (len(old) < 2 or len(later) < 2 or not stable([v["t"] for v in old[-2:]])
            or not stable([v["t"] for v in later[:2]]) or not old[-1]["name"] or old[-1]["name"] in q["options"]
            or any(v["name"] != old[-1]["name"] or v["tier"] != tier for v in old[-2:]+later)
            or any(old[-2]["t"] < v["t_s"] < q["t_s"] for v in row["actions"]+row["automatic"])):
        return
    return dict(slot="h3", tier=tier, name=old[-1]["name"],
                before=[v["t"] for v in old[-2:]], after=[v["t"] for v in later[:2]])


def _read(row, q, hits, get_cap, ui, ranks, get_model):
    i = hits[-1]["slot"]
    name, t = q["options"][i], q["t_s"]
    # The detail pane hides the left side of the hand. Restrict both sides
    # to the same unobscured seven slots, never count the pane closing.
    sides = [[], []]
    offsets = [-320, -210, -105, -65, 465, 535, 567, 600, 635, 667, 700, 735, 766, 800, 865]
    for _, stamp, im in sparse(get_cap(), t, offsets, max(row["start"], q["before_s"]), _limit(row, q)-.005):
        if not visible(im, ui, gray(im)):
            return
        slots = {k: v for k, v in positions(im, ranks, row["round"] >= 14).items()
                 if k.startswith("h") and int(k[1:]) >= 3 and v[2] >= .72}
        sides[int(stamp > t)].append((round(stamp, 3), slots, im))
    if min(map(len, sides)) < 2:
        return
    pre, post = sides
    def cards(slots):
        return {k: v[0] for k, v in slots.items()}
    a, b = cards(pre[-1][1]), cards(post[0][1])
    edge = None
    if len(a) >= 3 and len(b) == len(a)+2 and "h3" in b and "h3" not in a:
        edge = _returning_edge(row, q, b["h3"])
    added = b.keys()-a.keys()-({"h3"} if edge else set())
    if (len(a) < 2 or len(added) != 1 or not a.items() <= b.items()
            or any(cards(s) != a for _, s, _ in pre)):
        return
    s, = added
    readings, run = [], []
    for stamp, slots, img in post:
        if cards(slots) != b:
            break
        v = _match(get_model(), img, stamp, s, slots, {})
        if v["passed"] and v["top"] != name:
            return
        if v["top"] == name and v["score"] >= .55 and v["gap"] >= .105:
            readings.append(v)
        if v["top"] == name and v["score"] >= .50 and v["gap"] >= .03:
            run.append(v)
        else:
            run.clear()
    proof = dict(slot=i, name=name, dest=s, tier=b[s], hits=hits, sightings=readings)
    if edge:
        proof["edge"] = edge
        b = {k: v for k, v in b.items() if k != "h3"}
    if not supports(proof):
        proof.update(sightings=run, brief=True)
        readings = run
    if not supports(proof):
        return
    times = [v["t"] for v in readings]
    view = dict(before=dict(times=[x[0] for x in pre], slots=a, names={}, shelf=None, layout=None),
                after=dict(times=times, slots=b, names={s: dict(name=name, times=times)}, shelf=None, layout=None))
    return dict(id=q["id"], proof=proof, view=view)


def supports(proof):
    reads = proof["sightings"]
    stamps = [v["t"] for v in reads]
    if (not stable(stamps) or stamps != sorted(set(stamps)) or any(v["top"] != proof["name"] for v in reads)
            or not any(v["passed"] and v["score"] >= .64 and v["gap"] >= .15 for v in reads)):
        return False
    if proof.get("brief"):
        return (len(reads) >= 5 and stamps[-1]-stamps[0] >= .12
                and all(b-a <= .055 for a, b in zip(stamps, stamps[1:]))
                and all(v["score"] >= .50 and v["gap"] >= .03 for v in reads)
                and sum(v["gap"] >= .09 for v in reads) >= 3)
    return all(v["score"] >= .55 and v["gap"] >= .105 for v in reads)


def validate(row, q, proof, view):
    i, name, s = proof["slot"], proof["name"], proof["dest"]
    a, b = view["before"], view["after"]
    hits = proof["hits"]
    edge = proof.get("edge")
    if edge and (not edge.get("tier") or _returning_edge(row, q, edge["tier"]) != edge
                 or "h3" in a["slots"] or "h3" in b["slots"] or len(a["slots"]) < 3):
        raise ValueError("Missing identity across the covered reserve edge")
    if (q["action"] != "reward_window" or q["flags"] != ["selection_unseen"] or q.get("name")
            or q.get("slot") is not None or q.get("kind_of_card") != "chess" or not q["proof"]["cleared"]
            or i not in (0, 1, 2) or q["options"][i] != name or len(set(q["options"])) != 3
            or len(hits) < 3 or any(v["slot"] not in (0, 1, 2) for v in hits)
            or [v["t"] for v in hits] != q["proof"]["covers"] or hits[-1]["t"] != q["t_s"]
            or len({v["slot"] for v in hits}) < 2 or hits[-1]["slot"] != i or hits[-2]["slot"] != i
            or not .06 <= hits[-1]["t"]-hits[-2]["t"] <= .16
            or not supports(proof) or [v["t"] for v in proof["sightings"]] != b["times"]
            or b["names"].get(s) != dict(name=name, times=b["times"])
            or not stable(a["times"]) or not q["before_s"] <= a["times"][0] < a["times"][-1] < q["t_s"]
            or not q["t_s"] < b["times"][0] < b["times"][-1] < _limit(row, q)
            or len(a["slots"]) < 2 or s not in {f"h{k}" for k in range(3, 10)}
            or s in a["slots"] or b["slots"] != {**a["slots"], s: proof["tier"]}):
        raise ValueError("Invalid reward selection evidence")


def apply(row, picks):
    """Keep the original ID and the observation in the immutable trace."""
    if not picks:
        return row
    if picks.keys()-{q["id"] for q in row["actions"] if q["action"] == "reward_window"}:
        raise ValueError("Unknown reward window")
    return dict(row, actions=[
        dict(q, name=picks[q["id"]]["name"], slot=picks[q["id"]]["slot"], action="reward",
             intent="g.reward", flags=["reward_recheck"]) if q["id"] in picks else q for q in row["actions"]])


def recover(root, signature, row, samples, views, get_cap, ui, ranks, get_model):
    result = {}
    for q, hits in candidates(row, samples):
        key = field_id([signature, row["key"], q["id"], hits, digest(Path(__file__))])
        file = Path(root)/(key+".json")
        if file.exists():
            data = json.loads(load(file))
            item = data["item"]
            if data["key"] != field_id([key, item]):
                raise ValueError("Unrelated reward record")
        else:
            item = _read(row, q, hits, get_cap, ui, ranks, get_model)
            save(file, json.dumps(dict(key=field_id([key, item]), item=item), allow_nan=False))
        if item:
            if item["id"] != q["id"] or item["id"] in views:
                raise ValueError("Duplicated selection")
            validate(row, q, item["proof"], item["view"])
            result[item["id"]] = item["proof"]
            views[item["id"]] = item["view"]
    return result
