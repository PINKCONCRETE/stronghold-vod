"""Read-only candidates, revisioned local decisions and explicit checked-label exports."""
from __future__ import annotations

import json
import math
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .export import VALID, checked_rows
from .io import field_id, records, valid_id
from .prep_index import _compact

ACTIONS = {
    "buy": "购买", "refresh": "刷新", "upgrade": "升本", "freeze": "冻结", "unfreeze": "解冻",
    "move": "调位", "deploy": "部署", "swap": "交换", "reorder": "整理备战区", "withdraw": "撤回",
    "turn": "转向", "return": "拿起放回", "sell": "出售", "equip": "穿戴装备", "use": "使用物品",
    "item_move": "整理物品", "ready": "准备", "cancel": "取消准备", "choice": "回合选择",
    "reward": "领取奖励", "band": "选择策略", "promote": "自动晋升", "token_move": "移动召唤物",
    "drag": "干员拖动", "item_drag": "物品拖动", "observe": "画面观察"
}
MOVES = {"move", "deploy", "swap", "reorder", "withdraw", "turn", "return", "item_move", "token_move", "drag", "item_drag"}
FACES = {"", "上", "下", "左", "右"}
SPECIAL = {"loose": "拖动待核", "rollCost": "扣费待核", "unknownGear": "物品待核"}


class Conflict(ValueError):
    """A newer write exists. Keep the other tab's work intact."""


def plain(text, limit=48):
    if not isinstance(text, str) or len(text) > limit or any(ord(c) < 32 for c in text):
        raise ValueError("字段格式不正确或内容过长")
    return text.strip()


def suggestion(row, compact):
    prop = row.get("proposal") or {}
    obs, intent = prop.get("observed", {}), prop.get("intent", {})
    action = row["action"]
    verb = obs.get("verb") or compact.get("verb")
    code = intent.get("t")
    if code == "g.move" or action in {"drag", "move", "token_move"}:
        if (intent.get("to") or {}).get("area") == "temp":
            action = "item_move"
        elif action != "token_move":
            action = {"retreat": "withdraw", "recall": "withdraw", "reselected": "return"}.get(verb,
                        verb if verb in MOVES else ("move" if code else action))
    elif code == "g.equip":
        action = "use" if compact.get("basis") == "consumed" else "equip"
    elif code and code != "g.freeze":
        action = {"g.levelUp": "upgrade"}.get(code, code.removeprefix("g."))
    if code == "g.freeze":
        if obs.get("frozen") is not None:
            action = "freeze" if obs["frozen"] else "unfreeze"
        elif obs.get("action") in ("freeze", "unfreeze"):
            action = obs["action"]
    if not code and action == "refresh" and compact.get("roll") in ("item", "same", "purchase_only", "reward_return"):
        action = "observe"
    if action == "ready" and intent.get("ready") is False:
        action = "cancel"
    if action not in ACTIONS:
        action = "observe"
    tr = row.get("track") or {}
    payment = obs.get("payment") or row.get("payment")
    return dict(action=action, name=compact.get("name") or "", origin=obs.get("origin") or tr.get("origin") or "",
                dest=obs.get("dest") or tr.get("dest") or "", peer=tr.get("other") or "",
                target=obs.get("target_name") or tr.get("target") or "",
                facing=obs.get("screen_facing") or tr.get("facing") or "",
                slot=intent.get("slot", row.get("slot")), payment=payment if payment in ("paid", "free") else "",
                level=obs.get("to_level", row.get("to_level")), option=intent.get("idx", obs.get("screen_slot")))


