"""Assemble one local, evidence-linked review. No server or external requests."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
from urllib.parse import quote

from .board_context import checked_time, index, pair
from .board_end import source_for
from .board_scan import bounded_jobs
from .io import field_id, jsonl, load, records, save
from .prep_gym import decision, journal
from .prep_loadout import effective_action


def _key(row):
    return field_id({k: v for k, v in row.items() if k != "key"})


def _entry(q, row, intents, gear, all_events, motion=None):
    q = effective_action(q, gear)
    proof = q.get("proof", {})
    points = []
    def add(label, t):
        if t is None:
            return
        if not row["start"]-.05 <= checked_time(t) <= row["t"]:
            raise ValueError("Evidence outside the preparation window")
        points.append([label, t])
    add("操作前", max(row["start"], q["before_s"]-.20))
    add("触发帧", q["t_s"])
    add("操作后", min(row["t"], q["after_s"]+.20))
    for field, label in (("before", "合成前"), ("after", "合成后")):
        part = proof.get(field)
        if isinstance(part, dict):
            add(label, part.get("t"))
    for field, label in (("name_times", "名字"), ("aim_times", "方向框"),
                         ("panels", "出售框"), ("zero_frames", "零费卡")):
        times = proof.get(field, [])
        if times:
            add(label, times[len(times)//2])
    add("原槽依据", proof.get("seller_seen"))
    if proof.get("basis") == "button_ice":
        add("切换前卡面", proof["before_ice"][-1])
        add("冻结键切换", proof["button"][2])
        add("冰层确认", proof["after_ice"][-1])
    if q["action"] in ("ready", "ready_window") and "basis" in proof:
        add("原先按钮", proof["from_s"])
        if proof["touch"]:
            add("准备键指针", proof["touch"][-1])
        add("切换后的按钮" if proof["basis"] == "button_recheck" else "锁定箭头", proof["to_s"])
        add("状态持续", proof["sustained_s"])
    add("金币到账", proof.get("gain_at"))
    add("按钮重现", proof.get("reappeared"))
    if q["action"] in ("band", "band_window"):
        for key, label in (("preview", "复奏预览"), ("confirm", "确认选择"), ("selected", "已选定策略")):
            if proof.get(key):
                add(label, proof[key][len(proof[key])//2])
    if q["action"] in ("choice", "choice_window"):
        add("选择面板", proof["opened"])
        for key, label in (("confirm", "确认按钮"), ("marked", "本人标记"), ("read_at", "选项名称")):
            if proof.get(key):
                add(label, proof[key][len(proof[key])//2])
    for change in proof.get("receipts", []):
        add("先前取得", change["t"])
    cause = all_events.get(proof.get("cause"))
    if cause:
        add("触发来源", proof.get("receipt_s", cause["t_s"]))
    add("奖励出现", proof.get("offer_s"))
    for other in all_events.values():
        if other.get("parent") == q["id"]:
            label = "复奏" if other.get("reason") == "reprise_extra" else "选择"
            add(label+" · "+(other.get("name") or "未读清"), other["t_s"])
    flags = list(q["flags"])
    if motion:
        if (q["action"] not in ("drag", "move") or q["dest"] != motion["dest"]
                or q["origin"] and q["origin"] != motion["origin"]):
            raise ValueError("Motion evidence is not for this drag")
        for side, label in (("before", "拖动前小人"), ("after", "拖动后小人")):
            for slot, v in motion[side].items():
                times = v["times"]
                if not times or not set(times).issubset(proof["slot_times"][side]):
                    raise ValueError("Motion evidence crosses a drag")
                add(label+" · "+v["name"], times[len(times)//2])
        if motion.get("opening"):
            if motion["opening"]["t"] != row["t"]:
                raise ValueError("Mismatched motion endpoint")
            add("开战时再看", row["t"])
    if gear:
        hover, dialog = gear.get("hover"), gear.get("dialog")
        if hover:
            add("此前格位", hover.get("prior_t"))
            add("物品悬停", hover["t"])
        if dialog:
            add("替换面板", dialog["start"])
            add("最后指针", dialog["t"])
        if gear.get("later"):
            add("再次查看", gear["later"]["t"])
        check = gear.get("loadout") or gear.get("reorder")
        if check:
            name = "物品栏" if gear.get("reorder") else "物品栏和装备格"
            for side, field, label in (("prior", "before", name+" · 前"),
                                       ("later", "after", name+" · 后")):
                times = check[side]
                if not times or not set(times).issubset(proof["slot_times"][field]):
                    raise ValueError("Equipment samples cross a drag boundary")
                add(label, times[len(times)//2])
        flags = sorted(set(flags + gear["flags"]))
    observed = {k: q[k] for k in ("id", "action", "intent", "automatic", "name", "target_name", "slot",
                "before_s", "after_s",
                "t_s", "verb", "origin", "dest", "from_level", "to_level", "ready", "payment",
                "reason", "options", "parent", "kind_of_card", "before", "after", "panel",
                "screen_slot", "screen_names", "band_id") if k in q}
    projection = intents.get(q["id"])
    if row.get("drag_names"):
        from .prep_drag_names import describe
        title = describe(q, row["drag_names"])
        if title:
            observed["drag_name"] = title
            add("拖动标题 · 首帧", title["first"])
            add("拖动标题 · 末帧", title["last"])
    if "drag_start" in proof and row.get("panel_reads"):
        panel = [v for v in row["panel_reads"] if proof["drag_start"] <= v["t"] <= q["t_s"]]
        if panel:
            observed["panel_check"] = dict(frames=len(panel), first=panel[0]["t"], last=panel[-1]["t"],
                                            sale=min(v["panel_scores"]["sale"] for v in panel),
                                            detail=min(v["panel_scores"]["range"] for v in panel))
            add("蓝色地形 · 拖动面板", panel[len(panel)//2]["t"])
    return dict(**observed, round=row["round"], flags=flags, proof=proof, equipment=gear, motion=motion,
                evidence=sorted(points, key=lambda p: p[1]), projection=projection)


def _choice(v, row, prior):
    opening = row["round"] == 1
    if ((not opening and not prior) or _key(v) != v["key"] or v["source"] != row["source"]
            or v["previous_key"] != (prior["key"] if prior else None) or v["trace_key"] != row["key"]
            or not (prior["t"] if prior else -1) < checked_time(v["start"]) < checked_time(v["end"]) == row["start"]):
        raise ValueError("Stale or overlapping pre-shop choice")
    q = v["event"]
    if not q:
        if v["projection"] is not None:
            raise ValueError("Missing pre-shop event")
        return None
    actions = ("band", "band_window") if opening else ("choice", "choice_window")
    if (q["action"] not in actions or decision(q) != v["projection"]
            or not v["start"] <= checked_time(q["before_s"]) <= checked_time(q["t_s"])
            <= checked_time(q["after_s"]) < v["end"]):
        raise ValueError("Invalid pre-shop event")
    if "screen_names" in q or "screen_reads" in q["proof"]:
        proof = q["proof"]
        reads = proof.get("screen_reads", [])
        names = q.get("screen_names", [])
        if (q["action"] != "choice" or len(names) != 6 or len(reads) != 6
                or not proof["confirm"] or q["t_s"] != proof["confirm"][-1]
                or not 0 <= q["screen_slot"] < 6):
            raise ValueError("Invalid pre-selection layout")
        for name, read in zip(names, reads):
            if name is None and read is None:
                continue
            stamps = [checked_time(t) for t in read["times"]] if read else []
            if (not name or not read or read["name"] != name or len(stamps) < 2
                    or stamps != sorted(set(stamps)) or stamps[-1]-stamps[0] < .13
                    or not v["start"] <= proof["opened"] <= stamps[0] < stamps[-1] <= q["t_s"]):
                raise ValueError("Name is not supported by pre-selection evidence")
        if q.get("name") and names[q["screen_slot"]] not in (None, q["name"]):
            raise ValueError("Pre-selection name disagrees with selected card")
    return _entry(q, dict(row, start=v["start"], t=v["end"]), {q["id"]: v["projection"]}, None, {})


def project(rows, contexts, intents, items=(), choices=(), moves=(), ledgers=()):
    """Check every join, including the case where old optional files were left behind."""
    traces, context = index(rows), index(contexts)
    if not rows or len({r["game"] for r in rows}) != 1 or len({r["source"] for r in rows}) != 1:
        raise ValueError("One game and one source are required for synchronized playback")
    if traces.keys() != context.keys():
        raise ValueError("Mismatched context and preparation rounds")
    drafts = index(choices)
    paths = index(moves)
    tracking = index(ledgers)
    if tracking and tracking.keys() != traces.keys():
        raise ValueError("Missing ledger rounds")
    if paths and paths.keys() != traces.keys():
        raise ValueError("Missing movement checks")
    if drafts.keys()-traces.keys():
        raise ValueError("Mismatched pre-shop rounds")
    gear = index(items)
    if gear and (gear.keys() != traces.keys() or any(
            gear[k]["trace_key"] != traces[k]["key"] or gear[k]["source"] != traces[k]["source"] for k in gear)):
        # A later scan without --gear can leave a previous file in the directory.
        gear = {}
    if gear and list(journal(rows, gear.values())) != intents:
        gear = {}
    if list(journal(rows, gear.values())) != intents:
        raise ValueError("Intent journal does not match the selected preparation")
    by_event = {(v["trace_key"], v["id"]): v for v in intents}
    rounds = []
    sources = {}
    end = -1.
    for key in sorted(traces):
        row, ledger = traces[key], context[key]
        if (_key(row) != row["key"] or _key(ledger) != ledger["key"]
                or ledger["source"] != row["source"] or ledger["board_key"] != row["board_key"]
                or ledger["t"] != row["t"]):
            raise ValueError("Preparation and roster do not belong to the same scan")
        if not end < checked_time(row["start"]) < checked_time(row["t"]):
            raise ValueError("Overlapping or out-of-order preparation intervals")
        end = row["t"]
        entries = sorted(row["actions"]+row["automatic"], key=lambda e: (e["t_s"], e["id"]))
        if tracking:
            extra = tracking[key].get("extra_actions", [])+tracking[key].get("extra_automatic", [])
            entries = sorted(entries+extra, key=lambda e: (e["t_s"], e["id"]))
        if any(not row["start"]-.05 <= checked_time(v["before_s"]) <= checked_time(v["t_s"])
               <= checked_time(v["after_s"]) <= row["t"] for v in entries):
            raise ValueError("Invalid decision interval")
        events = {q["id"]: q for q in entries}
        if len(entries) != len(events):
            raise ValueError("Duplicate event ID within a round")
        equipment = {q["id"]: q for q in gear.get(key, {}).get("items", [])}
        if equipment.keys()-events.keys():
            raise ValueError("Unknown equipment event")
        decisions = {i: by_event[(row["key"], i)] for i in events if (row["key"], i) in by_event}
        motion = {}
        if key in paths:
            links = paths[key]
            motion = {e["id"]: e for e in links["links"]}
            if (_key(links) != links["key"] or links["trace_key"] != row["key"]
                    or links["source"] != row["source"] or motion.keys()-events.keys()
                    or len(motion) != len(links["links"])):
                raise ValueError("Stale or duplicate movement evidence")
        timeline = [_entry(q, row, decisions, equipment.get(q["id"]), events, motion.get(q["id"])) for q in entries]
        start = row["start"]
        if key in drafts:
            extra = _choice(drafts[key], row, traces.get((row["game"], row["round"]-1)))
            if extra:
                if extra["id"] in events:
                    raise ValueError("Duplicate pre-shop event")
                timeline.insert(0, extra)
                start = min(t for _, t in extra["evidence"])
        rounds.append(dict(n=row["round"], start=start, end=end, trace=row["key"],
                           prior=dict(Counter(v["name"] for v in ledger["previous"])),
                           reserve=dict(Counter(v["name"] for v in ledger["reserve"])),
                           buys=ledger["buys"], changes=ledger["changes"], hints=ledger["hints"],
                           entries=timeline))
        if tracking:
            from .prep_checks import attach
            prior = row["game"], row["round"]-1
            warning = context.get(prior, {}).get("warning")
            reidentified = any(p.get("reidentified") for p in tracking[key]["bridges"])
            if reidentified and warning != "late_view":
                raise ValueError("Unexpected roster after a cut")
            previous = tracking.get(prior) if not warning or reidentified else None
            if prior not in traces:
                sources.clear()
            sources.update({(row["round"], q["id"]): q for q in row["actions"]})
            rounds[-1]["track"] = attach(timeline, row, tracking[key], gear.get(key), previous, traces.get(prior),
                                         sources)
            if any(tracking[key].get(k) for k in ("token_contacts", "token_decisions", "token_aim")):
                from . import prep_token_moves
                from .prep_timeline import proposal
                updated = dict(row, actions=row["actions"]+tracking[key].get("extra_actions", []),
                               automatic=row["automatic"]+tracking[key].get("extra_automatic", []))
                for q, step, evidence in prep_token_moves.replay(updated, tracking[key]):
                    if q["id"] in events:
                        raise ValueError("Duplicate summon observation")
                    entry = _entry(q, row, {}, None, events)
                    entry.update(track=step, raw_intent=None, raw_flags=[])
                    entry["candidate"] = proposal(entry, step)
                    entry["evidence"].extend(evidence)
                    entry["evidence"].sort(key=lambda p: p[1])
                    events[q["id"]] = q
                    timeline.append(entry)
                timeline.sort(key=lambda e: (e["t_s"], e["id"]))
            if tracking[key].get("buttons") or tracking[key].get("toggles"):
                from . import prep_freeze, prep_ready
                from .prep_timeline import proposal
                changes = {q["id"]: q["roll"] for q in timeline if q.get("roll")}
                updated = dict(row, actions=row["actions"]+tracking[key].get("extra_actions", []))
                controls = list(prep_ready.reconstruct(row, tracking[key].get("buttons", [])))
                controls.extend(prep_freeze.reconstruct(updated, tracking[key].get("toggles", []), changes))
                for q in controls:
                    if q["id"] in events:
                        raise ValueError("Duplicate control event")
                    entry = _entry(q, row, {}, None, events)
                    entry.update(button_check=q["proof"]["basis"], raw_intent=None, raw_flags=[])
                    entry["candidate"] = proposal(entry, None)
                    timeline.append(entry)
                    events[q["id"]] = q
                timeline.sort(key=lambda e: (e["t_s"], e["id"]))
            from .prep_timeline import order_entries
            order_entries(timeline)
            from .prep_lineage import relations
            links = relations(timeline)
            for q in timeline:
                if q["id"] in links:
                    q["lineage"] = links[q["id"]]
    return dict(schema=1, game=rows[0]["game"], rounds=rounds, profile=field_id(rounds))


def render(data, src=""):
    # Do not interpolate user-controlled names into HTML, file URLs or JS code.
    raw = json.dumps(dict(data, video=src), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    raw = raw.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    html = load(Path(__file__).with_name("prep.html"))
    script = load(Path(__file__).with_name("prep-ledger.js")) if any("track" in r for r in data["rounds"]) else ""
    return html.replace("/*LEDGER*/", script).replace("/*INPUT*/", raw)


def build(out, game, jobs=None, *, batch=False, choices=False, moves=False, ledger=False, timeline=False,
          board_coordinates=False):
    base = Path(out)
    if timeline and not ledger:
        raise ValueError("Exporting a review timeline requires --ledger")
    if board_coordinates and not ledger:
        raise ValueError("--board-coordinates requires --ledger")
    folder = base if batch else base/"prep"/f"game-{game}"
    if not (folder/"prep_trace.jsonl").is_file():
        raise ValueError("Run prep-trace for this game, or use --batch to read an --all scan")
    def selected(file):
        return [v for v in records(folder/file) if v["game"] == game]
    rows = selected("prep_trace.jsonl")
    items = selected("prep_items.jsonl") if (folder/"prep_items.jsonl").is_file() else []
    drafts = records(folder/(f"prep_choices-{game}.jsonl" if batch else "prep_choices.jsonl")) if choices else []
    paths = selected("prep_moves.jsonl") if moves else []
    ledgers = selected(f"prep_ledger-{game}.jsonl" if batch else "prep_ledger.jsonl") if ledger else []
    if moves and not paths or choices and not drafts or ledger and not ledgers:
        raise ValueError("No matching optional evidence")
    data = project(rows, selected("board_context.jsonl"), selected("prep_intents.jsonl"), items, drafts, paths, ledgers)
    if board_coordinates:
        from .prep_coordinates import attach
        attach(data["rounds"])
        data["profile"] = field_id(data["rounds"])
    name = "ledger" if ledger else "prep"
    page = folder/(f"{name}-game-{game}.html" if batch else f"{name}.html")
    src = ""
    if jobs is not None:
        boards = index(records(base/"boards.jsonl"))
        tasks = index(list(bounded_jobs(jobs, jobs)))
        paths = set()
        for r in rows:
            board = boards[pair(r)]
            if board["key"] != r["board_key"]:
                raise ValueError("Opening no longer matches the preparation trace")
            paths.add(source_for(board, tasks.get(pair(r))))
        if len(paths) != 1:
            raise ValueError("Synchronized review requires a single recording")
        # Relative path only, under an explicit opt-in. Do not copy media.
        try:
            relative = Path(os.path.relpath(next(iter(paths)), page.parent.resolve()))
        except ValueError as exc:
            raise ValueError("Cannot link across volumes. Omit --link-video and open the recording locally.") from exc
        src = quote(relative.as_posix(), safe="/")
    html = render(data, src)
    if timeline:
        from .prep_timeline import timeline as export
        jsonl(folder/(f"prep_timeline-{game}.jsonl" if batch else "prep_timeline.jsonl"), export(data))
    save(page, html)
    return page
