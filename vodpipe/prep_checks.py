"""Validate the optional roster stream and expose its timed evidence for review."""
from __future__ import annotations

from . import prep_settled
from .board_context import checked_time
from .io import field_id
from .prep_contacts import window
from .prep_ledger import _check_slots, _key, _ordered
from .prep_loadout import effective_action
from .prep_timeline import proposal
from .prep_titles import category, supported
from .prep_targets import resolve as hover_target
from .prep_trays import origin as tray_origin
from .prep_replace import selection
from .prep_receipts import identified, validate as check_receipt


def _times(times, start, end):
    if (any(not start <= checked_time(t) <= end for t in times)
            or times != sorted(set(times))):
        raise ValueError("Unordered or out-of-window ledger evidence")


def _link(step, event, row, until, extra):
    if (event["id"], event["t_s"], event["action"]) != (step["id"], step["t_s"], step["action"]):
        raise ValueError("Ledger step is not for this action")
    _check_slots(step["before"])
    _check_slots(step["after"])
    view = step["evidence"]
    if not view:
        if event["action"] != "promote":
            raise ValueError("Missing ledger view")
        return
    start, stop = window(event)
    if glow := view.get("press_glow"):
        levels = glow["levels"]
        if (event["action"] != "drag" or not event.get("name") or event["proof"].get("name_frames", 0) < 2
                or not .085 <= start-glow["t"] <= .16
                or any(view[k].get("camera") != "folded" or len(view[k]["times"]) < 3
                       for k in ("before", "after"))
                or not 0 < glow["t"]-view["before"]["times"][-1] <= .16
                or len(levels) != 10 or not all(type(v) is int and 0 <= v <= 100 for v in levels)
                or sum(v >= 35 for v in levels) < 4 or max(levels[7:9]) < 80 or min(levels[:2]) > 10):
            raise ValueError("Invalid folded hand highlight")
        extra.append(["备战区拖起高亮", glow["t"]])
    press = view.get("press")
    if press:
        _times(press["times"], max(row["start"]-.05, start-.36), start)
        if (event["action"] not in ("move", "drag") or len(press["times"]) < 2 or
                [h["t"] for h in press["hits"]] != press["times"]):
            raise ValueError("Invalid pointer dwell")
        extra.append(["指针起点", press["times"][-1]])
    prior = view.get("receipt_prior", {})
    if prior:
        _times(prior["times"], max(row["start"]-.05, start-4.65), start)
        if "receipt_from_queue" in step["flags"]:
            extra.append(["此前备战区", prior["times"][-1]])
    sale = view.get("exit")
    if sale:
        if event["action"] not in ("sell", "sale_window"):
            raise ValueError("Unexpected sale evidence")
        panels = event["proof"]["panels"]
        first = min(panels, default=stop)
        for k, lo, hi in (("before", max(row["start"]-.05, first-.66), first),
                          ("after", stop, min(row["t"], until, stop+.69))):
            times = sale[k]["times"]
            _times(times, lo, hi)
            if times:
                extra.append(["离开前" if k == "before" else "离开后", times[-1]])
        hits = [p["t"] for p in sale["dialog"]]
        if not set(hits).issubset(panels):
            raise ValueError("Seller panel from another transaction")
        _times(hits, first, stop)
        if hits:
            extra.append(["末次出售框", hits[-1]])
        if sale.get("later"):
            at = sale["later"]
            _times([at["start"], at["t"]], stop, min(until, stop+1.3))
            extra.append(["原格新人", at["t"]])
    if view.get("hover"):
        hover = view["hover"]
        samples = hover["samples"]
        if event["action"] not in ("item_drag", "equip") or hover_target(samples, event) != hover:
            raise ValueError("Invalid resampled equipment target")
        _times([v["t"] for v in samples], max(row["start"]-.05, start-.018), min(stop+.045, row["t"]))
        extra.append(["高台悬停" if hover["high"] else "末帧悬停", hover["t"]])
    if view.get("pockets"):
        p = view["pockets"]
        if event["action"] not in ("item_drag", "equip"):
            raise ValueError("Unexpected pocket evidence")
        for side, label in (("before", "目标装备格 · 前"), ("after", "目标装备格 · 后")):
            shots = p[side]
            stamps = [f["t"] for f in shots]
            if (any(f["slot"] != p["slot"] for f in shots) or not set(stamps).issubset(view[side]["times"])
                    or len(stamps) != len(set(stamps))):
                raise ValueError("Equipment samples belong to another target or drag")
            if stamps:
                extra.append([label, stamps[-1]])
    if view.get("tray"):
        tray = view["tray"]
        if not view.get("pockets"):
            raise ValueError("Tray evidence has no equipment pocket")
        for side in ("before", "after"):
            times = [p[side] for p in tray["pairs"]]
            if (not set(times).issubset(view[side]["times"]) or times != sorted(set(times))
                    or any(len(p["icons"]) != 5 for p in tray["pairs"])):
                raise ValueError("Tray samples belong to a different event")
        press = tray.get("press")
        if press:
            _times(press["times"], max(row["start"]-.05, start-.36), start)
            layout = view["before"]["layout"]
            if not layout or tray_origin(layout, press["hits"], start) != press:
                raise ValueError("Invalid item origin")
            extra.append(["物品栏起点", press["times"][-1]])
    if view.get("replacement"):
        detail = view["replacement"]
        frames = detail["samples"]
        _times([f["t"] for f in frames], stop, min(until, detail["until"], row["t"]))
        choice = selection(frames)
        if choice:
            extra.append(["最后停留的替换键", choice["times"][-1]])
        change = step.get("replacement")
        if change and not change.get("check"):
            stamps = change["after"]
            _times(stamps, stop, min(detail["until"], until))
            if (not choice or choice["idx"] != change["chosen"] or choice["times"] != change["pointer"]
                    or len(stamps) < 2 or step.get("effective_s") != stamps[1] or stamps[0] <= choice["times"][-1]
                    or not set(stamps).issubset({s["t"] for s in frames if s.get("slot") == step["dest"]})
                    or any(step[k] != change[k] for k in ("ref", "target_ref", "origin", "dest", "target"))):
                raise ValueError("Inconsistent replacement outcome")
            extra.append(["替换后装备格", stamps[1]])
    elif step.get("replacement") and not step.get("item_followup"):
        raise ValueError("Replacement without a dialog")
    if step.get("gap"):
        gap = step["gap"]
        _times([gap["start"], gap["t"]], row["start"]-.05, until)
        extra.extend([["断点起始", gap["start"]], ["断点复查", gap["t"]]])
    for side, label in (("before", "队列前帧"), ("after", "队列后帧")):
        values = view[side]
        stamps = values["times"]
        _times(stamps, row["start"]-.05 if side == "before" else stop, start if side == "before" else until)
        if not stamps:
            if values["names"] or values["slots"]:
                raise ValueError("Ledger slots without timestamps")
            continue
        if side == "before" and stamps[-1] >= start or side == "after" and stamps[0] <= stop:
            raise ValueError("Ledger frame overlaps the action")
        for k, p in values["names"].items():
            if k not in values["slots"] or not p["times"] or not set(p["times"]).issubset(stamps):
                raise ValueError("Ledger pose on a different slot or timestamp")
        extra.append([label, stamps[-1]])
    cue = view.get("compass", {})
    if view.get("late_outline") or "rechecked_outline" in step["flags"]:
        from . import prep_late_outline
        prep_late_outline.validate(event, step)
    if step.get("basis") in ("hand_exchange", "hand_refilled"):
        from . import prep_hand_drop
        prep_hand_drop.validate(event, step)
        extra.extend([["备战原格", view["before"]["times"][-1]], ["上场后原格", view["after"]["times"][-1]]])
    if step.get("basis") in ("directed_swap", "pointed_landing", "pointed_swap"):
        from . import prep_exchange
        direct = step["basis"] == "directed_swap"
        swap = step["basis"] != "pointed_landing"
        path = dict(origin=step["origin"] if direct else None, dest=step["dest"], applied=False, flags=[],
                    basis="unconfirmed_swap" if direct else "missing_name")
        result = prep_exchange.confirm(event, view, step["before"], path)
        if (not step["applied"] or result["basis"] != step["basis"] or step["verb"] != result["verb"]
                or result["name"] != step["name"] or result["other"] != step["other"]
                or result["origin"] != step["origin"] or step["before"][step["origin"]]["ref"] != step["ref"]
                or swap and step["after"][step["origin"]]["ref"] != step.get("peer")
                or not swap and step["origin"] in step["after"]
                or step["after"][step["dest"]]["ref"] != step["ref"]):
            raise ValueError("Uncorroborated board transfer")
        extra.extend([["移动前两格", view["before"]["times"][-1]], ["移动后两格", view["after"]["times"][-1]]])
    if view.get("exchange"):
        from . import prep_exchange
        match = view["exchange"]
        if not prep_exchange.valid(event, view, match):
            raise ValueError("Invalid exchange match")
        extra.extend([["互换前局部模板", match["before"][-1]], ["互换后局部模板", match["after"][-1]]])
    if view.get("fringe"):
        from . import prep_fringe
        prep_fringe.validate(event, view)
        for check in view["fringe"]["filled"]:
            extra.append(["边缘费用牌", check["hits"][-1]["t"]])
    for key, title in (("prompts", "方向亮边"), ("arrows", "落地箭头"), ("prior", "原朝向")):
        marks = cue.get(key, [])
        times = [m[0] for m in marks]
        if times:
            _times(times, row["start"]-.05, until if key == "arrows" else row["t"])
            if key == "prior" and times[-1] >= start or key == "arrows" and times[0] <= stop:
                raise ValueError("Ledger arrow on the wrong side of release")
            extra.append([title, times[-1]])
    for key, times, lo, hi in (
            ("方向框轮廓", cue.get("outline", []), row["start"]-.05, row["t"]),
            ("单字字形", [p["t"] for p in view.get("letter", {}).get("samples", [])], start-.05, stop+.05),
            ("同名卡仍在", [p["t"] for p in view.get("retained", [])], stop, until),
            ("多帧姿态", view.get("repeat", {}).get("times", []), row["start"]-.05, until)):
        if times:
            _times(sorted(set(times)), lo, hi)
            extra.append([key, times[-1]])
    appearance = view.get("appearance_times", {})
    for side, times in appearance.items():
        if not times or side not in ("before", "after"):
            raise ValueError("Missing template comparison frames")
        _times(times, start-.65 if side == "before" else stop, start if side == "before" else min(stop+.65, until))
        extra.append(["外观比对前帧" if side == "before" else "外观比对后帧", times[-1]])
    for value in view.get("changes", {}).values():
        if (value["before"] not in appearance.get("before", view["before"]["times"]) or
                value["after"] not in appearance.get("after", view["after"]["times"])):
            raise ValueError("Appearance check uses an unrelated sample")
    if step.get("applied") and step.get("dest") and "," in step["dest"]:
        extra.append(["本轮开战", row["t"]])


