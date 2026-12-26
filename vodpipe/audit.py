"""Local comparison, deliberately after inference. Writes no studio changes."""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import json
from .io import load, records, save, reference, field_id

ACTIONS={"g.buy":"buy","g.levelUp":"upgrade","g.refresh":"refresh","g.freeze":"freeze"}


def compare(root, jobs, out, game):
    indexes=records(out/"windows.jsonl")
    ids={w["round"] for w in indexes if w["game"]==game}
    originals={w["original"] for w in jobs if w["game"]==game and w["round"] in ids}
    if not ids or len(originals)!=1:
        raise ValueError("Select exactly one game in this batch")
    original=originals.pop()
    revision,actions=reference(root,original)
    labels=Path(root).resolve().parent/"stronghold-gym/third_party/stronghold-protocol/data/versions/act3autochess-v3_1_1"
    dictionary={}
    for name in ("chess","items"):
        dictionary.update({k:v.get("name") for k,v in json.loads(load(labels/(name+".json"))).items()})
    found=records(out/"candidates.jsonl")
    extent=max([a.get("round",0) for a in actions],default=0)
    audit={"game":game,"reference_revision":revision,"candidates_digest":field_id(found),
           "rounds":[],"attention":{},"unpaired":[]}
    stats=Counter()
    for n in sorted(ids):
        if n>extent:
            audit["unpaired"].append(n)
            continue
        human=[a for a in actions if a.get("round")==n and a["t"] in ACTIONS]
        sug=[a for a in found if a["game"]==game and a["round"]==n]
        expected=[(dictionary.get(a.get("identity")),a.get("slot")) for a in human if a["t"]=="g.buy"]
        got=[(a.get("name"),a.get("slot")) for a in sug if a["action"]=="buy"]
        stats["buy_studio"]+=len(expected)
        stats["buy_candidates"]+=len(got)
        stats["buy_name_match"]+=(Counter(x[0] for x in expected if x[0]) &
                                  Counter(x[0] for x in got if x[0])).total()
        stats["buy_name_slot_match"]+=(Counter(x for x in expected if x[0]) &
                                       Counter(x for x in got if x[0])).total()
        e=Counter(ACTIONS[a["t"]] for a in human)
        f=Counter("freeze" if a["action"]=="unfreeze" else a["action"] for a in sug)
        for label in ("upgrade","refresh","freeze"):
            stats[label+"_studio"]+=e[label]
            stats[label+"_candidates"]+=f[label]
        diffs=sorted(k for k in set(e)|set(f) if e[k]!=f[k])
        if expected!=got and "buy" not in diffs:
            diffs.append("buy")
        if diffs:
            buy_index=0
            for a in sug:
                key="freeze" if a["action"]=="unfreeze" else a["action"]
                if key=="buy":
                    if buy_index>=len(expected) or expected[buy_index]!=got[buy_index]:
                        audit["attention"][a["id"]]="order_or_slot"
                    buy_index+=1
                elif key in diffs:
                    audit["attention"][a["id"]]="count_mismatch"
        audit["rounds"].append({"round":n,"studio":dict(e),"seen":dict(f),"studio_buys":expected,
                                 "candidate_buys":got,"differences":diffs})
    audit["summary"]=dict(stats)
    save(out/"audit.json",json.dumps(audit,ensure_ascii=False,indent=2))
    return audit
