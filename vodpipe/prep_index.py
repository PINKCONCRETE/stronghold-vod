"""Create a local review inbox from synchronized, same-version review pages."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
from urllib.parse import quote

from .io import field_id, load, records, save, valid_id
from .prep_timeline import timeline


def _href(path, root):
    relative = Path(os.path.relpath(path, root)).as_posix()
    return quote(relative, safe="/")


def _read(path):
    # Read the review's data island as JSON. Never run page code or follow the video link.
    page = load(path)
    _, sep, body = page.partition('<script type="application/json" id="data">')
    text, close, _ = body.partition("</script>")
    if not sep or not close:
        raise ValueError("Missing offline review data")
    data = json.loads(text)
    g = data["game"]
    if (data["schema"] != 1 or type(g) is not int or g < 1 or not data["rounds"]
            or data["profile"] != field_id(data["rounds"])
            or any("track" not in r for r in data["rounds"])):
        raise ValueError("Not a synchronized ledger review")
    if path.name == "ledger.html":
        source = path.with_name("prep_timeline.jsonl")
    elif path.name == f"ledger-game-{g}.html":
        source = path.with_name(f"prep_timeline-{g}.jsonl")
    else:
        raise ValueError("Expected the original per-game or batch ledger filename")
    events = records(source)
    if events != list(timeline(data)):
        raise ValueError("Stale timeline. Rebuild with prep-review --ledger --timeline")
    return data, events, source


def _tags(q):
    """One event can answer multiple review questions. Counts are not additive."""
    a = q["action"]
    t = q["track"] or {}
    applied = t.get("applied")
    b = t.get("basis")
    if a == "token_move":
        yield "tokenMove"
        if (t.get("token") or {}).get("aim"):
            yield "tokenFacing"
    elif a == "token_panel":
        yield "tokenCheck"
    if q["proposal"]:
        yield q["proposal"]["intent"]["t"]
        view = q["proposal"].get("observed", {}).get("board_view")
        if view and a == "token_move":
            yield "tokenBoard"
        elif view:
            yield "boardCell"
            if view["mirrored"]:
                yield "mirroredBoard"
            if "dir" in q["proposal"]["missing"]:
                yield "noBoardDir"
    if "custom_tier" in t.get("flags", ()):
        yield "customTier"
    if t.get("button_check"):
        yield {"button_recheck": "briefReady", "direct_lock": "directReady", "button_ice": "ice",
               "lock_only": "lockOnly"}[t["button_check"]]
    if t.get("panel_check"):
        yield "panelRestore"
    if t.get("gear_merge"):
        yield "gearMerge"
    if t.get("plaque_check"):
        yield "plaqueCheck"
    if t.get("press_glow"):
        yield "handGlow"
    if t.get("reorient"):
        yield "selfAim"
    if t.get("stationary"):
        yield "stationary"
    if t.get("additional") == "brief_hand":
        yield "briefHand"
    if (t.get("rack") or {}).get("contact"):
        yield "pocketCheck"
    if "gear_history_gap" in t.get("flags", ()):
        yield "gearGap"
    if t.get("gear_edges"):
        yield "gearEdge"
    if t.get("aim_check"):
        yield "aimCheck"
        if t["aim_check"].get("method") == "swipe" or t["aim_check"].get("faded"):
            yield "releasePath"
        if t["aim_check"]["conflict"]:
            yield "aimClash"
    if "delayed_equipment" in t.get("flags", ()):
        yield "delayedGear"
    if "ready_series" in q.get("flags", ()):
        yield "readySeries"
    if (q.get("proposal") or {}).get("observed", {}).get("action") == "unfreeze":
        yield "unfreeze"
    if (q.get("proposal") or {}).get("intent", {}).get("ready") is False:
        yield "cancelReady"
    receipt = t.get("receipt") or {}
    if receipt:
        yield "shopCheck"
        if receipt.get("identity_only"):
            yield "buyName"
            yield "buyBalance"
        elif receipt["accepted"]:
            yield "buyRecovered" if receipt["recovered"] else "buyName"
        elif receipt["linked"]:
            yield "linkedBuy"
    if t.get("additional") in ("shop_promotion", "copier_promotion", "reward_promotion", "radio_promotion",
                               "sale_promotion"):
        yield "bonus"
    elif t.get("additional") == "checkout":
        yield "checkout"
    elif t.get("additional") == "before_roll":
        yield "beforeRoll"
    elif t.get("additional") in ("quick_sale", "sale_before_roll"):
        yield "quickSale"
    elif t.get("additional") or t.get("diamond") or t.get("shared"):
        yield "recheck"
    if t.get("grant_group") or (t.get("reward_link") or {}).get("reason") == "promotion_group":
        yield "queued"
    if (t.get("reward_link") or {}).get("reason") == "sale_bonus":
        yield "onSale"
    if t.get("reward_link"):
        yield "rewardLink"
    if t.get("field_sale"):
        yield "fieldSale"
    if t.get("bond_use"):
        yield "bondUse"
    if "peer_from_queue" in t.get("flags", ()):
        yield "crossedHand"
    if (t.get("rack") or {}).get("drop"):
        yield "shelfDrop"
    if (t.get("rack") or {}).get("item_icon"):
        yield "itemIcon"
    if t.get("use_receipt"):
        yield "useReceipt"
    if t.get("detail_name"):
        yield "dragTitle"
    if t.get("hand_landing"):
        yield "handLanding"
    if (t.get("rack") or {}).get("detail"):
        yield "itemDetail"
    if (t.get("reward_link") or {}).get("modal"):
        yield "resumed"
    if (t.get("reward_link") or {}).get("used"):
        yield "coupon"
    if (q.get("lineage") or {}).get("inferred") and a == "promote":
        yield "inferredMerge"
    if t.get("roll"):
        yield "roll"
        if t["roll"].get("context"):
            yield "rollContext"
        state = t["roll"]["status"]
        if state in ("uncertain", "credit_visible"):
            yield "rollCost"
        elif state != "active":
            yield "notRoll"
        if t["roll"].get("possible_grant"):
            yield "possibleCredit"
    if t.get("pick"):
        yield "browsed"
    if (a == "reward" or t.get("pick")) and (
            (q.get("lineage") or {}).get("mode") == "unbound"
            or (t.get("reward_link") or {}).get("reason", t.get("reward_reason")) in (
                "unbound_chess_offer", "insufficient_copies", "unknown_offer")):
        yield "unknownReward"
    if a in ("move", "drag"):
        yield "motion"
        if t.get("guard"):
            yield "guard"
        if t.get("settled"):
            yield "settled"
            if b == "returned_shield":
                yield "guard"
            if b == "overflow_move":
                yield "overflowUnit"
        if b in ("hand_exchange", "hand_refilled"):
            yield "handDrop"
        if b in ("pointed_swap", "pointed_landing", "directed_swap") or "rechecked_outline" in t.get("flags", []):
            yield "pointedMove"
        if a == "move":
            yield "original"
        if applied and t.get("verb") == "pair":
            yield "pair"
        elif applied:
            yield "linked"
            if a == "drag":
                yield "rescue"
            if t.get("verb") in ("turn", "swap"):
                yield t["verb"]
        elif b in ("reselected", "held", "unchanged"):
            yield "idle"
        elif b == "same_position":
            yield "inplace"
        else:
            yield "loose"
    if a == "promote":
        yield "promotion"
        landing = t.get("landing")
        if not landing:
            yield "pending"
        elif landing["basis"] != "pose":
            yield "indirect"
        else:
            yield "pose"
            if "hand_match" in landing.get("proof", {}):
                yield "handMerge"
    if a in ("sell", "sale_window") and applied:
        yield "sold"
    if a == "sell" and not applied:
        if b == "sale_retained":
            yield "saleKept"
        else:
            yield "continuedSale" if t.get("sale_continuation") else "unboundSale"
    if b == "paired_swap":
        yield "pairedSwap"
    if t.get("rapid_receipt") and a in ("sell", "sale_window"):
        yield "rapidSale"
    if b in ("sale_shield", "sale_popup_loss", "sale_on_receipt"):
        yield "salePrior"
    if (a == "uncertain" or t.get("delayed_purchase")) and b in ("hand_gain", "shelf_gain") and applied:
        yield "receiptSlot"
    if a in ("sell", "sale_window") and applied and (b in ("sale_held", "sale_edge", "sale_overlap",
                                                            "sale_sequence") or "split_income" in t.get("flags", [])):
        yield "salePrior"
    if a == "sale_window" and applied:
        yield "cursorSale"
    if a == "sale_window" and not applied:
        yield "possible"
    if a in ("equip", "item_drag"):
        yield "item"
        rack = t.get("rack", {})
        follow = t.get("item_followup") or {}
        if ("folded_shelf" in t.get("flags", []) or follow.get("layout") == 527
                or (t.get("replacement") or {}).get("check", {}).get("layout") == 527):
            yield "wideTray"
        if rack:
            yield "rack"
        if rack.get("kind") == "cross":
            yield "cross"
        if any(v.get("kind") == "consume" for v in (rack, follow, t.get("source_review") or {})):
            yield "usedEffect"
        if t.get("replace_mark") or follow.get("dialog", {}).get("mark"):
            yield "redButton"
        confirmation = (t.get("replacement") or {}).get("check", {})
        if confirmation.get("banner") or confirmation.get("refill"):
            yield "refillBanner"
        if rack.get("kind") == "gain" and not rack["hover"]:
            yield "barTarget"
        if rack.get("brief") or follow.get("brief"):
            yield "briefGear"
        if t.get("item_source"):
            yield "itemSource"
        if t.get("source_review"):
            yield "sourceReview"
        if t.get("item_followup"):
            yield "itemFollowup"
        if b == "item_continuation":
            yield "sourcePart"
        elif b == "rack_steady":
            yield "steadyGear"
        elif not applied:
            yield "unknownGear"
            if t.get("item_issue"):
                yield t["item_issue"]["group"]
        elif b in ("shelf_move", "shelf_swap"):
            yield "trackedTemp"
        elif b in ("equipped", "consumed"):
            yield "trackedGear"
    if t.get("gap"):
        yield "discontinuity"
    if "name_from_panel" in t.get("flags", []):
        yield "panelName"
    if "same_tier_refill" in t.get("flags", []):
        yield "refill"
    if "high_ground_target" in t.get("flags", []):
        yield "upper"
    if "replacement_unconfirmed" in q.get("flags", []) or (t.get("item_followup") or {}).get("dialog"):
        yield "replace"
    if t.get("replacement"):
        yield "changedGear"
    if "direction_conflict" in t.get("flags", []):
        yield "conflict"
    if a == "uncertain" and not receipt.get("accepted") and not receipt.get("linked"):
        yield "uncertain"
    if a == "buy" and not (q.get("proposal") or {}).get("observed", {}).get("name"):
        yield "unread"
    if q["kind"] == "observation":
        yield "clue"


def _compact(q, raw):
    t, prop = q["track"] or {}, q.get("proposal") or {}
    seen = prop.get("observed", {})
    loc = t.get("landing") or {}
    receipt = t.get("receipt") or t.get("checkout") or {}
    shop = {k: v for k, v in receipt.items() if k in ("slot", "price", "paid")}
    if receipt.get("immediate"):
        shop["paid"] = receipt["immediate"]["paid"]
    return dict(n=q["round"], id=valid_id(q["id"]), t=q.get("event_s", q["t_s"]), a=q["action"], tags=list(_tags(q)),
                name=t.get("name") or raw.get("name") or seen.get("name") or (t.get("receipt") or {}).get("name"),
                shop=shop, roll=(t.get("roll") or {}).get("status"),
                issue=("仅标题 · "+t["title_hint"]["name"]+"，未确认操作" if t.get("title_hint")
                       else (t.get("item_issue") or {}).get("reason")),
                other=t.get("other") or t.get("target") or raw.get("target_name"),
                replaced=(t.get("replacement") or {}).get("lost"),
                src=t.get("origin") or raw.get("origin"), dest=t.get("dest") or raw.get("dest") or loc.get("slot"),
                facing=t.get("facing"), verb=t.get("verb"), basis=t.get("basis"), landing=loc.get("basis"),
                ref=t.get("ref"), level=[raw.get("from_level"), raw.get("to_level")] if q["action"] == "upgrade" else None,
                intent=prop.get("intent", {}).get("t"), missing=prop.get("missing", []))


def _describe(root, path, data, events, source, separate):
    opening, links, sections = Counter(), [], []
    seen = set()
    for r in data["rounds"]:
        if type(r["n"]) is not int or r["n"] < 1 or r["n"] in seen:
            raise ValueError("Unexpected or repeated round")
        seen.add(r["n"])
        track = r["track"]
        if track["opening"] is None:
            opening["skipped"] += 1
        for s in track["opening"] or ():
            opening[s["status"]] += 1
            differs = (s["facing"] and s["observed_facing"] and s["facing"] != s["observed_facing"])
            if differs:
                opening["shield" if s["shield"] else "direction"] += 1
            if s["status"] != "match" or differs:
                relevant = [x for x in r["entries"] if x.get("track") and
                            (s["ref"] and x["track"].get("ref") == s["ref"]
                             or x["track"].get("dest") == s["slot"])]
                event = (relevant or r["entries"] or [None])[-1]
                links.append(dict(n=r["n"], id=valid_id(event["id"]) if event else None,
                                  status=s["status"], slot=s["slot"], name=s["predicted"],
                                  observed=s["observed"], facing=s["facing"], actual=s["observed_facing"],
                                  shield=s["shield"]))
        sections.extend(r["entries"])
    compact = [_compact(q, raw) for q, raw in zip(events, sections, strict=True)]
    if len({(q["n"], q["id"]) for q in compact}) != len(compact):
        raise ValueError("Repeated review event")
    return dict(game=data["game"], separate=separate, rounds=sorted(seen), profile=data["profile"],
                page=_href(path, root), file=_href(source, root), opening=opening, checks=links, events=compact)


def build(out, pages, *, separate=()):
    root = Path(out).resolve()
    parts, events = {}, {}
    aside = set(separate)
    for f in pages:
        path = Path(f).resolve()
        data, rows, source = _read(path)
        g = data["game"]
        if g in parts:
            raise ValueError("Each game must use a unique number")
        parts[g] = _describe(root, path, data, rows, source, g in aside)
        events[g] = rows
    if not parts or aside-parts.keys() or not parts.keys()-aside:
        raise ValueError("Select existing comparison games and at least one main game")
    ordered = sorted(parts, key=lambda g: (g in aside, g))
    # file:// origins cannot reliably download sibling files. Use the same bytes
    # for the local export and the offline Blob, without any fetch requests.
    archive = {g: "".join(json.dumps(q, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
                          for q in events[g]) for g in ordered}
    content = json.dumps(dict(games=[parts[g] for g in ordered], archive=archive),
                         ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    content = content.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    page = root/"prep-index.html"
    template = load(Path(__file__).with_name("prep-index.html"))
    save(root/"prep_timeline.all.jsonl", "".join(archive.values()))
    save(page, template.replace("/*INPUT*/", content))
    return page