def _label(value, keep):
    action = value.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError("请选择动作类型")
    result = {"action": action}
    if action not in ("refresh", "upgrade", "ready", "cancel", "freeze", "unfreeze"):
        result["name"] = plain(value.get("name", ""))
    if action in MOVES or action in {"sell", "equip", "use", "promote"}:
        for key in ("origin", "dest"):
            result[key] = plain(value.get(key, ""))
        if action in {"swap", "reorder", "item_move"}:
            result["peer"] = plain(value.get("peer", ""))
        if action in {"equip", "use", "item_drag"}:
            result["target"] = plain(value.get("target", ""))
        if action not in {"sell", "equip", "use", "item_drag", "item_move"}:
            result["facing"] = plain(value.get("facing", ""))
        if result.get("facing", "") not in FACES:
            raise ValueError("请核对朝向")
    if action == "refresh":
        result["payment"] = value.get("payment", "")
        if result["payment"] not in ("free", "paid", "") or keep and not result["payment"]:
            raise ValueError("请选择免费刷新或金币刷新")
    for key, kinds, lo, hi in [("slot", {"buy"}, 0, 5), ("option", {"reward", "choice"}, 0, 5),
                                ("level", {"upgrade"}, 2, 6)]:
        if action in kinds:
            nr = value.get(key)
            if nr is not None and (type(nr) is not int or not lo <= nr <= hi):
                raise ValueError("槽位、选项或等级超出范围")
            result[key] = nr
    if keep and action == "buy" and (not result["name"] or result["slot"] is None):
        raise ValueError("购买需要填写卡名和槽位")
    if keep and action == "swap" and not (result.get("origin") and result.get("dest")):
        raise ValueError("交换需要填写起点和终点")
    return result


