"""Review projection of human decisions, deliberately independent of policy IDs."""
from __future__ import annotations

from .prep_actions import INTENTS
from .prep_loadout import effective_action


def decision(q):
    """Never substitute a tile, hand position or display name for a server UID."""
    op = q["action"]
    if op not in INTENTS or q.get("automatic") or q.get("intent") != INTENTS[op]:
        return None
    kind = INTENTS[op]
    data = dict(t=kind)
    missing, limitations = [], []
    if kind == "g.buy":
        data["slot"] = q["slot"]
        if q["slot"] == 5:
            limitations.append("uses_extra_shop_choice")
    elif kind == "g.ready":
        data["ready"] = q["ready"]
        if not q["ready"]:
            limitations.append("cancel_ready")
    elif kind == "g.move":
        missing.append("uid")
        dest = q.get("dest")
        if dest and dest.startswith("t") and q.get("verb") == "item_reorder":
            if dest not in ("t0", "t1", "t2", "t3", "t4"):
                raise ValueError("Invalid temporary item slot")
            data["to"] = dict(area="temp", idx=int(dest[1:]))
            limitations.append("equipment_row_reorder")
        elif dest and dest.startswith("h"):
            data["to"] = dict(area="hand", idx=int(dest[1:]))
            limitations.append("hand_reorder_or_swap" if q.get("verb") == "reorder"
                               else "check_first_free_hand_slot")
        else:
            # Screen columns can be mirrored, and the native field has a
            # different origin. An aim marker alone is not a direction.
            missing.extend(["to", "dir"])
    elif kind in ("g.sell", "g.destroy"):
        missing.append("uid")
    elif kind == "g.equip":
        missing.extend(["itemUid", "targetUid"])
        if q.get("replacement"):
            missing.append("replaceUid")
            limitations.append("explicit_replacement")
    elif kind in ("g.reward", "g.choice", "g.commandChoice", "g.offer"):
        if q.get("slot") is not None:
            data["idx"] = q["slot"]
        else:
            missing.append("idx")
        if kind == "g.commandChoice":
            missing.append("choiceId")
        elif kind == "g.offer":
            missing.extend(["offerId", "pluginId", "seq"])
    elif kind == "g.command":
        missing.extend(["effectId", "target"])
    elif kind == "g.band":
        if q.get("band_id"):
            data["bandId"] = q["band_id"]
        else:
            missing.append("bandId")
    return dict(id=q["id"], t_s=q["t_s"], before_s=q["before_s"], after_s=q["after_s"],
                intent=data, missing=missing, policy_checks=limitations, flags=q["flags"],
                observed={k: q[k] for k in ("action", "origin", "dest", "verb", "name", "target_name",
                                            "kind_of_card", "options", "payment", "from_level", "to_level",
                                            "panel", "screen_slot", "screen_names")
                          if k in q}, reviewed=False)


def journal(rows, equipment=()):
    details = {}
    for r in equipment:
        key = r["trace_key"]
        if key in details:
            raise ValueError("Duplicate equipment trace")
        details[key] = {v["id"]: v for v in r["items"]}
    for row in rows:
        if details and row["key"] not in details:
            raise ValueError("Stale equipment observations")
        for q in row["actions"]:
            gear = details.get(row["key"], {}).get(q["id"])
            q = effective_action(q, gear)
            if q["action"] == "equip" and gear and gear.get("dialog"):
                q = dict(q, replacement=True, flags=sorted(set(q["flags"]+gear["flags"])))
            item = decision(q)
            if item:
                if q["action"] == "equip" and gear:
                    item["observed"]["equipment"] = {k: gear[k] for k in ("hover", "dialog", "later", "loadout")
                                                    if gear.get(k)}
                if q.get("verb") == "item_reorder":
                    item["observed"]["reorder"] = gear["reorder"]
                yield dict(schema=1, source=row["source"], game=row["game"], round=row["round"],
                           trace_key=row["key"], **item)