def _title(panel, event, row, sources, extra):
    hits = panel["hits"]
    a, z = window(event)
    times = [h["t"] for h in hits]
    _times(times, a-.05, z+.05)
    if (not panel["name"] or event["action"] not in ("drag", "move", "equip", "item_drag")
            or not any(.045 <= end-start <= .23 for i, start in enumerate(times) for end in times[i+1:])):
        raise ValueError("Unstable title or incorrect action")
    for h in hits:
        ref = h["anchor"]
        anchor = sources.get((ref["round"], ref["id"]))
        if (not anchor or ref["round"] > row["round"] or not checked_time(ref["t"]) < a
                or anchor.get("name") != panel["name"] or anchor["t_s"] >= a
                or anchor["action"] not in ("move", "drag", "item_drag", "equip")
                or category(event) != category(anchor) or not supported(h, category(event))
                or anchor["proof"].get("name_frames", 0) < 2
                or not any(abs(t-ref["t"]) <= .05 for t in anchor["proof"].get("name_times", []))):
            raise ValueError("Invalid title anchor or score")
    extra.append(["本局模板 · "+panel["name"], hits[-1]["anchor"]["t"]])
    extra.append(["详情框复查", times[-1]])


def attach(timeline, row, ledger, gear, previous, previous_row, sources):
    """Attach only this trace's exact optional sidecar, without changing the Gym projection."""
    from . import prep_cashout, prep_checkout, prep_roll
    expected = previous["key"] if previous else None
    if (ledger["schema"] != 1 or ledger["key"] != _key(ledger)
            or (ledger["game"], ledger["round"]) != (row["game"], row["round"])
            or ledger["trace_key"] != row["key"] or ledger["board_key"] != row["board_key"]
            or ledger["source"] != row["source"] or ledger["previous_key"] != expected):
        raise ValueError("Stale ledger or a broken sequence of rounds")
    if ledger["items_key"] is not None:
        if not gear or ledger["items_key"] != field_id(gear):
            raise ValueError("Missing or stale ledger equipment")
        items = {q["id"]: q for q in gear["items"]}
    else:
        items = {}
    for snapshot in ("initial", "final"):
        _check_slots(ledger[snapshot])
    added = ledger.get("extra_actions", [])
    from . import prep_sale_cycle
    core = [q for q in added if not q["proof"].get("cycle_buy")]
    decisions, purchases = prep_roll.resolve(row, ledger.get("rolls", {}))
    def from_cashout(q):
        return any(q["proof"].get(k) for k in ("rapid_roll", "split_source", "sale_buy", "next_shop"))
    prior = dict(row, actions=row["actions"]+[q for q in core if not from_cashout(q)])
    sales, rapid = prep_cashout.resolve(prior, decisions, ledger.get("cashouts", {}))
    if ([q for q in added if from_cashout(q)] != sorted(
            (q for q, _ in rapid), key=lambda q: q["t_s"])):
        raise ValueError("Unexpected supplemental cursor sale")
    previous_views = {v["id"]: v["evidence"] for v in ledger["steps"]}
    cycles, extra_sales = prep_sale_cycle.resolve(dict(row, actions=row["actions"]+core), previous_views,
                                                  ledger.get("cycles", {}))
    if (sorted(core+[q for q, _ in extra_sales], key=lambda v: v["t_s"]) != added
            or cycles.keys() & sales.keys()
            or {p["gain"]["t"] for p in cycles.values()} & {p["gain"]["t"] for p in sales.values()}):
        raise ValueError("Inconsistent supplemental sale sequence")
    sales.update(cycles)
    evidence = {v["id"]: (v["evidence"] or {})["cashout"] for v in ledger["steps"]
                if (v["evidence"] or {}).get("cashout")}
    if evidence != sales:
        raise ValueError("Unavailable cashout evidence")
    steps = {v["id"]: v for v in ledger["steps"]}
    for ident, proof in sales.items():
        s = steps[ident]
        if not s["applied"]:
            continue
        previous_card = s["before"].get(proof["slot"], {})
        if proof.get("purchased"):
            original = steps[proof["purchased"]]
            if (not original["applied"] or original.get("ref") != s.get("ref")
                    or previous_card.get("received") != original["id"]):
                raise ValueError("Sale does not match the preceding purchase")
        if proof.get("twin"):
            peer = proof["peer"]
            counterpart = steps[peer["id"]]
            first, second = (s, counterpart) if proof["twin"] == 1 else (counterpart, s)
            if (not first["applied"] or not second["applied"] or first["ref"] == second["ref"]
                    or s["origin"] != proof["slot"] or counterpart["origin"] != peer["slot"]
                    or first["before"].get(second["origin"], {}).get("ref") != second["ref"]
                    or first["name"] != second["name"] or second["t_s"] <= first["t_s"]):
                raise ValueError("Unrelated same-name sales")
        if proof.get("offer"):
            bought = steps[proof["source"]]
            if (not bought["applied"] or bought.get("dest") != proof["slot"] or bought.get("ref") != s.get("ref")
                    or previous_card.get("received") != bought["id"]):
                raise ValueError("Seller unrelated to the preceding purchase")
        if proof.get("part"):
            peer = proof["peer"]
            moved = steps[peer["move"]]
            other = s["before"].get(peer["slot"], {}) if proof["part"] == 1 else steps[peer["id"]]
            if (not moved["applied"] or moved.get("dest") != peer["slot"]
                    or not moved.get("ref") or other.get("ref") != moved["ref"]
                    or other.get("name") != peer["name"] or proof["part"] == 2 and not other["applied"]):
                raise ValueError("Unrelated pair of hand sales")
        if (previous_card.get("ref") != s.get("ref") or s.get("name") != proof["name"]
                or previous_card.get("name") != s["name"] or s.get("effective_s") != proof["effective_s"]
                or proof.get("move") and steps[proof["move"]].get("ref") != s["ref"]
                or proof.get("part") and (steps[proof["move"]].get("dest") != proof["slot"]
                                          or not steps[proof["move"]]["applied"])
                or any(v["ref"] == s["ref"] for v in s["after"].values())
                or s["basis"] != ("sale_before_roll" if proof["rapid"] else "sale_by_cursor")):
            raise ValueError("Cursor sale does not match the sold instance")
        if proof["rapid"]:
            src = proof["source"]
            decisions[src] = prep_cashout.link_roll(decisions[src], ident, proof)
        if proof.get("cycle") and proof["source"] in decisions:
            src = proof["source"]
            decisions[src] = prep_sale_cycle.link_roll(decisions[src], ident, proof)
    recovered = {q["id"]: (q, view) for q, view in purchases}
    if ({q["id"] for q in added if q["action"] == "buy" and "transition" in q["proof"]} != recovered.keys()):
        raise ValueError("Missing or duplicated purchase near a shop change")
    if added:
        from .prep_obscured import validate
        from . import prep_quicksale
        for i, q in enumerate(added):
            prior = dict(row, actions=row["actions"]+added[:i])
            if q["id"] in recovered:
                candidate, view = recovered[q["id"]]
                attached = steps[q["id"]]["evidence"]
                if (q != candidate or attached["before"] != view["before"]
                        or attached["after"]["times"] and attached["after"] != view["after"]):
                    raise ValueError("Inconsistent purchase before a shop change")
            elif q["action"] == "drag" and q["proof"].get("brief_hand"):
                from . import prep_brief_move
                prep_brief_move.validate(q, prior, steps[q["id"]]["evidence"])
            elif q["action"] == "buy":
                prep_checkout.validate(q, prior)
            elif q["id"] in cycles:
                if q != prep_sale_cycle.sale(cycles[q["id"]]):
                    raise ValueError("Unverified sale between shop actions")
            elif q["action"] == "sale_window" and q["id"] in sales and q["proof"].get("next_shop"):
                if not sales[q["id"]].get("next_shop"):
                    raise ValueError("Missing later shop transaction")
            elif q["action"] == "sale_window" and q["id"] in sales and q["proof"].get("sale_buy"):
                if not sales[q["id"]].get("offer"):
                    raise ValueError("Missing recruitment after a sale")
            elif q["action"] == "sale_window" and q["id"] in sales and q["proof"].get("split_source"):
                if sales[q["id"]].get("part") != 1 and sales[q["id"]].get("twin") != 2:
                    raise ValueError("Invalid added sale in a pair")
            elif q["action"] == "sell" and q["id"] in sales:
                if not sales[q["id"]]["rapid"]:
                    raise ValueError("Only a short sale may add an extra action")
            elif q["action"] == "sell":
                if q["id"] not in steps:
                    raise ValueError("Missing short sale")
                step = steps[q["id"]]
                if q["proof"]["quick"].get("field"):
                    from . import prep_board_sale
                    prep_board_sale.validate(q, prior, step["evidence"], ledger["initial"])
                    if step["applied"] and step["ref"] != ledger["initial"][q["origin"]]["ref"]:
                        raise ValueError("Replaced board occupant sold under a stale identity")
                else:
                    prep_quicksale.validate(q, prior, step["evidence"])
                if step["applied"]:
                    src = step["before"].get(q["origin"], {})
                    earned = q["proof"]["quick"]["reward"]
                    if (src.get("ref") != step.get("ref") or src.get("name") != step.get("name")
                            or q["origin"] in step["after"] or earned and (
                                src.get("received") != earned or steps.get(earned, {}).get("ref") != step.get("ref")
                                or steps[earned]["name"] != step["name"])):
                        raise ValueError("Sale does not belong to this instance")
            else:
                validate(q, prior)
    from . import prep_bonus, prep_cascade, prep_copier, prep_sale_grant
    updated = dict(row, actions=sorted(row["actions"]+added, key=lambda v: v["t_s"]))
    picks = ledger.get("picks", {})
    if picks:
        from . import prep_pick
        updated = prep_pick.apply(updated, picks)
    extra = ledger.get("extra_automatic", [])
    updated["automatic"] = row["automatic"]+extra
    from . import prep_receipt_slots
    landings = ledger.get("receipt_slots", {})
    views = {k: s["evidence"] for k, s in steps.items()}
    events = _ordered(prep_receipt_slots.apply(updated, ledger.get("receipts", {}), views, landings))
    promoted = {v["promotion"]: v for v in ledger["landings"]}
    if len(events) != len(ledger["steps"]):
        raise ValueError("Ledger step count does not match the trace")
    from . import prep_source_context
    prep_source_context.validate(updated, ledger, previous_row, previous, events, items)
    by_id = {e["id"]: e for e in timeline}
    if ledger.get("item_sources"):
        from . import prep_source_review
        for ident, step in steps.items():
            by_id[ident]["evidence"].extend(prep_source_review.markers(step, steps))
    from . import prep_proceeds
    chains = prep_proceeds.chains(updated["actions"]+updated["automatic"],
                                   {v["id"]: v["evidence"] for v in ledger["steps"]})
    for ident, link in prep_proceeds.continuations(events, steps).items():
        entry = by_id[ident]
        entry["sale_continuation"] = link
        entry["evidence"].extend([["上一笔出售", by_id[link["income"]]["t_s"]],
                                  ["同一弹窗下一帧", link["continued_s"]],
                                  ["下一笔出售", by_id[link["panel"]]["t_s"]]])
    from . import prep_roll_context
    for ident, state in decisions.items():
        entry = by_id[ident]
        state = prep_roll_context.settle(updated, entry, state, ledger["rolls"][ident])
        entry["roll"] = prep_roll.credit_context(state, ledger)
        entry["candidate"] = proposal(entry, None)
        points = entry["evidence"]
        points.extend([["原货架", state["before_s"]], ["复查货架", state["after_s"]]])
        for ref in state.get("linked", []):
            label = "已记录的冻结" if state["context"] == "ice" else "奖励确认"
            points.append([label, by_id[ref]["t_s"]])
        if state["buy"]:
            points.append(["同一段的购买", by_id[state["buy"]]["t_s"]])
        if state.get("sale"):
            points.append(["刷新前出售", by_id[state["sale"]]["t_s"]])
        if state.get("cause"):
            source = by_id[state["cause"]]
            points.append(["人事部记录", source["t_s"]])
            source["evidence"].append(["装备效果 · 特殊刷新", state["after_s"]])
        if state.get("debit"):
            stamps = state["debit"]["times"]
            points.extend([["刷新前余额", stamps[1]], ["刷新后余额", stamps[-1]]])
        if state.get("toggle"):
            stamps = state["toggle"]["times"]
            points.extend([["按钮切换前", stamps[0]], ["切换后", stamps[-1]]])
    for ident, result in ledger.get("receipts", {}).items():
        event = next((q for q in row["actions"] if q["id"] == ident), None)
        if not event or ident not in by_id:
            raise ValueError("Orphaned receipt")
        entry = by_id[ident]
        entry["receipt"] = check_receipt(event, result, row)
        proof = result["proof"]
        if proof.get("dense_confirm"):
            from . import prep_confirmation
            prep_confirmation.check(event, row, result)
            entry["evidence"].append(["补查确认框末帧", proof["covers"][-1]])
        labels = [p for p in proof["before"] if p.get("name") == result["name"]]
        if result["name"] and labels:
            entry["evidence"].append(["商品 · "+result["name"], labels[0]["t"]])
        if proof["covers"]:
            entry["evidence"].append(["购买确认", proof["covers"][0]])
        if result.get("immediate"):
            times = result["immediate"]["times"]
            entry["evidence"].extend([["扣款前", times[1]], ["即时扣款", times[-1]]])
        entry["evidence"].append(["售罄复查", proof["after"][1]["t"]])
        entry["candidate"] = proposal(entry, None)
    if extra:
        from .prep_promotions import catalogue_limits
        base = dict(updated, automatic=row["automatic"])
        catalogue = catalogue_limits(extra)
        possible = prep_bonus.supplements(base, ledger.get("receipts", {}), catalogue)
        possible.extend(prep_checkout.promotions(base, catalogue))
        parents = {q["id"]: q for q in base["actions"]}
        for s in ledger["steps"]:
            copy = (s.get("evidence") or {}).get("copier")
            radio = (s.get("evidence") or {}).get("radio")
            if (s.get("evidence") or {}).get("sale_grant") and s["id"] in parents:
                draw = prep_sale_grant.proposal(base, parents[s["id"]], s["evidence"], catalogue)
                if draw:
                    possible.append(draw)
            if radio and s["id"] in parents and s["basis"] == "consumed":
                from . import prep_radio
                hypothesis = prep_radio.proposal(base, parents[s["id"]], items[s["id"]], s["evidence"],
                                                 radio, catalogue)
                if hypothesis:
                    possible.append(hypothesis)
            panel = (s.get("evidence") or {}).get("panel_copy")
            if panel and s["id"] in parents and s["basis"] == "consumed":
                hypothesis = prep_copier.panel_proposal(base, parents[s["id"]], items[s["id"]], panel, catalogue)
                if hypothesis:
                    possible.append(hypothesis)
            if copy and s["id"] in parents and s["basis"] == "consumed":
                hypothesis = prep_copier.proposal(base, parents[s["id"]], copy, catalogue)
                if hypothesis:
                    possible.append(hypothesis)
        prior = [q for q in extra if "selection_s" not in q["proof"]]
        stage = dict(base, automatic=row["automatic"]+prior)
        views = {s["id"]: s["evidence"] for s in ledger["steps"]}
        possible.extend(prep_cascade.proposals(stage, views, catalogue, ledger["initial"]))
        if len({q["id"] for q in extra}) != len(extra) or any(q not in possible for q in extra):
            raise ValueError("Invalid supplemental promotion evidence")
    resumed = ledger.get("resumed", {})
    links = prep_bonus.links(updated, resumed)
    for ident, reading in resumed.items():
        if ident not in links or links[ident]["pick"] != ident:
            raise ValueError("Map return without an associated selection")
        for key in (reading["left"], ident):
            links[key]["modal"] = dict(start=reading["old"][-1], end=reading["new"][0],
                                       samples=len(reading["controls"])-2)
            by_id[key]["evidence"].extend([["预览前的三张牌", reading["old"][-1]],
                                           ["地图预览 · 关闭键", reading["controls"][1]["t"]],
                                           ["预览后同一组", reading["new"][1]]])
    links.update(prep_cascade.groups(updated))
    from . import prep_coupon
    links.update(prep_coupon.links(updated, ledger))
    special = ledger.get("sale_rewards", {})
    if special:
        ranks = {k: v["tier"] for v in special.values() for k in v["options"]}
        if special != prep_bonus.sales(updated, ledger["steps"], ranks):
            raise ValueError("Unverified recruitment after a sale")
        links.update(special)
    for ident, link in links.items():
        entry = by_id[ident]
        entry["reward_link"] = link
        for key in link.get("parents", []):
            parent = by_id[key]
            parent["grant_group"] = link["parents"]
            parent["evidence"] = [v for v in parent["evidence"] if not v[0].startswith("选择 · ")]
            parent["evidence"].append(["同组招募 · "+(entry.get("name") or "未读清"), entry["t_s"]])
            entry["evidence"].append(["同组合成 · "+parent["name"], parent["t_s"]])
        if link["parent"]:
            parent = by_id[link["parent"]]
            origin = {"sale_bonus": "售出吉星", "item_offer": "使用促销券"}.get(link["reason"], "关联来源")
            entry["evidence"].append([origin, link.get("used", parent["t_s"])])
            if link.get("used") and (proof := (steps[link["parent"]].get("evidence") or {}).get("coupon")):
                parent["evidence"].append(["购入同一张券", by_id[proof["purchase"]]["t_s"]])
            if ident == link["pick"]:
                label = "复奏" if link["reason"] == "reprise_extra" else "选择"
                parent["evidence"].append([label+" · "+(entry.get("name") or "未读清"), entry["t_s"]])
        if link["parts"] > 1:
            entry["evidence"].append(["同一组奖励出现", link["started"]])
            if link["pick"] and link["pick"] != ident:
                entry["evidence"].append(["最终选择", by_id[link["pick"]]["t_s"]])
    for i, (event, step) in enumerate(zip(events, ledger["steps"])):
        entry = by_id[event["id"]]
        prior = (step.get("evidence") or {}).get("receipt_prior", {})
        if "tier_from_elite" in step["flags"]:
            from .prep_inventory import elite_receipt
            dest, peer = step["dest"], step["peer"]
            if (elite_receipt(event, step["evidence"], step["before"]) != (dest, peer)
                    or not step["applied"] or step["basis"] != "hand_gain"
                    or step["after"].get(peer) != step["before"][peer]
                    or step["after"].get(dest, {}).get("received") != event["id"]
                    or step["after"][dest]["ref"] == step["before"][peer]["ref"]):
                raise ValueError("The extra card must be distinct from the surviving elite")
            entry["evidence"].append(["同名精锐仍在 · "+peer, step["evidence"]["after"]["times"][-1]])
        if prior.get("after_copier"):
            frames = prep_copier.reward_hand(event, step["evidence"], ledger["steps"][max(i-2, 0):i])
            if not frames or frames != prior:
                raise ValueError("No stable reserve after the copier promotion")
            entry["evidence"].append(["拟态晋升后备战区", frames["times"][0]])
        if (step.get("evidence") or {}).get("delayed_purchase"):
            from . import prep_after_buy
            entry["evidence"].extend(prep_after_buy.validate(
                updated, event, step, ledger.get("receipts", {}).get(event["id"])))
        pick = picks.get(event["id"])
        if pick:
            raw = next(q for q in row["actions"] if q["id"] == event["id"])
            prep_pick.validate(row, raw, pick, step["evidence"])
            if not step["applied"] or step["name"] != pick["name"] or step["dest"] != pick["dest"]:
                raise ValueError("Selection does not match its new hand slot")
            entry["pick"] = pick
            if edge := pick.get("edge"):
                if (step["before"].get(edge["slot"], {}).get("name") != edge["name"]
                        or step["after"].get(edge["slot"]) != step["before"][edge["slot"]]):
                    raise ValueError("A different card occupied the exposed edge")
                entry["evidence"].extend([["遮挡前 · "+edge["name"], edge["before"][-1]],
                                          ["原格重现 · "+edge["name"], edge["after"][0]]])
            entry["evidence"].extend([["最后确认的选项", pick["hits"][-1]["t"]],
                                      ["奖励到手", pick["sightings"][-1]["t"]]])
        limit = window(events[i+1])[0] if i+1 < len(events) else row["t"]
        from . import prep_chevron, prep_reorient
        entry["evidence"].extend(prep_reorient.validate(event, row, step, limit))
        if step.get("stationary") or "occupants_checked" in step["flags"]:
            from . import prep_stationary
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_stationary.validate(event, step, lower, limit))
        motion, headings = prep_chevron.validate(event, row, step, limit)
        entry["evidence"].extend(headings)
        landing = promoted.get(event["id"])
        if landing and landing.get("basis") == "temporal_pose" and (event in extra or "elite_visual" not in step):
            raise ValueError("Early promotion landing without independent evidence")
        if "elite_visual" in step:
            from . import prep_elite
            if (len(step.get("sources", ())) != event["proof"].get("required")
                    or not step["sources"] or step["sources"][-1].get("cause") != event["proof"].get("cause")):
                raise ValueError("Promotion effect refers to different copies")
            visual = step["elite_visual"]
            contacts = ledger.get("token_contacts", ())
            start, stop = prep_elite.interval(row, events, i, contacts)
            prep_elite.validate(step, visual, landing, start, stop, prep_elite.shifts(row, events, i, contacts))
            hits = [p for p in visual.get("offsets", []) if p["start"] in visual["support"]]
            shown = hits[0] if hits else visual
            entry["evidence"].extend([f"精锐动效 · {n}", t] for n, t in enumerate(shown["times"], 1))
            if hits:
                entry["evidence"].append(["精锐动效 · 错时复查", hits[-1]["times"][-1]])
        if "title_hint" in step:
            from . import prep_drag_title
            entry["evidence"].extend(prep_drag_title.check_hint(event, step))
        if (step.get("detail_name") or step.get("self_drop") or step["basis"] == "detail_swap"
                or {"name_from_detail", "exchange_back"}.intersection(step["flags"])):
            from . import prep_drag_title
            entry["evidence"].extend(prep_drag_title.validate(event, step, ledger["steps"][i-1] if i else None))
        if step.get("hand_landing") or step["basis"] == "hand_landing" or "two_slot_check" in step["flags"]:
            from . import prep_hand_landing
            entry["evidence"].extend(prep_hand_landing.validate(event, step))
        if step.get("bench") or step["basis"] == "bench_drop" or "bench_checked" in step["flags"]:
            from . import prep_bench
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_bench.validate(event, step, lower, limit))
        _link(motion, effective_action(event, items.get(event["id"])), row,
              prep_sale_grant.followup_limit(events, i, limit), entry["evidence"])
        if step.get("plaque_check") or step["basis"] == "covered_plaque" or "plaque_recheck" in step["flags"]:
            from . import prep_occlusion
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_occlusion.validate(event, motion, lower, limit))
        if step.get("settled") or step["basis"] in prep_settled.BASES:
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_settled.validate(event, motion, lower, limit))
        if step.get("overflow_return"):
            from . import prep_overflow
            evidence = prep_overflow.validate(ledger["steps"][max(0, i-2):i], step)
            entry["evidence"].extend(evidence)
            by_id[step["overflow_return"]["cause"]]["evidence"].append(evidence[-1])
        from . import prep_shield_route
        if step["basis"] in prep_shield_route.BASES or (step.get("guard") or {}).get("kind") in prep_shield_route.BASES:
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_shield_route.validate(event, motion, lower, limit))
        elif step.get("guard") or step["basis"] in ("shield_contact", "shield_recall", "shield_swap"):
            from . import prep_guard
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_guard.validate(event, motion, lower, limit))
        if step.get("forge") or step["basis"] == "gear_merge" or "golden_reward" in step["flags"]:
            from . import prep_forge
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_forge.validate(event, step, lower, limit))
        if step["action"] in ("item_drag", "equip") or step.get("rack"):
            if step.get("bond_use") or "bond_target_inferred" in step["flags"]:
                from . import prep_bond_use
                entry["evidence"].extend(prep_bond_use.validate(updated, event, items.get(event["id"]), step))
            if "pager_refill" in step["flags"]:
                from .prep_armory import pager_refill
                idx = pager_refill(event, step["evidence"], step["evidence"]["item_rule"][0])
                if (idx is None or step["origin"] != f"t{idx}" or step["basis"] != "consumed"
                        or not step["applied"] or event["proof"]["result"] not in by_id):
                    raise ValueError("Unrelated pager activation or refill")
                entry["evidence"].append(["寻呼模块原格换图", step["evidence"]["tray"]["pairs"][-1]["after"]])
            from . import prep_effects, prep_projection, prep_rack
            lower = events[i-1]["t_s"] if i else row["start"]-.05
            entry["evidence"].extend(prep_rack.validate(event, items.get(event["id"]), step, lower, limit, row=row,
                                                        recent=ledger["steps"][i-1] if i else None))
            entry["evidence"].extend(prep_projection.verify(step, steps))
            entry["evidence"].extend(prep_effects.validate(updated, event, step, decisions, ledger.get("rolls", {})))
            from . import prep_use_receipt
            entry["evidence"].extend(prep_use_receipt.validate(
                updated, event, items.get(event["id"]), step, lower, limit, steps, ledger["landings"], decisions))
            if special := (step.get("use_receipt") or {}).get("roll"):
                roll_entry = by_id[special]
                roll_entry["roll"] = dict(roll_entry["roll"], status="item", cause=event["id"])
                roll_entry["evidence"].append(["人事部记录 · 确认替换", step["use_receipt"]["release"]])
                roll_entry["candidate"] = proposal(roll_entry, None)
            if (step["evidence"] or {}).get("replacement"):
                from . import prep_replace_check
                prep_replace_check.validate(event, items.get(event["id"]), step, lower, limit, entry,
                                            updated["automatic"], steps)
            if issue := step.get("item_issue"):
                if step["applied"] or issue not in prep_rack.ISSUES:
                    raise ValueError("Invalid unresolved item diagnosis")
                group, reason = prep_rack.ISSUES[issue]
                entry["item_issue"] = dict(code=issue, group=group, reason=reason)
        rapid = (step["evidence"] or {}).get("rapid_receipt")
        if rapid or step["basis"] == "sale_on_receipt":
            from . import prep_sale_link
            if not rapid or step["id"] not in (rapid["purchase"], rapid["sale"]):
                raise ValueError("Missing rapid purchase and sale")
            j = i if step["id"] == rapid["purchase"] else i-1
            if j < 0 or j+1 >= len(events):
                raise ValueError("Not a consecutive receipt and sale")
            entry["evidence"].extend(prep_sale_link.validate(*events[j:j+2], *ledger["steps"][j:j+2]))
        captured = (step["evidence"] or {}).get("receipt_at_sale")
        if captured:
            from .prep_continuity import reward_before_sale
            next_step = steps.get(captured)
            if (i+1 >= len(events) or not next_step or events[i+1]["id"] != captured
                    or reward_before_sale(event, step["evidence"], events[i+1],
                                          next_step["evidence"]) != step["evidence"]):
                raise ValueError("Reward unrelated to the hand before a sale")
            entry["evidence"].append(["出售前确认奖励到手", step["evidence"]["after"]["times"][-1]])
        group = (step["evidence"] or {}).get("sale_chain")
        c = (step["evidence"] or {}).get("copier")
        if c:
            if not prep_copier.validate(updated, event, items[event["id"]], c):
                raise ValueError("Incorrect copier evidence")
            if step["applied"] and (step.get("target") != c["name"] or step.get("dest") != c.get("board_target", c["slot"])
                    or step.get("origin") != "t"+str(c["loss"]["index"])
                    or step["basis"] != "consumed" or step.get("effective_s") != c["loss"]["t"]):
                raise ValueError("Incorrect copier target")
            entry["evidence"].extend([["拟态前原格", c["before"][0]["t"]], ["拟态物质消耗", c["loss"]["t"]],
                                      ["赠卡面板", c["start"]]])
            if c.get("board_target"):
                entry["evidence"].extend([["同名手牌", c["prior_seen"][-1]], ["拟态物质松手目标", c["hover"]]])
            if c["clear"]:
                entry["evidence"].append(["原格延后清空", c["clear"][-1]])
            if c["fresh"]:
                purchase = by_id[c["earned"]]
                purchase["evidence"].append(["新卡刚到手", c["fresh"]["after"]["times"][-1]])
        if group != chains.get(event["id"]):
            raise ValueError("Unrelated pooled sale")
        if group:
            entry["evidence"].extend([["连卖之前", group["start"]], ["连卖结束", group["end"]]])
            if group.get("between"):
                entry["evidence"].append(["两次出售之间", group["between"][0]])
            if "covered_at" in group:
                entry["evidence"].append(["遮挡前再次读到卖出对象", group["covered_at"]])
            if step["basis"] == "sale_sequence" and (
                    step["origin"] != group["origin"] or step["name"] != event["name"]
                    or step.get("effective_s") != max(group["end"], group["gain_at"])):
                raise ValueError("Inconsistent pooled sale result")
        if step["basis"] in ("sale_held", "sale_edge", "sale_overlap"):
            from . import prep_sale_queue
            expected = prep_sale_queue.identify(event, step["evidence"], step["before"])
            later = step["evidence"]["exit"].get("later")
            if (not expected or any(step.get(k) != expected[k] for k in ("ref", "name", "origin", "applied", "basis"))
                    or step["origin"] in step["after"] or later and later not in updated["sightings"]):
                raise ValueError("Unconfirmed seller in the previous hand")
            entry["evidence"].append(["出售后收入", event["proof"]["gain_at"]])
        from . import prep_sale_exam
        if step["basis"] in prep_sale_exam.BASES:
            verified = prep_sale_exam.assess(event, step["evidence"], step["before"])
            if (not verified or any(step.get(k) != val for k, val in verified.items())
                    or step["applied"] and step["origin"] in step["after"]
                    or not step["applied"] and step["after"].get(step["origin"], {}).get("ref") != step["ref"]):
                raise ValueError("Incorrect hand or balance after sale panel")
            entry["evidence"].append(["出售后收入" if step["applied"] else "弹窗前已到账", step["observed_balance"]])
            if step.get("shield_at"):
                entry["evidence"].append(["同费盾牌补位", step["shield_at"]])
        if step["basis"] == "sale_hand_loss":
            expected = prep_proceeds.isolated(event, step["evidence"], step["before"])
            if (not expected or any(step.get(k) != expected[k] for k in ("ref", "name", "origin", "applied"))
                    or step["origin"] in step["after"]):
                raise ValueError("Unconfirmed missing hand slot at sale")
            entry["evidence"].append(["出售后收入", event["proof"]["gain_at"]])
        if "confirmation_before_offer" in step["flags"]:
            proof = event["proof"]
            rc = ledger.get("receipts", {}).get(proof["cause"])
            if (not rc or not rc["proof"].get("dense_confirm") or rc["name"] != event["name"]
                    or rc["immediate"]["times"][-1] > event["t_s"]
                    or rc["proof"]["reward"]["id"] != proof["grant"]):
                raise ValueError("Wrong pre-offer confirmation")
            entry["evidence"] = [p for p in entry["evidence"] if p[0] != "触发来源"]
            entry["evidence"].append(["触发来源", rc["proof"]["covers"][0]])
            if event not in extra:
                entry["evidence"].append(["即时扣款", rc["immediate"]["times"][-1]])
        if event in extra:
            if not prep_bonus.compatible(event, step):
                raise ValueError("Inconsistent normal copies for promotion")
            if "checkout_s" in event["proof"]:
                cause = by_id[event["proof"]["cause"]]
                if (cause["track"]["applied"] or cause.get("additional") != "checkout"
                        or not prep_bonus.pose_landing(event, step, ledger["landings"])):
                    raise ValueError("Checkout promotion without a corroborating landing")
                entry["evidence"].append(["即时扣款", cause["proof"]["checkout"]["debit"]["times"][-1]])
                entry["supplemental"] = "shop_promotion"
            elif event["proof"].get("sale_draw"):
                if not prep_sale_grant.corroborated(event, steps, ledger["landings"]):
                    raise ValueError("Inconsistent random draw after a sale")
                info = event["proof"]
                entry["evidence"].extend([["售出前的同名卡", info["before"]["t"]],
                                          ["原格出现同名卡", info["after"]["times"][0]],
                                          ["复查精锐落点", info["after"]["times"][-1]]])
                entry["supplemental"] = "sale_promotion"
            elif "selection_s" in event["proof"]:
                cause = by_id[event["proof"]["cause"]]["track"]
                if (cause["applied"] or not any(p["promotion"] == event["id"] and p["ref"] == step["ref"]
                                                for p in ledger["landings"])):
                    raise ValueError("Inconsistent reward cascade")
                if followup := event["proof"].get("queued_extra"):
                    later = by_id[followup]
                    if (not any(p["promotion"] == event["id"] and p["ref"] == step["ref"]
                                and p.get("proof", {}).get("hand_match") and p["t"] < later["t_s"]
                                for p in ledger["landings"])
                            or later.get("reward_link", later).get("reason") != "reprise_extra"):
                        raise ValueError("Missing hand landing before the extra choice")
                    entry["evidence"].append(["已排队的复奏加选", later["t_s"]])
                pager = event["proof"].get("pager")
                if pager:
                    from . import prep_pager
                    if not prep_pager.compatible(event, steps, ledger["initial"], ledger["landings"]):
                        raise ValueError("The pager target or previously deployed copy changed")
                    entry["evidence"].append(["寻呼模块", steps[pager["item"]]["t_s"]])
                for slot, t in event["proof"]["before"]["seen"].items():
                    label = "原格费用牌" if pager and not pager["moved"] and slot == pager["board"] else "此前同名"
                    entry["evidence"].append([label+" · "+slot, t])
                if picked := event["proof"]["before"].get("picked"):
                    first = by_id[picked["id"]]["track"]
                    if (not first["applied"] or first.get("dest") != picked["slot"] or
                            first.get("ref") != step["before"][picked["slot"]]["ref"]):
                        raise ValueError("Unrelated prior reward in cascade")
                    entry["evidence"].append(["上一张同名奖励入手 · "+picked["slot"], picked["t"]])
                entry["supplemental"] = "reward_promotion"
            elif "copy_s" in event["proof"] or "radio_s" in event["proof"]:
                cause = by_id[event["proof"]["cause"]]["track"]
                if not cause["applied"] or cause["basis"] != "consumed" or cause["target"] != event["name"]:
                    raise ValueError("Promotion without a spent item")
                if event["proof"].get("panel_s") or "radio_s" in event["proof"]:
                    change = (cause.get("replacement") or {}).get("check", {})
                    if (event["proof"].get("panel_s") and change.get("merge") != event["id"]
                            or not prep_copier.matched_landing(event, step, ledger["landings"], updated["sightings"])):
                        raise ValueError("Missing pose confirmation for the item promotion")
                    entry["evidence"].append(["使用物品后复查小人", event["proof"]["after"]["times"][0]])
                if "radio_s" in event["proof"]:
                    from . import prep_radio
                    prep_radio.verify(event, cause)
                    entry["supplemental"] = "radio_promotion"
                else:
                    entry["supplemental"] = "copier_promotion"
                entry["evidence"].append([event["proof"]["item"]+"消耗", cause["effective_s"]])
            else:
                rc = ledger["receipts"][event["proof"]["cause"]]
                if (event["proof"].get("rule") == "observed"
                        and not prep_bonus.pose_landing(event, step, ledger["landings"])):
                    raise ValueError("Uncorroborated promotion outside the catalogue")
                entry["evidence"].append(["即时扣款", rc["immediate"]["times"][-1]])
                entry["supplemental"] = "shop_promotion"
        if event["id"] in sales:
            detail = sales[event["id"]]
            entry["cashout"] = detail
            if detail.get("offer"):
                entry["additional"] = "before_recruitment"
                entry["evidence"].append(["刚买入的吉星", by_id[detail["source"]]["t_s"]])
            if detail.get("next_shop"):
                entry["additional"] = "sale_before_shop"
                entry["evidence"].append(["随后商店变化", by_id[detail["source"]]["t_s"]])
                if detail.get("purchased"):
                    entry["evidence"].append(["此前刚买入", by_id[detail["purchased"]]["t_s"]])
                if detail.get("refund"):
                    entry["evidence"].append([f"弹窗显示 +{detail['refund']} 金", detail["panels"][0]])
            if detail.get("part") or detail.get("twin"):
                entry["additional"] = "split_sale"
            if detail["rapid"]:
                entry["additional"] = "sale_before_roll"
                entry["evidence"].append(["随即刷新", detail["gain"]["spent"]])
            if detail.get("move"):
                entry["evidence"].append(["上次移入同一张卡", by_id[detail["move"]]["t_s"]])
            if detail["votes"]:
                entry["evidence"].append(["卖出前干员", detail["votes"][0]])
            entry["evidence"].extend([["停留在该格", detail["touch"]["times"][-1]],
                                      ["收入前余额", detail["gain"]["old"][-1]],
                                      ["收入首帧", detail["gain"]["t"]],
                                      ["离场后复查", detail["after"]["times"][-1]]])
        elif event in added:
            proof = event["proof"]
            if event["id"] in recovered:
                entry["evidence"].extend([["购买确认开始", proof["covers"][0]],
                                          ["确认后售罄", proof["debit"]["times"][-1]],
                                          ["后续货架", by_id[proof["transition"]]["t_s"]]])
                entry["additional"] = "before_roll"
            elif event["action"] == "buy":
                detail = proof["checkout"]
                entry["evidence"].extend([["购买前卡面", detail["cards"][0]["t"]],
                                          ["购买确认末帧", detail["covers"][-1]],
                                          ["即时扣款", detail["debit"]["times"][-1]],
                                          ["售罄复查", detail["sold"][-1]["t"]]])
                entry["additional"] = "checkout"
            elif event["action"] == "sell":
                detail = proof["quick"]
                if detail.get("field"):
                    entry["evidence"].extend([["场上原格", proof["seller_seen"]],
                                              ["场上出售按钮", proof["panels"][0]],
                                              ["原格清空", proof["slot_times"]["after"][0]]])
                if detail["reward"]:
                    entry["evidence"].append(["刚领取的奖励", by_id[detail["reward"]]["t_s"]])
                entry["evidence"].extend([["出售前余额", detail["gain"]["times"][1]],
                                          ["到账复核", detail["gain"]["times"][-1]]])
                entry["additional"] = "quick_sale"
            elif proof.get("brief_hand"):
                entry["additional"] = "brief_hand"
                entry["evidence"].extend([["初扫单帧", proof["brief_hand"]["anchor"]],
                                          ["补查拖动起点", proof["drag_start"]],
                                          ["补查拖动末帧", event["t_s"]]])
            else:
                entry["evidence"].extend([["遮挡前本人视角", proof["missing_ready"][0]],
                                          ["拖动出售区", proof["sale_times"][0]],
                                          ["准备键恢复", proof["missing_ready"][1]]])
                entry["additional"] = "covered_ready"
        shared = (step["evidence"] or {}).get("shared")
        if shared:
            last = ledger["steps"][i-1]
            scene = (last["evidence"] or {}).get("after", {})
            left = step["evidence"]["before"]
            if (not i or last["action"] not in ("drag", "move") or event["action"] != "drag"
                    or shared["previous"] != last["id"] or left["times"] != scene.get("times")
                    or left["slots"] != scene["slots"] or left["times"][-1] != shared["t"]
                    or not 0 < window(event)[0]-left["times"][0] <= .45):
                raise ValueError("Unrelated shared landing")
            entry["evidence"].append(["与上次落地共用帧", shared["t"]])
        sale = entry.get("receipt")
        if (("name_from_shop" in step["flags"]) != identified(sale) or
                identified(sale) and sale["name"] != step.get("name")):
            raise ValueError("Ledger and receipt disagree")
        panel = (step.get("evidence") or {}).get("title")
        if panel:
            _title(panel, event, row, sources, entry["evidence"])
        if step["basis"] == "paired_swap" or "name_from_pair" in step["flags"]:
            from . import prep_pose_title
            entry["evidence"].extend(prep_pose_title.validate(event, step, events, steps))
        if "title_expanded" in step["flags"]:
            from .prep_titles import complete
            if (not panel or not step["applied"] or step.get("name") != panel["name"]
                    or complete(event, step["evidence"], step["before"]) != step["name"]
                    or step["before"][event["origin"]]["ref"] != step.get("ref")
                    or step["after"][event["dest"]]["ref"] != step["ref"]):
                raise ValueError("Short title lacks independent support")
        entry["track"] = step
        if event["id"] in landings:
            actual = next(v for v in row["actions"] if v["id"] == event["id"])
            slot = landings[event["id"]]
            if (step.get("dest") != slot or step["applied"] and
                    (step["after"][slot].get("ref") != step.get("ref")
                     or step["after"][slot].get("received") != event["id"])):
                raise ValueError("Recovered receipt linked to another card")
            entry["evidence"].append(["新增格位", step["evidence"]["after"]["times"][-1]])
        else:
            actual = raw if pick else event
        entry["raw_action"] = actual["action"]
        entry["raw_intent"] = actual.get("intent")
        entry["raw_flags"] = actual["flags"]
        entry["candidate"] = proposal(entry, step)
    located = set()
    for p in ledger["landings"]:
        entry = by_id.get(p["promotion"])
        if (not entry or entry["action"] != "promote" or entry["id"] in located
                or p["name"] != entry["name"]):
            raise ValueError("Orphaned promotion result")
        located.add(entry["id"])
        _times(p["times"], entry["t_s"], row["t"])
        if not p["times"] or p["t"] != p["times"][-1]:
            raise ValueError("Invalid promotion landing")
        if "hand_match" in p.get("proof", {}):
            from . import prep_hand_merge
            proof = p["proof"]
            merge = next(e for e in events if e["id"] == p["promotion"])
            if (p["basis"] != "pose" or p["slot"] != proof["slot"] or p["times"] != proof["times"]
                    or p["ref"] != steps[p["promotion"]].get("ref")
                    or proof != prep_hand_merge.resolve(updated, merge, proof["hand_match"], proof["votes"])):
                raise ValueError("Invalid hand promotion match")
            entry["evidence"].extend([["合成前手牌", proof["hand_match"]["before"][-1]["t"]],
                                      ["奖励期间复查小人", p["times"][0]]])
        if p["basis"] == "reward_plaques":
            proof = p.get("proof", {})
            first = next((window(v)[0] for v in events if v["t_s"] > entry["t_s"]), row["t"])
            sites = set((entry["proof"].get("before") or {}).get("slots", []))
            delay = .159 if entry["t_s"]-entry["proof"].get("selection_s", entry["t_s"]) >= .16 else .319
            if (p["slot"] not in sites or "," not in p["slot"] or p["slot"] != proof.get("slot")
                    or len(sites) < 2 or set(proof["sites"]) != sites or len(set(proof["anchors"])-sites) < 2
                    or len(p["times"]) != 4 or p["times"] != proof["times"]
                    or p["t"]-p["times"][0] < .45 or p["times"][0]-entry["t_s"] < delay
                    or p["t"] >= min(first, entry["t_s"]+1.65)):
                raise ValueError("Invalid reward-panel landing")
            entry["evidence"].append(["奖励面板后方 · 费用牌", p["times"][0]])
        entry["evidence"].append(["精锐落点", p["t"]])
    camera = ledger.get("camera")
    if camera:
        _times(camera["times"], row["start"]-.05, window(events[0])[0] if events else row["t"])
        if "early" in camera:
            from . import prep_camera
            from .prep_ledger import registration
            board = {k: c for k, c in ledger["initial"].items() if "," in k and c.get("tier")}
            if not events or events[0]["action"] != "promote":
                raise ValueError("Unexpected early camera evidence")
            view = prep_camera.anchors(row, events[0], camera["early"])
            if not view or camera != dict(registration(board, view), early=camera["early"]):
                raise ValueError("Mismatched board anchors before promotion")
            by_id[events[0]["id"]]["evidence"].append(["合成前校准棋盘", camera["times"][-1]])
    hand_links = [v for v in ledger["bridges"] if v.get("hand_move")]
    if hand_links:
        from . import prep_reserve
        if (not previous or not previous_row or not events or
                prep_reserve.boundary(previous_row, previous["steps"], previous["final"], row, added)[1] != hand_links
                or any(k in ledger["initial"] for v in hand_links for k in (v["slot"], v["prior"]))):
            raise ValueError("Stale reserve correction")
    for p in ledger["bridges"]:
        if not previous or not events:
            raise ValueError("Continuity with no prior round")
        if p.get("reidentified"):
            from . import prep_return
            if (previous["opening"] is not None or ledger["initial"] or not p["passed"]
                    or not prep_return.support(p, previous["final"])
                    or p["name"] != previous["final"][p["slot"]]["name"]
                    or p["ref"] in {v["ref"] for v in previous["final"].values()}):
                raise ValueError("Invalid returning name")
        _times(p["before"], previous_row["start"]-.05, previous_row["t"])
        _times(p["after"], row["start"]-.05, window(events[0])[0])
    result = {k: ledger[k] for k in ("key", "initial", "camera", "bridges", "landings",
                                     "pending", "final", "gaps", "opening")}
    if "gear_edges" in ledger:
        from . import prep_gear_boundary
        if not events:
            raise ValueError("Equipment comparison without a roster event")
        edges = prep_gear_boundary.validate(previous_row, previous, row, ledger)
        result["gear_edges"] = edges
        entry = by_id[events[0]["id"]]
        entry["gear_edges"] = edges
        for h in edges:
            entry["evidence"].extend([["上轮装备条 · "+h["name"], h["old"]["times"][-1]],
                                      ["本轮装备条 · "+h["name"], h["new"]["times"][0]]])
    for entry in timeline:
        entry["evidence"].sort(key=lambda p: p[1])
    return result
