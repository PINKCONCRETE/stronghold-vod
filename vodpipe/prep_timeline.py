"""A review-only timeline. Keep screen coordinates and local instances separate from engine data."""
from __future__ import annotations

from .prep_gym import decision
from .prep_receipts import identified


def proposal(q, step):
    """A separate interpretation of a drag. Do not alter the original observation."""
    projected = q.get("projection")
    receipt = q.get("receipt")
    if q.get("additional") in ("checkout", "before_roll") or q.get("button_check"):
        projected = decision(q)
    roll = q.get("roll")
    if roll:
        if roll["status"] in ("freeze", "unfreeze"):
            projected = decision(dict(q, action=roll["status"], intent="g.freeze", payment=None))
        elif roll["status"] in ("active", "credit_visible"):
            projected = decision(dict(q, payment=roll.get("payment", "unknown")))
        else:
            return None
    if q.get("pick"):
        projected = decision(dict(q, action="reward", intent="g.reward", name=q["pick"]["name"],
                                  slot=q["pick"]["slot"]))
    if (q["action"] == "buy" and identified(receipt)
            or q["action"] == "uncertain" and receipt and receipt["accepted"]):
        projected = decision(dict(q, action="buy", intent="g.buy", name=receipt["name"],
                                  slot=receipt["slot"], kind_of_card=receipt["kind"]))
    if (q.get("automatic") or step and step.get("verb") == "pair"
            or q.get("additional") in ("quick_sale", "sale_before_roll") and (not step or not step["applied"])
            or step and step["action"] in ("move", "drag", "sell") and not step["applied"]):
        return None
    if step and step["applied"]:
        if step.get("verb") == "item_reorder" or step["basis"] in ("shelf_move", "shelf_swap"):
            projected = decision(dict(q, action="move", intent="g.move", verb="item_reorder", kind_of_card="item",
                                      origin=step["origin"], dest=step["dest"], name=step["name"]))
        elif step["basis"] in ("equipped", "consumed"):
            projected = decision(dict(q, action="equip", intent="g.equip", target_name=step["target"],
                                      name=step["name"], replacement=bool(step.get("replacement"))))
        elif step["action"] in ("move", "drag", "token_move"):
            projected = decision(dict(q, action="move", intent="g.move", verb=step["verb"],
                                      origin=step["origin"], dest=step["dest"], name=step["name"]))
            if step["action"] == "token_move":
                projected["observed"]["providers"] = step["token"]["owners"]
                projected["policy_checks"].append("verify_summon_instance")
        elif step["action"] == "sell" or step["action"] == "sale_window" and step["basis"] == "sale_by_cursor":
            projected = decision(dict(q, action="sell", intent="g.sell", name=step["name"], origin=step["origin"]))
    if projected is None:
        return None
    # Omit full-frame evidence and late UI reads. They live in the linked review.
    observed = {k: v for k, v in projected["observed"].items() if k not in ("equipment", "reorder")}
    if q.get("additional") == "checkout":
        detail = q["proof"]["checkout"]
        observed.update(confirmed_s=detail["covers"][0], immediate=detail["debit"])
    if q.get("additional") == "before_roll":
        observed.update(confirmed_s=q["proof"]["covers"][0], immediate=q["proof"]["debit"])
    if q.get("button_check"):
        if q["button_check"] == "button_ice":
            observed.update(frozen=q["action"] == "freeze", freeze_basis="button_ice",
                            stable_slots=q["proof"]["matching"])
        else:
            observed["ready_basis"] = q["button_check"]
        if q["button_check"] == "direct_lock":
            projected = dict(projected, policy_checks=projected["policy_checks"]+["indirect_ready"])
    if roll and roll.get("toggle"):
        observed.pop("payment", None)
    if roll and roll.get("confirmed_s") is not None:
        observed.update(confirmed_s=roll["confirmed_s"], immediate=roll["debit"])
    if receipt and (identified(receipt) or receipt.get("reward_bridge") and receipt["name"] == q.get("name")):
        if receipt.get("identity_only"):
            projected = dict(projected, policy_checks=projected["policy_checks"]+["shop_balance_review"])
            observed["shop_warnings"] = receipt["reasons"]
        if receipt["proof"]["covers"]:
            observed["confirmed_s"] = receipt["proof"]["covers"][0]
        if receipt.get("immediate"):
            observed["immediate"] = receipt["immediate"]
    if step and step["applied"] and step.get("facing"):
        observed["screen_facing"] = step["facing"]
    if step and step.get("replacement"):
        observed["replaced_name"] = step["replacement"]["lost"]
        observed["replacement_screen_slot"] = step["replacement"]["chosen"]
    result = dict(intent=projected["intent"], missing=projected["missing"],
                  policy_checks=projected["policy_checks"], observed=observed)
    if step and (step.get("aim_check") or {}).get("samples"):
        result["policy_checks"] = [*result["policy_checks"], "verify_release_direction"]
    if step and step.get("bond_use"):
        result["policy_checks"] = [*result["policy_checks"], "verify_bond_target"]
    if step and "peer_from_queue" in step.get("flags", ()):
        result["policy_checks"] = [*result["policy_checks"], "verify_exchange_peer"]
    if step and {"item_from_queue", "unread_item", "item_from_icon"} & set(step.get("flags", ())):
        result["policy_checks"] = [*result["policy_checks"], "verify_item_name"]
    if q.get("board_view"):
        from .prep_coordinates import project
        return project(result, step, q["board_view"])
    return result


