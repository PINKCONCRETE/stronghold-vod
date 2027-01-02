"""Rejoin optional preparation-frame evidence with the exact matching raw scanner profile."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from . import prep_bonus, prep_confirmation, prep_continuity, prep_obscured, prep_quicksale, prep_return
from .board_context import pair
from .io import field_id, load, records, valid_id
from .prep_scan import identity


class Recheck:
    def __init__(self, root, counter, board, cues, ui, bank, contact, poses, dense=False, cursor=None):
        self.counter, self.root = counter, Path(root)
        self.ui, self.ranks = ui, bank["ranks"]
        self.sell, self.cursor = bank["sell"], cursor
        self.titles = None
        self.singletons = {}
        self.sale_rules = ({}, {})
        self.shop = defaultdict(list)
        for s in records(counter.shop/"candidates.jsonl"):
            self.shop[pair(s)].append(s)
        self.original = identity(ui.bank, counter.studio, Path(board), cues, dense)
        self.tag = field_id([self.original, prep_obscured.profile(contact, poses)])
        self.sales_tag = prep_quicksale.profile(self.tag)

    def raw(self, row):
        k = field_id([self.original, row["board_key"], row["shop_key"], row["t"], self.shop[pair(row)]])
        file = self.root/"prep_cache"/(k+".json")
        if not file.is_file():
            raise ValueError("Missing matching prep cache. Check --studio, --shop, --dense and --templates-only")
        payload = json.loads(load(file))
        raw = payload["data"]
        if (payload["key"] != k or payload["digest"] != field_id(raw) or
                any(raw[s] != row[s] for s in ("board_key", "shop_key", "source", "game", "round", "start"))):
            raise ValueError("Unrelated preparation cache")
        if row.get("panel_reads"):
            from .prep_drag_repair import restore
            raw = restore(raw, row["panel_reads"])
            if [v for v in raw["rows"] if v.get("panel_scores")] != row["panel_reads"]:
                raise ValueError("Isolated or unsorted panel patch")
        if row.get("drag_names"):
            from .prep_drag_names import restore
            raw = restore(raw, row["drag_names"], self.counter.studio.names)
        return raw

    def read(self, row, views, get_cap, get_model, receipts, limits, late=None, gear=None, initial=None):
        raw = self.raw(row)
        from . import prep_checkout, prep_pick, prep_roll, prep_roll_probe
        picks = prep_pick.recover(self.root/"pick_cache", self.tag, row, raw["rows"], views,
                                  get_cap, self.ui, self.ranks, get_model)
        prep_confirmation.recover(self.root/"confirmation_cache", [self.tag, self.counter.tag], row, receipts,
                                  get_cap, self.ui, self.counter.studio)
        patches = prep_obscured.cached(self.root/"covered_cache", self.tag, row, raw, get_cap, self.ui,
                                       self.ranks, self.counter.studio, get_model)
        sales = prep_quicksale.cached(self.root/"quick_sale_cache", self.sales_tag, row, raw, get_cap, self.ui,
                                      self.sell, get_model)
        purchases = prep_checkout.recover(self.root/"checkout_cache", self.tag, row, raw["rows"],
                                          get_cap, self.ui, self.ranks, self.counter)
        rolls = prep_roll_probe.collect(self.root/"roll_cache", self.tag, row, raw["rows"],
                                       get_cap, self.counter, self.ui, self.ranks)
        changes, earlier = prep_roll.resolve(row, rolls)
        from . import prep_roll_context
        prep_roll_context.extend(row, changes, rolls, get_cap, self.counter, self.ui)
        cashouts = {}
        uncovered = []
        if self.cursor:
            from . import prep_cashout, prep_cash_probe
            known = [q for q, _ in patches+sales+purchases+earlier]
            pre = dict(row, actions=row["actions"]+known)
            arrow, signature = self.cursor
            cashouts = prep_cash_probe.collect(self.root/"cashout_cache", [self.tag, signature], pre, changes,
                                               get_cap, self.ui, self.ranks, self.sell, arrow, get_model)
            results, uncovered = prep_cashout.resolve(pre, changes, cashouts)
            for q, view in uncovered:
                view["cashout"] = results[q["id"]]
            for key in views.keys() & results.keys():
                views[key]["cashout"] = results[key]
        added = []
        for q, view in sorted(patches+sales+purchases+earlier+uncovered, key=lambda pair: pair[0]["t_s"]):
            if q["action"] == "sell" and "quick" in q["proof"]:
                prep_quicksale.validate(q, row, view)
            elif q["action"] == "buy" and "checkout" in q["proof"]:
                prep_checkout.validate(q, row)
            elif q["action"] == "drag":
                prep_obscured.validate(q, row)
            if q["id"] in views or not prep_obscured.clear(dict(actions=added, automatic=[]),
                                                           q["before_s"], q["after_s"]):
                raise ValueError("Duplicated preparation repair")
            views[q["id"]] = view
            added.append(q)
        from . import prep_board_sale
        prior = dict(row, actions=row["actions"]+added)
        for plan in prep_board_sale.plans(prior, raw["rows"], initial):
            found = prep_board_sale.recover(prior, plan, get_cap, self.ui, self.sell, get_model)
            if not found:
                continue
            q, view = found
            if q["id"] in views or not prep_obscured.clear(dict(actions=added, automatic=[]),
                                                           q["before_s"], q["after_s"]):
                continue
            prep_board_sale.validate(q, prior, view, initial)
            views[q["id"]] = view
            added.append(q)
        added.sort(key=lambda q: q["t_s"])
        cycles = {}
        if self.cursor:
            from . import prep_sale_cycle
            prior = dict(row, actions=row["actions"]+added)
            cycles = prep_sale_cycle.collect(self.root/"sale_cycle_cache", [self.tag, self.cursor[1]], prior,
                                              raw["rows"], views, get_cap, self.ui, self.ranks, self.sell,
                                              self.cursor[0])
            _, linked = prep_sale_cycle.resolve(prior, views, cycles)
            for q, view in linked:
                if q["id"] in views:
                    raise ValueError("Duplicated sale between transactions")
                views[q["id"]] = view
                added.append(q)
            added.sort(key=lambda q: q["t_s"])
        if self.cursor:
            from . import prep_brief_move
            prior = dict(row, actions=row["actions"]+added)
            for q, view in prep_brief_move.collect(self.root/"brief_move_cache", [self.tag, self.cursor[1]],
                                                    prior, raw["rows"], get_cap, self.ui, self.ranks,
                                                    self.cursor[0]):
                if q["id"] in views:
                    raise ValueError("Duplicate brief hand drag")
                views[q["id"]] = view
                added.append(q)
            added.sort(key=lambda q: q["t_s"])
        updated = prep_pick.apply(dict(row, actions=row["actions"]+added), picks)
        extra = prep_bonus.supplements(updated, receipts, limits)
        extra.extend(prep_checkout.promotions(updated, limits))
        from . import prep_coupon, prep_sale_grant
        for sale in updated["actions"]:
            view = views.get(sale["id"])
            if coupon := prep_coupon.receipt(updated, sale, view, receipts):
                view["coupon"] = coupon
            if rule := prep_sale_grant.context(updated, sale, view, raw["rows"], self.sale_rules):
                view["sale_grant"] = rule
                if merge := prep_sale_grant.proposal(updated, sale, view, limits):
                    extra.append(merge)
        if gear:
            from . import prep_mimic, prep_copier, prep_radio
            by_id = {q["id"]: q for q in updated["actions"]}
            items = {v["id"]: v for v in gear.get("items", [])}
            plans = {}
            for key, item in items.items():
                if item.get("name") != prep_radio.RADIO:
                    continue
                name = (item.get("hover") or {}).get("prior_name")
                plan = prep_radio.plan(updated, by_id[key], item, views.get(key), self.singletons.get(name))
                if plan:
                    plans[key] = plan
            reads = prep_mimic.collect(self.root/"mimic_cache", self.tag, updated, gear, get_cap, self.ui,
                                       self.ranks, get_model, plans=plans)
            for key in plans:
                if observation := reads.pop(key, None):
                    merge = prep_radio.proposal(updated, by_id[key], items[key], views[key], observation, limits)
                    if merge:
                        extra.append(merge)
                        views[key]["radio"] = observation
            extra.extend(prep_copier.prepare(updated, raw["rows"], reads, views, gear, limits))
        # Supplemental purchases have no independent contact views. They may
        # share the same four-frame landing test as an initial promotion.
        updated["automatic"] = row["automatic"]+extra
        from . import prep_cascade, prep_hand_merge
        possible = prep_cascade.proposals(updated, views, limits, initial)
        if possible:
            joined = dict(updated, automatic=updated["automatic"]+possible)
            covered = prep_continuity.landings(joined, raw["rows"])
            if any(q["proof"].get("queued_extra") for q in possible):
                covered.update(prep_hand_merge.collect(self.root/"hand_merge_cache", self.tag, joined,
                                                       raw["rows"], get_cap, self.ranks, get_model))
            extra.extend(q for q in possible if q["id"] in covered)
            updated["automatic"] = row["automatic"]+extra
        returning = []
        if late:
            clips = prep_return.boundary(late, updated, self.raw(late)["rows"], raw["rows"])
            signature = [self.tag, late["key"], row["key"]]
            returning = prep_return.collect(self.root/"return_cache", signature, clips, get_cap, get_model)
        witnesses = prep_continuity.landings(updated, raw["rows"])
        witnesses.update(prep_hand_merge.collect(self.root/"hand_merge_cache", self.tag, updated,
                                                 raw["rows"], get_cap, self.ranks, get_model))
        for q in extra:
            if "panel_s" in q["proof"] or "radio_s" in q["proof"]:
                witnesses[q["id"]] = prep_copier.item_landing(q)
            elif "copy_s" in q["proof"]:
                cue = prep_copier.witness(q, views[q["proof"]["cause"]]["copier"])
                if cue:
                    witnesses[q["id"]] = cue
        from . import prep_effects, prep_freeze, prep_ready_probe
        shop = records(self.counter.shop/"cache"/(valid_id(row["shop_key"])+".jsonl"))
        if len(shop) != self.counter.windows[pair(row)]["frames"]:
            raise ValueError("Incomplete freeze evidence")
        toggles = prep_freeze.collect(updated, shop, changes)
        if gear:
            prep_effects.collect(updated, views, raw["rows"], shop, changes, rolls, get_cap)
        buttons = prep_ready_probe.collect(self.root/"ready_cache", self.tag, row, raw["rows"],
                                           get_cap, self.ui, self.cursor)
        from . import prep_camera, prep_receipt_slots
        landings = prep_receipt_slots.collect(self.root/"receipt_slot_cache", self.tag, updated, receipts,
                                               views, get_cap, self.ui, self.ranks)
        from . import prep_after_buy
        prep_after_buy.collect(self.root/"after_buy_cache", self.tag, updated, receipts, views, shop,
                               get_cap, self.ui, self.ranks)
        if self.cursor:
            from . import prep_sale_link
            prep_sale_link.collect(self.root/"sale_link_cache", [self.tag, self.cursor[1]], updated, views,
                                   get_cap, self.ui, self.ranks, self.sell, self.cursor[0], get_model)
            from . import prep_sale_exam
            prep_sale_exam.collect(self.root/"sale_exam_cache", [self.tag, self.cursor[1]], updated, views,
                                   get_cap, self.ui, self.ranks, self.sell, self.cursor[0], get_model)
        token_contacts = []
        if self.titles:
            from . import prep_token_probe
            token_contacts = prep_token_probe.collect(
                self.root/"token_cache", [self.tag, self.cursor[1]], updated, raw["rows"],
                get_cap, self.ui, self.ranks, self.cursor[0], self.titles)
        from . import prep_modal
        from .prep_boundary_probe import schedule
        edges = [schedule(raw["rows"], updated, last) for last in (False, True)]
        return dict(actions=added, automatic=extra, returning=returning, picks=picks, witnesses=witnesses,
                    gear_windows=edges,
                    resumed=prep_modal.collect(updated, raw["rows"], get_cap),
                    token_contacts=token_contacts,
                    receipt_slots=landings, cycles=cycles,
                    anchors=prep_camera.collect(updated, raw["rows"]),
                    rolls=rolls, cashouts=cashouts, buttons=buttons, toggles=toggles)