class Batch:
    def __init__(self, key, label, source, file, *, shop=False, item_notes=None):
        self.key = valid_id(key)
        self.label = label
        self.source = source
        self.shop = shop
        self.raw = records(file)
        self.digest = field_id(self.raw)
        self.games = {r["game"]: r["source"] for r in source["jobs"]}
        self.groups = {s: field_id(["vodpipe.source.1", s])[:20] for s in set(self.games.values())}
        self.rows, self.index, self.notes = [], {}, {}
        if item_notes:
            for r in records(item_notes):
                item = r.get("original") or {}
                if item.get("reviewed") is True:
                    self.notes[r["id"]] = (r["game"], r["round"], item.get("note", ""), item.get("verdict", ""))
        pairs = {(w["game"], w["round"]) for w in source["jobs"]}
        for row in self.raw:
            rid, g, n = valid_id(row["id"]), row["game"], row["round"]
            if (g, n) not in pairs or self.games[g] != row.get("source", self.games[g]) or rid in self.index:
                raise ValueError("事件与片段清单不符或事件编号重复")
            self.index[rid] = row
            if self.shop:
                item = dict(name=row.get("name"), tags=[])
            else:
                item = _compact(row, {})
            tags = item["tags"]
            focus = "shop" if self.shop and row.get("flags") else next((k for k in SPECIAL if k in tags), "")
            mark = self.notes.get(rid, ())[:2] == (g, n)
            stamp = float(row.get("event_s", row["t_s"]))
            if not math.isfinite(stamp) or stamp < 0:
                raise ValueError("事件时间无效")
            self.rows.append(dict(id=rid, game=g, round=n, time=stamp, focus=focus, noted=mark,
                                  kind=row.get("kind", "player_candidate"), **suggestion(row, item)))
        self.rows.sort(key=lambda x: (x["game"], x["round"], x["time"]))
        self.by_id = {r["id"]: r for r in self.rows}

    def meta(self):
        return dict(id=self.key, name=self.label, source=self.source["id"], shop=self.shop,
                    total=len(self.rows), games=len({r["game"] for r in self.rows}),
                    rounds=len({(r["game"], r["round"]) for r in self.rows}), digest=self.digest)

    @staticmethod
    def evidence(row, track):
        """Small, inspectable clues. These do not change a decision or enter the export."""
        facts = []
        before, after = (row.get(k) or {} for k in ("before", "after"))
        for k, label in [("gold", "金币"), ("free", "免费次数"), ("level", "等级")]:
            if k in before or k in after:
                pair = ["未知" if item.get(k) is None else str(item[k]) for item in (before, after)]
                facts.append([label, " → ".join(pair)])
        for k, label in (("shop", "操作前"), ("next_shop", "操作后")):
            if row.get(k):
                facts.append([label, " · ".join("售出" if n == "#" else n or "未知" for n in row[k])])
        roll = track.get("roll") or {}
        if roll.get("changed"):
            facts.append(["变化卡槽", "、".join(str(i+1) for i in roll["changed"])])
        if roll.get("credit") is not None:
            facts.append(["可见免费次数", str(roll["credit"])])
        states = {"same": "卡面未变", "purchase_only": "仅发现购买", "reward_return": "奖励面板关闭",
                  "item": "物品影响", "freeze": "冻结状态变化", "uncertain": "支付方式不明",
                  "credit_visible": "可见免费标记，待核对扣费"}
        if roll.get("status") in states:
            facts.append(["商店复查", states[roll["status"]]])
        if header := track.get("drag_name"):
            facts.append(["拖动标题", f'{header["name"]} · {header["frames"]} 帧，最小分差 {header["margin"]:.3f}'])
        visual = track.get("elite_visual")
        if visual:
            effects = {"confirmed": "六帧动效与实例落点一致", "weak": "动效弱", "close": "候选分差小",
                       "receipt": "更像普通入手", "cut": "视角变化", "short": "有效帧不足",
                       "few_cells": "对照格不足", "copies": "普通副本不符", "occupied": "目标格不符",
                       "tier": "费用牌不符", "identity": "小人名字冲突", "conflict": "动效与落点冲突",
                       "unplaced": "尚无独立落点"}
            facts.append(["精锐动效", effects.get(visual.get("status"), "待核对")])
            if visual.get("support"):
                facts.append(["更换取帧起点", f'{len(visual["support"])} 组与原落点一致'])
                visual = next(p for p in visual["offsets"] if p["start"] in visual["support"])
            ranks = [f'{v["slot"]} · {v["score"]:.3f}' for v in visual.get("top", [])]
            if ranks:
                facts.append(["模板分", " / ".join(ranks)])
        source = track.get("item_source") or {}
        for item in source.get("items", [])[:3]:
            lines = [item.get("source"), item.get("slot"), item.get("ref")]
            if any(lines):
                facts.append(["推测来源" if item.get("assumed") else "来源线索", " · ".join(str(v) for v in lines if v)])
        if track.get("target_ref"):
            facts.append(["目标编号", track["target_ref"]])
        return facts

    def detail(self, rid):
        r, compact = self.index[rid], self.by_id[rid]
        tr = r.get("track") or {}
        points = [["操作前", r.get("before_s")], *r.get("evidence", []),
                  ["触发帧", compact["time"]], ["操作后", r.get("after_s")]]
        shots = {}
        for name, t in points:
            if type(t) in (int, float) and math.isfinite(t) and t >= 0:
                shots[round(t, 3)] = name
        prop = r.get("proposal") or {}
        return dict(points=[[name, t] for t, name in sorted(shots.items())], facts=self.evidence(r, tr),
                    flags=list(dict.fromkeys(r.get("flags", []) + tr.get("flags", []))),
                    rawAction=r["action"], ref=tr.get("ref"), basis=tr.get("basis"),
                    missing=prop.get("missing", []), intent=(prop.get("intent") or {}).get("t"),
                    prior=self.notes[rid][2:] if compact["noted"] else None,
                    slots=len(r["shop"]) if self.shop else 6)

    def decision(self, rid, value):
        if rid not in self.index or not isinstance(value, dict):
            raise ValueError("事件不在当前批次")
        state = value.get("state")
        if state not in ("pending", "keep", "skip", "later"):
            raise ValueError("复核状态无效")
        if state == "pending":
            return {"state": "pending", "note": "", "fields": {}}
        note = value.get("note", "")
        if not isinstance(note, str) or len(note) > 1000:
            raise ValueError("备注最多 1000 字")
        fields = value.get("fields", {})
        if not isinstance(fields, dict):
            raise ValueError("动作字段无效")
        fields = _label({**self.by_id[rid], **fields}, state == "keep")
        if self.shop:
            if fields["action"] not in VALID and (state == "keep" or fields["action"] != "observe"):
                raise ValueError("商店批次只能校对商店动作")
            if state == "keep":
                # Use the same safeguards for a single decision and the final shop export.
                row = self.index[rid]
                list(checked_rows([row], {"digest": field_id([row]),
                                          "changes": {rid: dict(choice="keep", **fields)}}, self.groups))
        return {"state": state, "note": note.strip(), "fields": fields}

    def labels(self, decisions):
        keep = {k: v["fields"] for k, v in decisions.items() if v["state"] == "keep"}
        if self.shop:
            changes = {rid: dict(choice="keep", **value) for rid, value in keep.items()}
            return list(checked_rows(self.raw, {"digest": self.digest, "changes": changes}, self.groups))
        result = []
        for i, e in enumerate(self.rows):
            if e["id"] not in keep:
                continue
            fields = keep[e["id"]]
            result.append(dict(schema="vodpipe.reviewed-prep.1", reviewed=True,
                               source_group=self.groups[self.games[e["game"]]], game=e["game"], round=e["round"],
                               event_index=i, detected_kind=e["kind"], **fields))
        return result


