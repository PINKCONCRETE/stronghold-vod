"""Join decisions and automatic effects inside a single preparation round."""
from __future__ import annotations

from collections import defaultdict


def _time(q):
    return q.get("event_s", q["t_s"])


def _review(q):
    p = q.get("proof") or {}
    if p.get("sale_draw"):
        return "sale_draw"
    if p.get("radio_s") is not None:
        return "radio_draw"
    if p.get("rule") in ("observed", "observed_hand"):
        return "observed_rule"


def relations(entries):
    """Return effective links while preserving each original trace pointer separately.

    A repeated panel contributes a single outgoing edge to the final selection.
    In a group every member can be reached from either grant. No pair is implied.
    """
    nodes = {q["id"]: q for q in entries}
    if len(nodes) != len(entries):
        raise ValueError("Duplicate event in one round")
    edges = defaultdict(dict)
    children = defaultdict(list)
    segments = defaultdict(list)
    groups = defaultdict(list)
    for key, q in nodes.items():
        p = q.get("proof") or {}
        if q.get("automatic"):
            source = p.get("cause")
            if not source:
                raise ValueError("Automatic event is missing its source")
            info = dict(parents=[source], reason=p.get("source"), mode="direct")
            if review := _review(q):
                info["inferred"] = review
            if q.get("grant_group"):
                info["group"] = q["grant_group"]
        elif q["action"] in ("reward", "reward_window"):
            link = q.get("reward_link") or {}
            chosen = q["action"] == "reward" or q.get("pick")
            parent = link.get("parent", q.get("parent"))
            group = link.get("parents") or []
            if group and (parent or len(group) != 2 or len(set(group)) != 2):
                raise ValueError("Ambiguous promotion group has an assigned parent")
            parents = group or ([parent] if parent else [])
            info = dict(parents=parents, reason=link.get("reason", q.get("reason")),
                        mode="group" if group else "direct" if parent else "unbound",
                        offer=link.get("offer", key), pick=link.get("pick", key if chosen else None),
                        parts=link.get("parts", 1))
            if bool(chosen) != (info["pick"] == key):
                raise ValueError("Inconsistent reward selection")
            segments[info["offer"]].append(key)
            if group:
                if info["reason"] != "promotion_group" or not chosen:
                    raise ValueError("Incomplete promotion group")
                groups[tuple(group)].append(key)
        else:
            continue
        edges[key].update(info)
        for upstream in info["parents"]:
            source = nodes.get(upstream)
            if (source is None or upstream == key or _time(source) > max(
                    _time(q), (q.get("track") or {}).get("effective_s") or _time(q))):
                raise ValueError("Missing or misordered cause in preparation round")
            if q.get("automatic"):
                if source.get("automatic"):
                    raise ValueError("Expected an action before an automatic promotion")
            elif info["reason"] in ("promotion", "reprise_extra", "promotion_group"):
                if not source.get("automatic") or source["action"] != "promote":
                    raise ValueError("Recruitment without a promotion")
                if review := _review(source):
                    edges[key]["inferred"] = review
            elif (info["reason"] == "sale_bonus" and source["action"] not in ("sell", "sale_window")
                  or info["reason"] == "item_offer" and source["action"] not in ("item_drag", "equip")):
                raise ValueError("Unexpected source of a special offer")
            if q.get("automatic") or key == (info["pick"] or info["offer"]):
                children[upstream].append(key)
    for start, parts in segments.items():
        if start != parts[0]:
            raise ValueError("Unrelated head of a split reward")
        head = edges[start]
        if (len(parts) != head["parts"] or head["pick"] and head["pick"] != parts[-1]
                or any(edges[k] != head for k in parts)):
            raise ValueError("Inconsistent split reward references")
    for parents, grants in groups.items():
        if len(grants) != 2 or any(edges[k].get("group") != list(parents) for k in parents):
            raise ValueError("Unmatched group of promotion grants")
    for key, ids in children.items():
        edges[key]["children"] = ids
    for k, q in nodes.items():
        if q.get("grant_group") and tuple(q["grant_group"]) not in groups:
            raise ValueError("A grouped promotion lost its grants")
        if not q.get("automatic") or q.get("grant_group"):
            continue
        grant = q["proof"].get("grant")
        if grant and (grant not in nodes or edges[grant].get("parents") != [k]):
            raise ValueError("Promotion and grant disagree")
    return dict(edges)
