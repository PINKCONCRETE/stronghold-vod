"""Local template library. An id denotes a visual cue, not a file or a screen position."""
from __future__ import annotations

import base64
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct

import cv2
import numpy as np

from .io import field_id, load, valid_id
from .faces import Labels


@dataclass(frozen=True)
class Cue:
    group: str
    control: str
    label: str
    scope: str = "固定位置"


# The FREE badge uses a smaller font for two digits. The compact ones and tens
# share ten samples. A paid refresh is a separate, positively identified state.
FREE_LARGE = tuple(f"free_large_{d}" for d in range(1, 10))
FREE_SMALL = tuple(f"free_small_{d}" for d in range(10))

# Functional groups are stable across screen sizes. Multiple crops can supply one cue.
SPECS = {
    "round_label": Cue("阶段", "回合", "回合标题"),
    "round_unknown": Cue("阶段", "回合", "未知回合"),
    "rest": Cue("阶段", "对局阶段", "整备期"),
    "battle": Cue("阶段", "对局阶段", "战斗期"),
    "ready": Cue("阶段", "准备按钮", "可准备"),
    "unready": Cue("阶段", "准备按钮", "已准备"),
    "waiting": Cue("阶段", "等待提示", "等待进入模拟"),
    "collapse": Cue("商店", "商店开关", "已展开 · 收起"),
    "folded": Cue("商店", "商店开关", "已折叠"),
    "level": Cue("商店", "等级面板", "LEVEL 字标", "随槽数移动"),
    "upgrade": Cue("商店", "升级按钮", "未满级", "跟随 LEVEL"),
    "max_level": Cue("商店", "升级按钮", "已满级", "跟随 LEVEL"),
    "coin": Cue("商店", "金币", "金币图标"),
    "freeze": Cue("商店", "冻结按钮", "未冻结 · 冻结"),
    "unfreeze": Cue("商店", "冻结按钮", "已冻结 · 解冻"),
    "refresh": Cue("商店", "刷新按钮", "刷新"),
    "free": Cue("商店", "免费次数", "FREE 字标"),
    "confirm": Cue("卡槽", "购买确认", "确认图标", "逐槽复用"),
    "confirm_text": Cue("卡槽", "购买确认", "确认字样", "逐槽复用"),
    "empty": Cue("卡槽", "空槽", "已售底纹", "逐槽复用"),
    "zero_cost": Cue("卡槽", "费用", "零费徽标", "逐槽复用"),
    "ice": Cue("卡槽", "冻结标记", "卡底雪花", "逐槽复用"),
    "range": Cue("遮挡", "干员详情", "攻击范围"),
    "health": Cue("遮挡", "干员详情", "生命字样"),
    "sale": Cue("遮挡", "拖动", "出售预览"),
    "cancel_facing": Cue("遮挡", "部署", "取消朝向"),
    "reserve_full": Cue("遮挡", "容量提示", "整备区已满"),
    "roster_full": Cue("遮挡", "容量提示", "干员已满"),
    "equipment_full": Cue("遮挡", "容量提示", "装备已满"),
    "synergy": Cue("遮挡", "羁绊面板", "层数"),
    "synergy_arrow": Cue("遮挡", "羁绊面板", "切换箭头"),
    "bounty_title": Cue("悬赏", "悬赏选择", "悬赏决策"),
    "bounty_collapse": Cue("悬赏", "悬赏选择", "悬赏面板开关"),
    "bounty_preview": Cue("悬赏", "情报预览", "悬赏条件"),
    "enemy_preview": Cue("悬赏", "情报预览", "敌人预览"),
    **{f"tier_{i}": Cue("等级", "等级字形", roman, "跟随 LEVEL")
       for i, roman in enumerate(("I", "II", "III", "IV", "V", "VI"), 1)},
    **{key: Cue("次数字形", "免费次数", f"一位数 · {d}", "跟随 FREE")
       for d,key in enumerate(FREE_LARGE,1)},
    **{key: Cue("次数字形", "免费次数", f"两位数 · {d}", "十位与个位复用")
       for d,key in enumerate(FREE_SMALL)},
}
CORE = frozenset(("rest", "battle", "collapse", "level", "coin", "refresh", "free", "freeze",
                  "unfreeze", "confirm", "empty", "zero_cost"))