class Store:
    """SQLite writable only inside the desk. Never update a scanner output."""
    def __init__(self, workspace):
        self.file = Path(workspace) / "desk.sqlite3"
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS notes (
                    digest TEXT NOT NULL, event TEXT NOT NULL, rev INTEGER NOT NULL,
                    body TEXT NOT NULL, updated INTEGER NOT NULL, PRIMARY KEY (digest, event)
                );
                CREATE TABLE IF NOT EXISTS history (
                    digest TEXT, event TEXT, rev INTEGER, body TEXT, updated INTEGER
                );
                CREATE TABLE IF NOT EXISTS settings (
                    name TEXT PRIMARY KEY, rev INTEGER NOT NULL, body TEXT NOT NULL
                );
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.file, timeout=8)) as db, db:
            yield db

    def decisions(self, batch):
        with self.db() as db:
            rows = db.execute("SELECT event,rev,body FROM notes WHERE digest=?", (batch.digest,))
            return {rid: dict(json.loads(body), rev=rev) for rid, rev, body in rows}

    def change(self, batch, digest, updates):
        """Apply edits together, including restores, or roll everything back."""
        if digest != batch.digest:
            raise Conflict("批次已变化，请刷新后重新核对")
        if not isinstance(updates, dict) or not updates or len(updates) > len(batch.rows):
            raise ValueError("请提供当前批次的复核结果")
        now, changes = int(time.time()), {}
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for rid, value in updates.items():
                clean = batch.decision(rid, value)
                pair = batch.digest, rid
                old = db.execute("SELECT rev FROM notes WHERE digest=? AND event=?", pair).fetchone()
                rev = old[0] if old else 0
                if type(value.get("rev")) is not int or value["rev"] != rev:
                    raise Conflict("其他页面已修改这条记录，请刷新后再核对")
                record = (*pair, rev + 1, json.dumps(clean, ensure_ascii=False), now)
                db.execute("INSERT OR REPLACE INTO notes VALUES(?,?,?,?,?)", record)
                db.execute("INSERT INTO history VALUES(?,?,?,?,?)", record)
                changes[rid] = dict(clean, rev=rev+1)
        return changes

    def settings(self, name, default=None):
        with self.db() as db:
            row = db.execute("SELECT rev,body FROM settings WHERE name=?", (name,)).fetchone()
        return dict(rev=row[0], value=json.loads(row[1])) if row else dict(rev=0, value=default)

    def put(self, name, rev, value):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT rev FROM settings WHERE name=?", (name,)).fetchone()
            if type(rev) is not int or rev != (old[0] if old else 0):
                raise Conflict("配置已变化，请先刷新")
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?,?)",
                       (name, rev+1, json.dumps(value, ensure_ascii=False, allow_nan=False)))
        return dict(rev=rev+1, value=value)
