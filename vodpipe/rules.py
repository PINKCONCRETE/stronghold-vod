"""Pure temporal rules. Input is one preparation window, never a training label."""
from collections import Counter
from itertools import groupby
from .io import field_id


def vote(xs):
    counts=Counter(x for x in xs if x is not None).most_common(2)
    if not counts or len(counts)>1 and counts[0][1]==counts[1][1]:
        return None
    return counts[0][0]


def names(r):
    return tuple(c.get("name") if c["status"]=="offer" else "#" if c["status"]=="sold" else None
                 for c in r["cards"])


def ice(r):
    if isinstance(r.get("button_frozen"), bool):
        return r["button_frozen"]
    offers=[c for c in r["cards"] if c["status"]=="offer"]
    if not offers:
        return None
    return sum(bool(c.get("frozen")) for c in offers) > len(offers)/2


def change_count(a,b):
    return sum(x!=y and bool(x) and bool(y) for x,y in zip(a,b))


def stable(rows, metric):
    """Require two samples per state. One-frame overlays never become actions."""
    spans=[]
    pending=[]
    current=None
    for r in rows:
        val=metric(r)
        if val is None:
            continue
        if val!=current or pending and r["t"]-pending[-1]["t"]>1.6:
            if len(pending)>=2:
                spans.append((current,pending))
            current=val
            pending=[]
        pending.append(r)
    if len(pending)>=2:
        spans.append((current,pending))
    return spans


def visible_rows(rows, *, include_full=False):
    allowed = ("shop","full") if include_full else ("shop",)
    return [r for r in rows if r.get("view","shop") in allowed and r["anchor"]>=.84
            and not any(c["status"]=="cover" for c in r["cards"])
            and (r.get("empty_strip") or any(c.get("name") or c.get("face") for c in r["cards"]))]


def reliable(r):
    # Anonymous appearances can prove a change, but must never leak out as names.
    x=tuple(("face",c["face"]) if v is None and c.get("face") else v
            for c,v in zip(r["cards"],names(r)))
    return x if x.count(None)<=1 else None


def replaced_offer(a,b):
    # A known name appearing after a failed lookup is not itself evidence of a refresh.
    return b not in (None,"#") and a not in (b,None) and (
        a=="#" or isinstance(a,tuple)==isinstance(b,tuple))


def collapse(rows):
    # A promotion can temporarily replace a six-slot shop with three bonus choices.
    # Require a return to the same offers; a legitimately half-empty shop stays valid.
    spans=stable(rows,reliable)
    out=[]
    i=0
    while i<len(spans):
        now=spans[i][0]
        if out and len(now)==6 and now[:3]==("#",)*3 and len(out[-1][0])==6:
            old=out[-1][0]
            j=i
            while j<len(spans) and spans[j][0][:3]==("#",)*3:
                j+=1
            if j<len(spans) and len(spans[j][0])==6:
                nxt=spans[j][0]
                back=sum(x==y and x not in ("#",None) for x,y in zip(old,nxt))
                if back>=2 and change_count(now,old)>=3 and spans[j][1][0]["t"]-out[-1][1][-1]["t"]<24:
                    i=j
                    continue
        out.append(spans[i])
        i+=1
    return out


def side(seq,before):
    s=seq[-4:] if before else seq[:4]
    return {k:vote(r.get(k) for r in s) for k in ("gold","level","free")}


def refresh_trigger(prev, post, replaced, sold):
    """Use independent payment and offer signals. A sale by itself never qualifies."""
    if not replaced:
        return None
    left, right = prev[-1], post[0]
    if len(left["cards"]) != len(right["cards"]):
        return None
    old, new = side(prev, True), side(post, False)
    if old["level"] is not None and new["level"] is not None and old["level"] != new["level"]:
        return None

    def change(field):
        a, b = old[field], new[field]
        if a is None or b is None:
            return None
        # A single bad digit or animation frame must not trigger a payment.
        for chunk, value in ((prev[-4:], a), (post[:4], b)):
            if sum(r.get(field) == value for r in chunk) < 2:
                return None
        return b - a

    gold, free = change("gold"), change("free")
    signals = [name for name,delta in (("paid",gold), ("free",free)) if delta == -1]
    interrupted = right["t"] - left["t"] > 2
    conflict = gold is not None and free is not None and gold < 0 and free < 0
    supported = len(signals) == 1 and not sold and not interrupted and not conflict
    # Multi-card replacements remain available for review when the HUD is obscured.
    if len(replaced) < 2 and not supported:
        return None
    evidence = dict(changed_slots=replaced, gold_delta=gold, free_delta=free,
                    signals=signals, matched=supported)
    if conflict:
        evidence["payment_conflict"] = True
    return (signals[0] if supported else "unknown"), evidence


def detect(rows,window):
    if any(a["t"]>=b["t"] for a,b in zip(rows,rows[1:])):
        raise ValueError("Expected distinct increasing presentation times")
    # A change of viewport or a known perspective switch invalidates all previous slots.
    def context(r):
        return (r.get("viewport"),r.get("perspective","self"),r.get("segment"))
    return [event for key,group in groupby(rows,key=context) if key[1]=="self"
            for event in _interval(list(group),window)]