# Only cues wired to the scanner are labelled as such. Others are reference samples.
REFERENCE = frozenset(("round_label", "round_unknown", "ready", "upgrade", "max_level"))
RULES = (
    ("刷新", "同样槽数，商品更新，并且金币少 1 或免费次数少 1。两种支付同时变化时待核对。",
     ("collapse", "refresh", "coin", "free", "level", "zero_cost")),
    ("免费次数", "先定位 FREE。分开读取一位和两位数字。只在普通费用标记可读时把免费次数记为零。",
     ("free", "refresh", *FREE_LARGE, *FREE_SMALL)),
    ("购买", "同一槽从在售变为稳定空槽。确认框只是中间证据。分别核对干员、装备和整备区的容量提示。",
     ("confirm", "confirm_text", "empty", "coin", "reserve_full", "roster_full", "equipment_full")),
    ("冻结与解冻", "检查按钮在「冻结」和「解冻」间切换，卡底雪花提供旁证。",
     ("freeze", "unfreeze", "ice")),
    ("升本", "在 LEVEL 旁读取等级。四、五、六槽从右侧对齐，扩槽单独处理。",
     ("level", "tier_1", "tier_2", "tier_3", "tier_4", "tier_5", "tier_6")),
    ("暂停比较", "跳过非整备期、折叠、详情、拖动、羁绊、悬赏和零费三选一。",
     ("rest", "battle", "folded", "unready", "waiting", "range", "health", "sale",
      "cancel_facing", "synergy", "synergy_arrow", "bounty_title", "bounty_collapse",
      "bounty_preview", "enemy_preview", "zero_cost")),
)
DEFAULT_SCORE = {"freeze": .83, "unfreeze": .83, "coin": .80, "refresh": .82, "collapse": .82,
                 "rest": .80, "empty": .85, "ice": .84, "free": .83, "level": .84,
                 "reserve_full": .86, "range": .74, "confirm": .80, "zero_cost": .88,
                 **dict.fromkeys(FREE_LARGE+FREE_SMALL, .84)}
SCHEMA = "vodpipe.controls.1"
REVIEWS = ("待核对", "已核对", "需补样", "暂不使用")


def box(value):
    if (not isinstance(value, list) or len(value) != 4 or not all(type(v) is int for v in value)
            or not 0 <= value[0] < value[2] <= 1728 or not 0 <= value[1] < value[3] <= 1080):
        raise ValueError("Expected [left, top, right, bottom] within 1728 x 1080")
    return tuple(value)


def picture(data):
    # Only small PNGs are accepted, even when loading variants from a local review file.
    if (len(data) < 33 or len(data) > 1048576 or not data.startswith(b"\x89PNG\r\n\x1a\n")
            or data[12:16] != b"IHDR"):
        raise ValueError("Expected a small PNG template")
    width, height = struct.unpack(">II", data[16:24])
    if not (4 <= width <= 512 and 4 <= height <= 512):
        raise ValueError("Invalid template dimensions")
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None or image.shape != (height, width) or image.std() < 2:
        raise ValueError("Unreadable or flat template")
    return image