def event_time(q, proposed):
    """Use the payment confirmation for a purchase or a verified shop refill.

    The raw observation can be emitted several seconds later. Keep that
    timestamp intact, including for receipts that only recover an identity.
    """
    stamp = q["t_s"]
    if (not proposed or proposed["intent"]["t"] not in ("g.buy", "g.refresh")
            or "shop_balance_review" in proposed.get("policy_checks", [])):
        return stamp
    when = proposed.get("observed", {}).get("confirmed_s")
    if when is None:
        return stamp
    if type(when) not in (int, float) or not q["before_s"] <= when <= q["after_s"]:
        raise ValueError("Confirmation outside shop evidence")
    return when


def order_entries(entries):
    for entry in entries:
        candidate = proposal(entry, entry.get("track"))
        stamp = event_time(entry, candidate)
        if stamp != entry["t_s"]:
            entry["event_s"] = stamp
    entries.sort(key=lambda q: q.get("event_s", q["t_s"]))


def timeline(data):
    """One record per visible event, with references back to the immutable inputs."""
    from .prep_lineage import relations
    for r in data["rounds"]:
        links = relations(r["entries"])
        landings = {v["promotion"]: v for v in r["track"]["landings"]}
        previous = None
        for q in r["entries"]:
            lineage = links.get(q["id"])
            if "lineage" in q and q["lineage"] != lineage:
                raise ValueError("Review and export disagree on event lineage")
            step = q.get("track")
            proposed = proposal(q, step)
            stamp = event_time(q, proposed)
            if q.get("event_s", stamp) != stamp or previous is not None and stamp < previous:
                raise ValueError("Review entries are not in decision order")
            previous = stamp
            if q.get("automatic"):
                kind = "automatic"
            elif proposed:
                kind = "player_candidate"
            else:
                kind = "observation"
            rel = {}
            if q.get("gear_edges"):
                rel["gear_edges"] = q["gear_edges"]
            if q.get("button_check"):
                rel["button_check"] = q["button_check"]
            if q.get("panel_check"):
                rel["panel_check"] = q["panel_check"]
            if q.get("drag_name"):
                rel["drag_name"] = q["drag_name"]
            if q.get("roll"):
                rel["roll"] = q["roll"]
            if q.get("cashout"):
                c = q["cashout"]
                rel["sale_check"] = dict(gain=c["gain"], pointer=c["touch"]["times"], move=c["move"],
                                         votes=c["votes"], slot=c["slot"], panels=c["panels"],
                                         source=c["source"])
                if c.get("refund"):
                    rel["sale_check"].update(refund=c["refund"], purchase=c["purchased"])
            if q.get("sale_continuation"):
                rel["sale_continuation"] = q["sale_continuation"]
            if q.get("reason"):
                rel["reward_reason"] = q["reason"]
            if q.get("pick"):
                rel["pick"] = {k: q["pick"][k] for k in ("slot", "name", "dest")}
            if q.get("reward_link"):
                rel["reward_link"] = q["reward_link"]
            if q.get("supplemental"):
                rel["additional"] = q["supplemental"]
            if q.get("automatic"):
                if q.get("grant_group"):
                    rel["grant_group"] = q["grant_group"]
                    rel["grant"] = None
                else:
                    rel["grant"] = q["proof"].get("grant")
                rel["required"] = q["proof"].get("required")
                if q["proof"].get("sale_draw"):
                    rel["sale_draw"] = q["proof"]["sale_draw"]
                if q["proof"].get("rule"):
                    rel["copy_rule"] = q["proof"]["rule"]
            if q.get("receipt"):
                rc = q["receipt"]
                rel["receipt"] = {k: v for k, v in rc.items() if k != "proof"}
                rel["receipt"].update(confirmation=rc["proof"]["covers"], linked=rc["proof"]["linked"])
            if step:
                v = step.get("evidence") or {}
                if v.get("delayed_purchase"):
                    rel["delayed_purchase"] = v["delayed_purchase"]["result"]
                if v.get("press_glow"):
                    rel["press_glow"] = v["press_glow"]
                if step.get("reorient"):
                    rel["reorient"] = step["reorient"]["result"]
                if step.get("stationary"):
                    rel["stationary"] = step["stationary"]["result"]
                if step.get("hand_landing"):
                    rel["hand_landing"] = step["hand_landing"]["plan"]
                if step.get("bench"):
                    rel["bench"] = step["bench"]["result"]
                if step.get("self_drop"):
                    rel["self_drop"] = step["self_drop"]["result"]
                if step.get("token"):
                    rel["token"] = step["token"]
                if step.get("plaque_check"):
                    link = step["plaque_check"]
                    rel["plaque_check"] = dict(link["plan"], times=[f["t"] for f in link["votes"]])
                if step.get("aim_check"):
                    hit = step["aim_check"]
                    rel["aim_check"] = dict(hit["result"], prior=hit["prior"])
                if v.get("rapid_receipt"):
                    rel["rapid_receipt"] = v["rapid_receipt"]
                if step.get("basis") == "paired_swap":
                    hits = v["paired_title"]["hits"]
                    rel["paired_title"] = dict(source=hits[0]["anchor"]["id"], times=[h["t"] for h in hits])
                if step.get("settled"):
                    hit = step["settled"]
                    rel["settled"] = dict(hit["plan"], method=hit["method"], times=[f["t"] for f in hit["after"]])
                if step.get("guard"):
                    rel["guard"] = {k: v for k, v in step["guard"].items() if k not in ("before", "after", "samples")}
                    for side in ("before", "after"):
                        rel["guard"][side] = [f["t"] for f in step["guard"][side]]
                if step.get("rack"):
                    rel["rack"] = step["rack"]["result"]
                if step.get("item_source"):
                    rel["item_source"] = step["item_source"]
                if step.get("source_review"):
                    rel["source_review"] = step["source_review"]["result"]
                if step.get("item_followup"):
                    rel["item_followup"] = step["item_followup"]["result"]
                if step.get("source_part"):
                    rel["source_part"] = step["source_part"]
                if step.get("item_landing"):
                    rel["item_landing"] = step["item_landing"]["plan"]
                if step.get("bond_use"):
                    proof = step["bond_use"]
                    rel["bond_use"] = dict(first=proof["group"]["first"], result=proof["result"])
                if step.get("forge"):
                    rel["gear_merge"] = step["forge"]["hit"]
                if q.get("item_issue"):
                    rel["item_issue"] = q["item_issue"]
                if q.get("replace_mark"):
                    rel["replace_mark"] = q["replace_mark"]
                if q.get("additional"):
                    rel["additional"] = q["additional"]
                    if q["additional"] == "quick_sale":
                        rel["income"] = q["proof"]["quick"]["gain"]
                        rel["received"] = q["proof"]["quick"]["reward"]
                        if q["proof"]["quick"].get("field"):
                            rel["field_sale"] = dict(slot=q["origin"], panels=q["proof"]["panels"],
                                                     poses=q["proof"]["quick"]["votes"])
                    if q["additional"] == "checkout":
                        detail = q["proof"]["checkout"]
                        rel["checkout"] = dict(slot=detail["slot"], paid=detail["debit"]["paid"],
                                               confirmation=detail["covers"],
                                               sold=[v["t"] for v in detail["sold"]])
                    if q["additional"] == "before_roll":
                        rel["checkout"] = dict(slot=q["slot"], paid=q["proof"]["debit"]["paid"],
                                               confirmation=q["proof"]["covers"],
                                               transition=q["proof"]["transition"],
                                               sold=q["proof"]["debit"]["times"][2:])
                if (step.get("evidence") or {}).get("shared"):
                    rel["shared"] = step["evidence"]["shared"]
                if (step.get("evidence") or {}).get("fringe"):
                    rel["diamond"] = step["evidence"]["fringe"]["slot"]
                rel.update({k: step[k] for k in ("applied", "basis", "ref", "peer", "target_ref", "name",
                       "other", "target", "verb", "origin", "dest", "return_to", "facing", "pair",
                       "names", "sources", "promotion", "gap", "flags", "effective_s",
                        "replaced_ref", "replacement", "use_receipt", "overflow_return", "detail_name",
                        "title_hint", "elite_visual") if k in step})
                if q["id"] in landings:
                    rel["landing"] = landings[q["id"]]
            yield dict(schema=1, profile=data["profile"], game=data["game"], round=r["n"],
                       trace_key=r["trace"], ledger_key=r["track"]["key"], id=q["id"],
                       before_s=q["before_s"], t_s=q["t_s"], event_s=stamp, after_s=q["after_s"],
                       kind=kind, action=q.get("raw_action", q["action"]),
                       original_intent=q.get("raw_intent", q.get("intent")),
                       original_flags=q.get("raw_flags", q["flags"]), flags=q["flags"],
                       parent=q.get("parent"), cause=q["proof"].get("cause"), lineage=lineage,
                       evidence=q["evidence"],
                       proposal=proposed, track=rel or None, reviewed=False)
