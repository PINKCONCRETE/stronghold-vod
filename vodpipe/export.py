"""Emit only human-approved action labels, never raw video, personal paths or candidate scores."""
from __future__ import annotations
import json
import re
from .io import field_id, records, load, jsonl

VALID={"buy","upgrade","freeze","unfreeze","refresh"}


def checked_rows(events,review,groups):
    if review.get("digest")!=field_id(events):
        raise ValueError("Review digest mismatch. Reopen the matching review page.")
    decisions=review.get("changes")
    event_ids={e["id"] for e in events}
    if not isinstance(decisions,dict) or len(event_ids)!=len(events) or set(decisions)-event_ids:
        raise ValueError("Invalid or duplicate decision IDs")
    for event in events:
        if event["id"] not in decisions:
            continue
        d=decisions[event["id"]]
        if not isinstance(d,dict) or d.get("choice") not in {"keep","skip"}:
            raise ValueError("Unknown review decision")
        if d["choice"]=="skip":
            continue
        action=d.get("action")
        if action not in VALID:
            raise ValueError("Action not resolved")
        slot=name=payment=None
        if action=="buy":
            slot=d.get("slot")
            name=d.get("name")
            if type(slot)!=int or not 0<=slot<len(event["shop"]):
                raise ValueError("Invalid shop slot")
            if not isinstance(name,str) or not re.fullmatch(r"[\w·•一-鿿（）\- ]{1,48}",name) or not name.strip():
                raise ValueError("Missing or invalid card name")
            name=name.strip()
        if action=="refresh":
            payment=d.get("payment")
            if payment not in ("paid","free"):
                raise ValueError("Unresolved refresh payment")
        # Keep only a minimum set of labels. Frame maps stay in the private evidence store.
        yield dict(schema="vodpipe.action.1",source_group=groups[event["source"]],
                   game=event["game"],round=event["round"],action=action,slot=slot,name=name,
                   payment=payment,reviewed=True)


def export(out,review,destination):
    events=records(out/"candidates.jsonl")
    groups={v:field_id(["vodpipe.source.1",v])[:20] for v in {e["source"] for e in events}}
    labels=list(checked_rows(events,json.loads(load(review)),groups))
    if not labels:
        raise ValueError("No confirmed labels. Existing exports were not touched.")
    if destination.exists() or destination.suffix.lower()!=".jsonl":
        raise ValueError("Choose a new local .jsonl file")
    jsonl(destination,labels)
    return len(labels)
