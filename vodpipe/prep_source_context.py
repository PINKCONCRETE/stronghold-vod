"""Bind optional item source hints to the same game, round and physical shelf.

No candidate here changes an inventory. A later drag needs its own evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import prep_item_sources as grants, prep_source_layers as layers
from .io import field_id, load
from .prep_contacts import window


def _pack(rules):
    return {name: dict(r, tiers={str(k): names for k, names in r["tiers"].items()})
            for name, r in rules.items()}


def _unpack(rules):
    return {name: dict(r, tiers={int(k): names for k, names in r["tiers"].items()})
            for name, r in rules.items()}


class Reader:
    def __init__(self, cache, sight, chess, items, badges=None, coins=None):
        files = [Path(chess), Path(items)]
        if files[0].resolve().parent != files[1].resolve().parent:
            raise ValueError("Use item source tables from one version directory")
        files[1:1] = [files[0].with_name("garrisons.json")]
        files.extend(files[0].with_name(k+".json") for k in ("choices", "bonds"))
        gains, rules = grants.catalogue(*(json.loads(load(p)) for p in files))
        self.cache = cache
        self.rules = rules
        self.badges = layers.templates(badges, rules) if badges else {}
        self.signature = layers.profile(sight, badges) if badges else None
        self.coins = {}
        if coins:
            from .prep_source_income import templates
            self.coins = templates(coins)
        self.tables = dict(gains=_pack(gains), layers=_pack(rules))
        self.profile = field_id(self.tables)

    def read(self, row, get_cap, ui):
        frames = layers.cached(self.cache, self.signature, row, get_cap, ui, self.badges) if self.badges else []
        return dict(profile=self.profile, tables=self.tables, observations=frames)


def contextualize(data, row, previous, prior):
    if field_id(data["tables"]) != data["profile"]:
        raise ValueError("Different equipment source rules")
    frames = data["observations"]
    if any(not row["start"] <= t < row["t"] for t, _ in frames):
        raise ValueError("Badge observations outside preparation")
    prior_data = (prior or {}).get("item_sources")
    if not prior_data or prior_data["profile"] != data["profile"]:
        return dict(data, intervals={})
    intervals = layers.boundary(previous, row, prior_data["observations"], frames,
                               data["tables"]["layers"])
    return dict(data, intervals=intervals)


class History:
    """One scratch inventory for each trial. Rejected hypotheses have no side effects."""

    def __init__(self, context):
        self.gains = _unpack(context["tables"]["gains"])
        self.pools = _unpack(context["tables"]["layers"])
        self.edges = context["intervals"]
        self.trail = grants.Trail(self.gains)
        self.steps = []

    def options(self, q, name, before, rule):
        if not name:
            return
        tier = rule[0] if rule else None
        choices = []
        for slot, item in before.items():
            if not slot.startswith("t") or item.get("name") not in (None, name):
                continue
            record = self.trail.match(slot, item)
            if record and name in record["names"] and tier in (None, record["tier"]):
                choices.append(dict(slot=slot, ref=record["ref"], event=record["id"], t=record["t"],
                                    kind=record["kind"], source=record["source"], names=record["names"],
                                    assumed=record["assumed"]))
        possible = []
        for label, edge in self.edges.items():
            pool = self.pools[label]
            if not edge["crossed"] or edge["after"]["times"][-1] >= window(q)[0]:
                continue
            names = pool["tiers"].get(tier, [])
            if name in names:
                possible.append(dict(source=label, names=names, assumed=pool["assumed"],
                                     before=edge["before"]["value"], after=edge["after"]["value"],
                                     crossed=edge["crossed"], t=edge["after"]["times"][-1]))
        if choices or possible:
            return dict(name=name, items=sorted(choices, key=lambda v: v["slot"]),
                        pools=sorted(possible, key=lambda v: v["source"]))

    def record(self, event, step):
        result = {}
        if event["action"] in ("equip", "item_drag"):
            rule = (step.get("evidence") or {}).get("item_rule")
            if options := self.options(event, step.get("name"), step["before"], rule):
                result.update(options)
                if step["applied"]:
                    for item in options["items"]:
                        if item["ref"] == step.get("ref") and item["slot"] == step.get("origin"):
                            result["linked"] = item["event"]
        if grant := self.trail.advance(step):
            result["gain"] = {k: v for k, v in grant.items() if k != "slot_now"}
        self.steps.append(step)
        return result or None


def validate(row, ledger, previous_row, previous, events, items=None):
    data = ledger.get("item_sources")
    if not data:
        if any("item_source" in step or "source_review" in step or "source_recheck" in step.get("flags", [])
               or "source_part" in step or "item_landing" in step
               or "item_followup" in step or "item_followup" in step.get("flags", [])
               or step.get("basis") in ("item_continuation", "bench_before_item")
               for step in ledger["steps"]):
            raise ValueError("Missing equipment source evidence")
        return
    if contextualize(data, row, previous_row, previous) != data:
        raise ValueError("Unrelated source thresholds")
    history = History(data)
    if len(events) != len(ledger["steps"]):
        raise ValueError("Incomplete equipment source history")
    for event, step in zip(events, ledger["steps"]):
        if event["id"] != step["id"] or history.record(event, step) != step.get("item_source"):
            raise ValueError("Equipment source is not supported by this inventory")
    from . import prep_source_review
    prep_source_review.validate(row, events, ledger, items or {})