class Library:
    """Manifest coordinates are immutable. Overrides live in a separate portable JSON file."""
    def __init__(self, path, settings=None):
        path = Path(path)
        manifest = (path / "manifest.json" if path.is_dir() else path).resolve()
        self.exemplars = defaultdict(list)
        self.active = defaultdict(list)
        self.threshold = {k: DEFAULT_SCORE.get(k, .90) for k in SPECS}
        self.geometry = {}
        self._seen = set()
        items = json.loads(load(manifest))["templates"]
        if not items or len(items) > 1000:
            raise ValueError("Expected a non-empty UI template manifest")
        for row in items:
            key = valid_id(row["id"])
            if key not in SPECS:
                raise ValueError(f"Unregistered cue {key}")
            meta = row["canonical"]
            file = (manifest.parent / meta["file"]).resolve()
            if not file.is_relative_to(manifest.parent) or file.suffix.lower() != ".png":
                raise ValueError("Template path must stay within the local bank")
            data = file.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if meta.get("sha256", digest) != digest:
                raise ValueError(f"Template checksum mismatch for {key}")
            reference, search = box(meta["xyxy"]), box(meta["search_xyxy"])
            if not (search[0] <= reference[0] < reference[2] <= search[2]
                    and search[1] <= reference[1] < reference[3] <= search[3]):
                raise ValueError(f"Search rectangle does not cover {key}")
            if self.geometry.setdefault(key, (reference, search)) != (reference, search):
                raise ValueError(f"Variants of {key} must share coordinates")
            self._add(key, data, str(row.get("clock", "")), False)
        self.digest = field_id([SCHEMA, self.geometry, sorted(self._seen)])
        override = {}
        if settings:
            override = json.loads(load(settings))
            if override.get("schema") != SCHEMA or override.get("bank") != self.digest:
                raise ValueError("Template settings belong to another bank")
            updates = override["cues"]
            if not isinstance(updates, dict) or set(updates) - self.geometry.keys():
                raise ValueError("Unknown cue in settings")
        else:
            updates = {}
        self.reviews = override.get("reviews", {})
        if not isinstance(self.reviews, dict) or any(
                len(k)>240 or v not in REVIEWS for k,v in self.reviews.items()):
            raise ValueError("Invalid review status")
        self.labels = Labels(override.get("cards", []))
        for key in self.geometry:
            item = updates.get(key, {})
            cutoff = item.get("threshold", self.threshold[key])
            if type(cutoff) not in (float, int) or not math.isfinite(cutoff) or not .5 <= cutoff <= 1:
                raise ValueError("Match threshold must be between 0.5 and 1")
            self.threshold[key] = cutoff
            if len(item.get("extra", [])) > 8:
                raise ValueError("At most eight extra samples per cue")
            for extra in item.get("extra", []):
                self._add(key, base64.b64decode(extra["png"], validate=True), "", True,
                          extra.get("enabled", True))
            off = item.get("disabled", [])
            if not isinstance(off, list) or set(off) - {s["sha"] for s in self.exemplars[key] if not s["extra"]}:
                raise ValueError(f"Invalid disabled samples for {key}")
            for s in self.exemplars[key]:
                if s["sha"] in off:
                    s["enabled"] = False
                if s["enabled"]:
                    self.active[key].append(s["image"])
        self.identity = field_id([self.digest, self.threshold, self.labels.rows,
                                  sorted((k,s["sha"]) for k in self.geometry
                                         for s in self.exemplars[k] if s["enabled"])])

    def _add(self, key, data, clock, extra, enabled=True):
        if type(enabled) is not bool:
            raise ValueError("Invalid template switch")
        image = picture(data)
        x,y,r,b = self.geometry[key][0]
        if image.shape != (b-y, r-x):
            raise ValueError(f"Expected a {r-x} x {b-y} PNG for {key}")
        digest = hashlib.sha256(data).hexdigest()
        if (key, digest) in self._seen:
            raise ValueError(f"Duplicate sample for {key}")
        self._seen.add((key, digest))
        self.exemplars[key].append(dict(image=image, sha=digest, png=base64.b64encode(data).decode(),
                                         clock=clock, enabled=enabled, extra=extra))

    def has(self, key):
        return bool(self.active.get(key))

    def locate(self, gray, key, region=None):
        """Best enabled exemplar and its top-left corner in the reference frame."""
        if not self.has(key):
            return -1., None
        x,y,r,b = region or self.geometry[key][1]
        patch = gray[max(0,y):b,max(0,x):r]
        if any(a < b for a,b in zip(patch.shape, self.active[key][0].shape)):
            return -1., None
        matches = (cv2.minMaxLoc(cv2.matchTemplate(patch, sample, cv2.TM_CCOEFF_NORMED))
                   for sample in self.active[key])
        _, score, _, (dx, dy) = max(matches, key=lambda v: v[1])
        return score, (max(0, x) + dx, max(0, y) + dy)

    def score(self, gray, key, region=None):
        return self.locate(gray, key, region)[0]

    def hit(self, gray, key, region=None):
        return self.score(gray,key,region) >= self.threshold[key]

    def listing(self):
        for key, spec in SPECS.items():
            yield dict(id=key, group=spec.group, control=spec.control, label=spec.label,
                       scope=spec.scope, tier="核心" if key in CORE else
                       spec.group if spec.group in ("等级","次数字形") else "辅助",
                       live=key not in REFERENCE, geometry=self.geometry.get(key),
                       threshold=self.threshold[key], default_threshold=DEFAULT_SCORE.get(key,.90),
                       samples=[{k:v for k,v in sample.items() if k != "image"}
                                for sample in self.exemplars.get(key, [])])