def _interval(rows, window):
    changes=[]
    def add(kind,prev,post,flags=(),trigger=None,**kw):
        left,right=prev[-1],post[0]
        start,end=left["t"],right["t"]
        a,b=side(prev,True),side(post,False)
        chosen=kw.get("slot")
        evidence=[]
        if kind=="buy" and chosen is not None:
            evidence=[r["t"] for r in rows if start<r["t"]<end and len(r["cards"])==len(left["cards"])
                      and r["cards"][chosen]["status"]=="cover"]
        facts=dict(game=window["game"],source=window["source"],round=window["round"],action=kind,
                   before_s=start,after_s=end,t_s=evidence[0] if evidence else end,
                   before=a,after=b,shop=list(names(left)),next_shop=list(names(right)),
                   proof={"before_frames":len(prev),"after_frames":len(post),
                          "confirm_frames":len(evidence)},**kw)
        if trigger is not None:
            facts["proof"]["trigger"]=trigger
        warnings=list(flags)
        if end-start>2.0:
            warnings.append("interrupted_view")
        if kind=="buy" and not evidence and (a["gold"] is None or b["gold"] is None or b["gold"]>=a["gold"]):
            warnings.append("cost_unverified")
        if kind=="buy" and kw.get("name") is None:
            warnings.append("unreadable_card")
        if kind=="refresh" and kw.get("payment")=="unknown":
            warnings.append("unknown_payment")
        facts.update(flags=warnings,status="candidate",id=field_id(facts)[:20])
        changes.append(facts)

    clean=visible_rows(rows,include_full=True)
    grouped=collapse(clean)
    for (first,prev),(second,post) in zip(grouped,grouped[1:]):
        if len(first)!=len(second):
            continue  # the level detector handles expansion independently
        if first==second:
            continue
        sold=[i for i,(a,b) in enumerate(zip(first,second)) if b=="#" and a!="#"]
        replaced=[i for i,(a,b) in enumerate(zip(first,second)) if replaced_offer(a,b)]
        if replaced:
            decision=refresh_trigger(prev,post,replaced,sold)
            if decision:
                pay,trigger=decision
                flags=["multi_change"] if sold else []
                if trigger.get("payment_conflict"):
                    flags.append("payment_conflict")
                add("refresh",prev,post,flags,trigger=trigger,payment=pay)
            elif sold:
                add("uncertain",prev,post,["conflicting_changes"])
            continue
        for slot in sold:
            card=prev[-1]["cards"][slot]
            flags=["order_unknown"] if len(sold)>1 else []
            if prev[-1].get("view")=="full":
                # Keep the exact warning. A roster limit and an equipment limit
                # affect different card kinds. Mixed or unreadable cases need review.
                limit=prev[-1].get("capacity")
                allowed={"equipment_full":"chess","roster_full":"item",None:"item"}
                if not card.get("kind") or card.get("kind")!=allowed.get(limit):
                    add("uncertain",prev,post,flags+["capacity_warning"],slot=slot,capacity=limit)
                    continue
                flags.append("capacity_warning")
            add("buy",prev,post,flags,
                slot=slot,name=card.get("name"),kind_of_card=card.get("kind"),reader=card.get("via"),
                **({"capacity":prev[-1]["capacity"]} if prev[-1].get("capacity") else {}))
    usable=[r for _,samples in grouped for r in samples]
    levels=stable(usable,lambda r:r.get("level"))
    highest=levels[0][0] if levels else None
    for (lv,prev),(nxt,post) in zip(levels,levels[1:]):
        if lv!=highest or nxt<=highest:
            continue
        if nxt-lv>1:
            add("uncertain",prev,post,["missed_level"],from_level=lv,to_level=nxt)
        else:
            add("upgrade",prev,post,from_level=lv,to_level=nxt)
        highest=nxt
    frosts=stable(usable,ice)
    for (a,prev),(b,post) in zip(frosts,frosts[1:]):
        if a!=b and reliable(prev[-1])==reliable(post[0]):
            direct=all(any(r.get("button_frozen") is value for r in part)
                       for part,value in ((prev[-4:],a),(post[:4],b)))
            add("freeze" if b else "unfreeze",prev,post,
                trigger={"button":direct,"from_frozen":a,"to_frozen":b})
    return sorted(changes,key=lambda x:(x["t_s"],x.get("slot",-1)))


def assemble(out):
    from pathlib import Path
    from .io import records, jsonl, valid_id
    out=Path(out)
    results=[]
    for win in records(out/"windows.jsonl"):
        rows=records(out/"cache"/(valid_id(win["key"])+".jsonl"))
        if len(rows)!=win["frames"]:
            raise ValueError("Incomplete cache")
        results.extend(detect(rows,win))
    jsonl(out/"candidates.jsonl",results)
    return results
