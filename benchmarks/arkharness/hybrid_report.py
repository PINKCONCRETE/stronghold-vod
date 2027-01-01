"""Check the published hybrid benchmark and render its Markdown, without images or third-party packages."""
import argparse
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path

from report import percentile, require

ROOT = Path(__file__).resolve().parent / "hybrid"
SIDES = {"base": "上游", "candidate": "互补", "combined": "互补 + #135"}
SETS = {
    "original/pc": ("PC 原组", 538, 66, 1941, 28),
    "reserve/pc": ("新增付费", 0, 71, 356, 29),
    "holdout/pc": ("新增奖励", 59, 0, 177, 0),
    "original/mobile": ("移动布局", 1, 1, 9, 0),
}
TYPES = {"free_operator": "免费干员", "free_item": "免费装备",
         "paid_operator": "付费干员", "paid_item": "付费装备"}
ENTRIES = {"cards": "给定阶段", "shop": "自动读店"}
PHASES = {"before": "合成前", "2": "+67 ms", "7": "+233 ms", "15": "+500 ms",
          "21": "+700 ms", "30": "+1,000 ms*"}
ART = {
    "original": ("原始录播子集", 440, 1453),
    "extra": ("新增付费原图", 71, 356),
    "normalized": ("PC 原组", 604, 1941),
    "calibrated": ("PC 原组校准", 604, 1941),
    "newpc": ("新增付费校准", 71, 356),
    "initial": ("新增奖励首次", 59, 177),
    "reward5_stock": ("修正横移后，默认", 59, 177),
    "reward5_pc": ("修正横移后，校准", 59, 177),
}


def values(d):
    require(all(type(v) is int and v >= 0 for v in d.values()), "Invalid counter")
    return Counter(d)


def size(c):
    return sum(c.get(k, 0) for k in ("ok", "wrong", "blank"))


def total(groups):
    return sum((values(groups.get(k, {})) for k in TYPES), Counter())


def compare(c, old):
    require(size(c) == size(old), "Changed denominator")
    require(c["ok"] - old["ok"] == c["gained"] - c["lost"], "Unpaired change")
    require(c["new_wrong"] <= c["wrong"] and c["lost"] <= old["ok"] and c["gained"] <= c["ok"],
            "Impossible change")
    require(c["weak_match"] + c["unresolved_id"] <= c["blank"], "Invalid blank attribution")


def timing(trials, n, repeats):
    require(len(trials) == repeats, "Missing trials")
    for v in trials:
        require(len(v["ms"]) == n and v["ms"] == sorted(v["ms"]), "Invalid timings")
        require(all(math.isfinite(x) and x >= 0 for x in [*v["ms"], v["cold_ms"], v["peak_mib"], v["cpu_cores"]]),
                "Invalid process metric")
    pooled = sorted(t for v in trials for t in v["ms"])
    return (percentile(pooled, .5), percentile(pooled, .95),
            statistics.median(v["cold_ms"] for v in trials), max(v["peak_mib"] for v in trials),
            statistics.median(v["cpu_cores"] for v in trials))


def validate(d):
    require(set(d["revisions"]) == {"base", "candidate", "combined_tree", "static", "reward"}
            and all(re.fullmatch("[a-f0-9]{40}", v) for v in d["revisions"].values()), "Invalid source revisions")
    require(set(d["models"]) == {"field_model.onnx", "field_gold.onnx", "field_meta.json"}
            and all(re.fullmatch("[a-f0-9]{64}", v) for v in d["models"].values()), "Invalid model digests")
    for label, (_, free, paid, n, empty) in SETS.items():
        for entry in ENTRIES:
            group = d[label + "/" + entry]
            runs = group["counts"]
            require(set(runs) == set(SIDES), "Missing reader")
            for side, rows in runs.items():
                count = total(rows)
                require(size(count) == n, "Unexpected shop denominator")
                for k in TYPES:
                    compare(values(rows.get(k, {})), values(runs["base"].get(k, {})))
                for key, length in (("free", free), ("paid", paid)):
                    s = values(rows.get(key, {}))
                    require(s["rows"] == length and all(x <= length for x in s.values()), "Invalid row count")
                    require(s["whole"] <= min(s["all_names"], s["offered"]) <= length - s["no_slots"],
                            "Invalid row result")
                sold = values(rows.get("empty", {}))
                require(sold["total"] == empty and sold["unobserved"] + sold["false_name"] <= empty,
                        "Invalid control count")
                if label == "original/pc":
                    timing(group["trials"][side], 26, 3)
    for variant in (d, d["alpha"]):
        for entry in ENTRIES:
            group = variant["original/pc/" + entry]["windows"]
            data = variant["original/pc/" + entry]
            for side, methods in data["recoveries"].items():
                combined = sum((values(row) for row in methods.values()), Counter())
                require(set(combined) <= {"layout", "width", "wrong", "blank"}
                        and combined.total() == total(data["counts"][side])["gained"], "Missing recoveries")
            for side in SIDES:
                methods = group[side]
                require(set(methods) == {"early", "main", "late", "first", "agree"}, "Missing window results")
                require(all(size(values(r)) == 121 for r in methods.values()), "Incomplete reward windows")
                require(values(methods["first"])["blank"] <= values(methods["agree"])["blank"],
                        "Unexpected quorum count")
    for label, (_, free, paid, n, _) in SETS.items():
        for entry in ENTRIES:
            key = label + "/" + entry
            bound = d["alpha"][key]["counts"]
            for side in SIDES:
                current = bound[side]
                before = d[key]["counts"][side]
                require(size(total(current)) == n, "Changed squad denominator")
                for k in TYPES:
                    c = values(current.get(k, {}))
                    require(size(c) == size(before.get(k, {})), "Changed squad card set")
                    compare(c, values(bound["base"].get(k, {})))
                for k, count in (("free", free), ("paid", paid)):
                    row = values(current.get(k, {}))
                    require(row["rows"] == count and row["whole"] <= row["offered"] <= count,
                            "Unexpected squad rows")
    for side in ("candidate", "combined"):
        x = values(d["alpha"]["checks"][side])
        require(0 < x["choices"] == x["checked"] and x["matched"] <= x["choices"]
                and x["false_accept"] <= x["negatives"] <= x["checked"], "Incomplete changed ID checks")
    for phase in PHASES:
        runs = d["tail"] if phase == "30" else d["field"]["counts"]
        for side, rows in runs.items():
            all_points = values(rows[phase + "/all"])
            require(size(all_points) == {"before": 107, "30": 108}.get(phase, 120), "Unexpected field denominator")
            require(all_points == values(rows[phase + "/bench"]) + values(rows[phase + "/board"]),
                    "Inconsistent field regions")
            for region in ("all", "bench", "board"):
                key = phase + "/" + region
                c = values(rows[key])
                compare(c, values(runs["base"][key]))
                require(sum(c["gold_" + k] for k in ("ok", "blank", "wrong")) == size(c), "Invalid gold count")
                require(c["joint_ok"] <= min(c["ok"], c["gold_ok"]) and not c["changed_tier_or_gold"],
                        "Unexpected tier or elite flag change")
    for side in ("base", "candidate"):
        timing(d["field"]["trials"][side], 587, 4)
    for label, key in (("ordinary", "before/all"), ("elite", "21/all")):
        single = values(d["field"]["counts"]["candidate"][key])
        for method in ("anchor", "one", "two"):
            row = values(d["bursts"][label + "/" + method])
            require(size(single) == size(row) == row["positions"] <= row["reads"] <= 4 * row["positions"],
                    "Changed burst coverage")
            require(row["joint_ok"] <= row["ok"] and row["changed"] == single["gold_blank"] - row["blank"],
                    "Invalid burst change")
            if method == "anchor":
                require(row["joint_ok"] == single["joint_ok"]
                        and all(row[x] == single["gold_" + x] for x in ("ok", "blank", "wrong")),
                        "Burst anchor differs from original")
    for name, checks in d["checks"].items():
        x = values({k: v for k, v in checks.items() if k != "reward_index"})
        require(0 < x["choices"] == x["checked"] == x["templates"] + x["other"], "ID check coverage")
        require(x["matched"] <= x["checked"] and x["false_taken"] <= x["checked"]
                and max(x["false_accept"], x["replaced"]) <= x["negatives"] <= x["checked"], "ID check counts")
        if "/" in name and not name.startswith("later/"):
            label, side = name.split("/")
            group = {"pc": "original/pc", "mobile": "original/mobile", "holdout": "holdout/pc"}[label]
            row = d[group + "/shop"]["counts"][side]["free"]
            require(x["frames"] == row["rows"] and x["complete_rows"] == row["whole"], "ID frame count")
    for key, (_, frames, n) in ART.items():
        run = d["artwork"][key]
        require(run["frames"] == frames and size(total(run["counts"])) == n == sum(values(run["sources"]).values()),
                "Invalid pure-template denominator")
        require(run["badge_threshold"] in (.85, .88), "Unexpected threshold")
    for name, n in (("older", 1453), ("fresh", 356)):
        require(sum(size(values(d["scan"][name].get(k, {}))) for k in ("paid", "free")) == n, "Scan count")
    require(size(values(d["scan"]["older"]["events"])) == 121, "Reward event denominator")
    w = values(d["whole_field"])
    require(w["bench"] == 10 * w["frames"] and w["empty_changed"] <= w["empty"] <= w["bench"]
            and w["wall_changed"] + w["bench_changed"] == w["near_ok"] + w["near_weak"] + w["near_dif"],
            "Invalid field checks")
    for v in d["legacy"].values():
        require(values(v)["frames"] >= v["changed"], "Invalid legacy sample")
    u = values(d["upgrades"])
    require(u["reads"] == u["configs"] * 5 and u["identical"] <= u["reads"] and u["abstentions"] <= 2
            and max(u["pre_ok"], u["post_ok"]) <= 11, "Invalid transition counts")


def pct(c):
    return f'{c["ok"]:,}/{size(c):,}（{100 * c["ok"] / size(c):.2f}%）'


def triple(c):
    return f'{c["ok"]} / {c["wrong"]} / {c["blank"]}'


def table(lines, header, rows, text_cols=1):
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|" * text_cols + "---:|" * (len(header) - text_cols))
    for row in rows:
        require(len(header) == len(row), "Table width")
        lines.append("| " + " | ".join(map(str, row)) + " |")
    lines.append("")


def render(d):
    validate(d)
    refs = d["revisions"]
    lines = ["# 商店、装备和精锐合成识别对照", "",
             "[复现步骤](../HYBRID.md) · [匿名计数和进程计时](measurements.json) · [上一轮免费奖励](../results/REPORT.md)", ""]
    add = lines.append

    def shop(label, entry, side):
        return d[label + "/" + entry]["counts"][side]

    def main(entry, side):
        return shop("original/pc", entry, side)

    add("PC 原组有 604 帧、1,941 张可见卡。先比较没有提供自选编队的情况。")
    add("")
    for entry in ENTRIES:
        left, right = (total(main(entry, s)) for s in ("base", "candidate"))
        add(f'- **{ENTRIES[entry]}**时，正确 {pct(left)} → {pct(right)}，误认 {left["wrong"]} → {right["wrong"]}，'
            f'留空 {left["blank"]} → {right["blank"]}。')
    bound = d["alpha"]["original/pc/shop"]["counts"]
    add(f'- **绑定 AlphaArk 编队**后，自动读店正确 {pct(total(bound["base"]))} → '
        f'{pct(total(bound["candidate"]))}。下方另列同一组三选一的跨帧结果。')
    elite = values(d["field"]["counts"]["candidate"]["21/all"])
    add(f'- **精锐小人**在已定位的合成后约 700 ms 画面里，名字读对 {elite["ok"]}/{size(elite)}。'
        f'同一位置的精锐标志读对 {elite["gold_ok"]}/{size(elite)}，还需单独核实。')
    add("")
    add("这里的互补版使用本地完整索引，沿用上游模型和 OCR。所有读数来自离线截图，没有操作设备。"
        "测试集含相邻帧和已分析过的失败样本，百分比只描述这些样本。")
    add("")
    add("## 1. 商店")
    add("")
    add("`cards` 给等级、免费阶段和目标格数。`shop` 只给布局和运行模式，走 `Reader.read_shop`。"
        "名字必须能映射到可返回的商店 ID。没有布局或无法确认 ID 都记留空。"
        "新增正确和丢失正确按同一格相对上游计算。")
    add("")
    rows = []
    for key, (name, *_) in SETS.items():
        for entry in ENTRIES:
            for side, title in SIDES.items():
                c = total(shop(key, entry, side))
                rows.append((name, ENTRIES[entry], title, pct(c), c["wrong"], c["blank"],
                             f'+{c["gained"]} / −{c["lost"]}' if side != "base" else "—"))
    table(lines, ["样本", "入口", "识别器", "正确 / 可见卡", "误认", "留空", "新增 / 丢失正确"], rows, 3)
    add("### PC 原组按卡种拆分")
    add("")
    add("每格依次为正确、误认、留空。装备指商店卡面，装备栏和干员身上的装备不在这个分母里。")
    add("")
    rows = [(ENTRIES[e], name, *[triple(values(main(e, s)[k])) for s in SIDES])
            for e in ENTRIES for k, name in TYPES.items()]
    table(lines, ["入口", "卡种", *SIDES.values()], rows, 2)
    add("### 互补版找回了哪些卡")
    add("")
    reasons = ("layout", "width", "wrong", "blank")
    names = {"portrait": "立绘", "portrait_edges": "同一皮肤的边缘", "portrait_upper": "上半脸",
             "title": "名条字形", "item_art": "装备图标", "item_chroma": "图标颜色",
             "item_edges": "图标边缘", "model": "原分类器", "ocr": "OCR"}
    rows = []
    for entry, label in ENTRIES.items():
        found = d["original/pc/" + entry]["recoveries"]["candidate"]
        sums = sum((values(v) for v in found.values()), Counter())
        rows.append((label, *[sums[k] for k in reasons], sums.total()))
    table(lines, ["入口", "原来无布局", "槽数不合", "原来误认", "有格但没名字", "合计"], rows)
    hit = d["original/pc/cards"]["recoveries"]["candidate"]
    rows = []
    for key, value in sorted(hit.items(), key=lambda p: -sum(p[1].values())):
        c = values(value)
        rows.append((names.get(key, key), c["wrong"], c["blank"], c.total()))
    table(lines, ["给定阶段时最终采用的证据", "纠正误认", "补全留空", "合计"], rows)
    add("逐卡追溯新增正确项的最后一次命中。自动入口的收益集中在恢复等级和卡槽。"
        "同一项读数可能依赖多个步骤，这里的归类不能代替逐个关闭模块的消融实验。")
    add("")
    add("### 自动入口能交给后续操作什么")
    add("")
    add("奖励有选项要求至少一个位置进入免费选项列表。整组还要求所有名字正确、位置完全一致且没有多余名字。"
        "付费误报统计普通商店出现免费选项的帧数。空位单列误填名字、布局不可用两种情况。")
    add("")
    rows = []
    for key, (name, free, paid, _, empty) in SETS.items():
        for side, title in SIDES.items():
            m = shop(key, "shop", side)
            f, p, z = (values(m.get(k, {})) for k in ("free", "paid", "empty"))
            rows.append((name, title, f'{f["level"]+p["level"]}/{paid+free}', f["no_slots"] + p["no_slots"],
                         f'{f["offered"]}/{free}' if free else "—", f'{f["whole"]}/{free}' if free else "—",
                         f'{p["offered"]}/{paid}' if paid else "—",
                         f'{z["false_name"]} / {z["unobserved"]} / {empty}' if empty else "—"))
    table(lines, ["样本", "识别器", "等级对", "无布局", "奖励有选项", "奖励整组", "付费误报", "空位误填 / 未见 / 总数"], rows, 2)
    attributed = total(main("cards", "combined"))
    add(f'PC 原组给定阶段时，联用 #135 留空中有 {attributed["unresolved_id"]} 张已有视觉匹配，但没有可用的编队 ID'
        f'（莫菲丝 13、赤刃明霄陈 4），另有 {attributed["weak_match"]} 张受确认按钮遮挡。'
        "自动入口还会遇到商店升级动画。上游在这批 PC 画面上常能读到名字，却没把灰色冻结按钮认作奖励阶段。"
        "互补版联查等级、按钮、空位和零费徽标。")
    add("")
    u = d["upgrades"]
    add("原组两个付费画面处在升本中途。复看相邻帧，一处为 V 升 VI，旧清单把六格布局记作 IV。"
        "另一处为 II 升 III，中心帧的数字消失。原统计保留旧输入，自动入口在这两帧都没有等级读数。"
        f'给定阶段时分别改传 IV/V/VI 和 II/III，三版各有绑定和不绑定编队两种配置，'
        f'{u["identical"]}/{u["reads"]} 次得到相同的逐卡名字。'
        f'互补版在前 6 帧读对 {u["pre_ok"]}/11 张，分别后移 3 和 6 帧可读对 {u["post_ok"]}/11 张。'
        "第一处后移 6 帧时商品已经换掉，因此不能直接复制后续读数。")
    add("")
    add("新增奖励中有一整行仍在移动，自动入口跳过了这一帧。半秒后同一组三张均通过复核，单列在下表，未替换失败帧。"
        "两张移动布局图只作兼容性检查。")
    add("")
    add("### 用 AlphaArk 的默认编队再测一次")
    add("")
    add("以上各表没有传入自选编队。此处三版统一调用各自的 AlphaArk 适配器和官方运行库 0.5.4，"
        "读取公开策略的赤刃明霄陈和莫菲丝，按正常接口绑定。未从标签添加 ID，也不知道录像当时选的真实编队顺序。"
        "每格依次为正确、误认、留空。")
    add("")
    rows = []
    for key, (name, *_) in SETS.items():
        for entry in ENTRIES:
            m = d["alpha"][key + "/" + entry]["counts"]
            rows.append((name, ENTRIES[entry], *[triple(total(m[s])) for s in SIDES]))
    table(lines, ["样本", "入口", *SIDES.values()], rows, 2)
    for entry in ENTRIES:
        a = d["alpha"]["original/pc/" + entry]["counts"]["candidate"]
        c = total(a)
        add(f'- PC 原组{ENTRIES[entry]}时，互补版正确 {pct(c)}，'
            f'奖励整组可选 {a["free"]["whole"]}/{a["free"]["rows"]}。')
    add("")
    add("### 同一组三选一的读数能否互相确认")
    add("")
    add("按 121 个窗口计分，三个时点分别取第 2、7、15 帧。第一组完整读数要求三张都可选，"
        "两帧一致还要求同三个位置名称和顺序完全相同。每格依次为整组正确、整组有错、未给完整结果。")
    add("")
    rows = []
    for variant, title in ((d, "无编队"), (d["alpha"], "AlphaArk")):
        for entry in ENTRIES:
            group = variant["original/pc/" + entry]["windows"]
            for side in ("base", "candidate"):
                rows.append((title, ENTRIES[entry], SIDES[side],
                             *[triple(values(group[side][k])) for k in ("early", "main", "late", "first", "agree")]))
    table(lines, ["配置", "入口", "识别器", "67 ms", "233 ms", "500 ms", "首次完整", "两帧一致"], rows, 3)
    add("这是同一奖励未变化时的离线对照。实际使用时不能把上一帧的选项当作本帧点击依据。")
    add("")
    add("### 候选 ID 一致性")
    add("")
    rows = []
    for key, name in (("pc", "PC 原组"), ("holdout", "新增奖励"), ("mobile", "移动布局"),
                      ("later", "同组半秒后"), ("skim", "缩减库")):
        for side in (("candidate", "combined") if key != "skim" else ("candidate",)):
            c = values({k: v for k, v in d["checks"][key if key == "skim" else key + "/" + side].items()
                        if k != "reward_index"})
            rows.append((name, SIDES[side], c["frames"], f'{c["matched"]}/{c["choices"]}',
                         f'{c["false_accept"]}/{c["negatives"]}', c["false_taken"],
                         f'{c["replaced"]}/{c["negatives"]}'))
    for side in ("candidate", "combined"):
        c = values(d["alpha"]["checks"][side])
        rows.append(("编队绑定后变化的奖励", SIDES[side], c["frames"], f'{c["matched"]}/{c["choices"]}',
                     f'{c["false_accept"]}/{c["negatives"]}', c["false_taken"],
                     f'{c["replaced"]}/{c["negatives"]}'))
    table(lines, ["样本", "识别器", "帧", "原 ID 通过", "异 ID 误放", "原 ID 误判已领", "异 ID 判已换"], rows, 2)
    add("每次用同一画面重建 Frame，清掉帧内缓存。`target` 验证本次可选 ID，`taken` 验证位置是否已换。"
        "负例改用同排另一个不同 ID，单卡或相同 ID 无法组成负例。缩减库只保留 5 张立绘和控件，不含字形。"
        "一致性不证明名字正确，也没有模拟真实的点击、画面切换和网络延迟。")
    add("")
    legacy = d["legacy"]
    add(f'只保留上游旧商店索引、移走新增索引后，抽查 PC {legacy["pc/shop"]["frames"]} 帧、'
        f'移动布局 {legacy["mobile/shop"]["frames"]} 帧的两个入口和 {legacy["field"]["frames"]} 个小人位置。'
        f'合计 {sum(v["frames"] for v in legacy.values())} 次对照，出现 {sum(v["changed"] for v in legacy.values())} 次差异。')
    add("")
    add("## 2. 棋盘和备战区")
    add("")
    add("固定脚点与缩放，在同一个 54 × 96 模型裁剪上比较。名字计原有置信门槛下的输出，"
        "精锐标志计布尔值，联合要求名字、品阶和精锐状态同时正确。合成前期望普通，合成后期望精锐。"
        "互补版只复核低置信身份，原有精锐标志与品阶保持不变。")
    add("")
    rows = []
    for phase, label in PHASES.items():
        m = d["tail"] if phase == "30" else d["field"]["counts"]
        a, b = (values(m[s][phase + "/all"]) for s in ("base", "candidate"))
        rows.append((label, size(a), triple(a), triple(b), b["new_wrong"],
                     f'{b["gold_ok"]} / {b["gold_wrong"]} / {b["gold_blank"]}', f'{a["joint_ok"]} → {b["joint_ok"]}'))
    table(lines, ["相对起点", "位置数", "原名对 / 错 / 空", "新名对 / 错 / 空", "新增误认", "精锐对 / 错 / 空", "联合正确"], rows)
    add("以标注的奖励窗口起点为准，按每秒 30 帧换算，起点与实际合成动画可能有偏差。"
        "参考名字和精锐状态取自已有合成轨迹和落点记录，位置用标牌校准，没有独立的引擎真值。"
        "120 次合成中棋盘 71 个、备战区 49 个，合成前另有 107 个普通样本。"
        "同一次合成的多个时点相关。星号行另取 108 个约 1 秒时仍可定位的样本，部分出现羁绊等浮层。"
        "不能据此推断等待越久越准。金光最亮时模型连有无单位都不确定，模板会跳过。"
        "原模型已经高置信给错的名字也没有强制覆盖。")
    add("")
    w = d["whole_field"]
    add(f'另用 {w["frames"]} 张按录像视口校准的画面调用整排和棋盘接口。{w["bench"]} 个备战格增加 '
        f'{w["bench_changed"]} 个名字，{w["wall"]} 个棋盘格增加 {w["wall_changed"]} 个。'
        f'{w["empty"]} 个标为空的备战格有 {w["empty_changed"]} 个发生变化。'
        f'邻帧模型支持 {w["near_ok"]} 个新增名字，{w["near_dif"]} 个不一致，{w["near_weak"]} 个缺少可靠读数。'
        "邻帧仅用来排查，未当成独立真值。这里未测试从整张图检测脚点的召回率。")
    add("")

    add("### 同一位置多看几帧，精锐标志会更准吗")
    add("")
    add("离线实验以合成前的普通样本或合成后 700 ms 为中心，再看前 3 帧和后 3、6 帧，"
        "仅取脚点相差不超过 6 像素且品阶标牌持续可见的画面。只补中心帧精锐标志为空的位置。"
        "必须认出同一个名字，邻帧的品阶和精锐读数不能冲突。所有中心帧保留在分母里。")
    add("")
    rows = []
    for key, title in (("ordinary", "普通"), ("elite", "精锐")):
        for method, label in (("anchor", "单帧"), ("one", "至少 1 帧支持"), ("two", "至少 2 帧支持")):
            v = values(d["bursts"][key + "/" + method])
            rows.append((title, label, v["positions"], v["reads"], triple(v), v["joint_ok"]))
    table(lines, ["真实状态", "条件", "位置", "裁剪数", "标志对 / 错 / 空", "联合正确"], rows, 2)
    add("只要求一帧支持时会新增误判，包含普通干员误判精锐。要两帧支持时收益较小。"
        "这组诊断需要跟踪同一单位和未来帧，未接入实时识别，不会让 ArkHarness 额外截图或等待。")
    add("")
    add("## 3. VOD 纯模板")
    add("")
    add("`artwork.py` 只比较已定位的卡面，按图标、立绘、字形顺序匹配，不调用识别模型。"
        "这里按显示名称评分，不要求当局商店 ID。PC 画面还原到录播画布时经历二次缩放，"
        "校准只把零费徽标门槛从 0.88 设为 0.85，没有降低干员相似度门槛。")
    add("")
    rows = []
    for key, (label, frames, _) in ART.items():
        m = d["artwork"][key]
        c, z, s = total(m["counts"]), values(m["counts"].get("empty", {})), values(m["sources"])
        rows.append((label, frames, m["badge_threshold"], pct(c), c["wrong"], c["blank"],
                     f'{s["icon"]} / {s["portrait"]} / {s["title"]}',
                     f'{z["false_name"]}/{z["total"]}' if z["total"] else "—"))
    table(lines, ["样本", "帧", "徽标", "名称正确", "误认", "留空", "图标 / 立绘 / 字形", "空位误填"], rows)
    add("初次测新增奖励时，三处漏读集中在同一帧，整行横移约 13 像素。"
        "修复后要有至少两枚零费徽标相互印证才移动整排裁剪。重跑成绩仅代表回归。"
        "PC 原组另有一张被确认按钮遮挡，保留为空。")
    add("")
    old = d["scan"]["previous_adapter"]
    op = values(old["free_op"]) + values(old["paid_op"])
    it = values(old["paid_item"]) + values(old["free_item"])
    original = d["artwork"]["original"]["counts"]
    operators = values(original["free_operator"]) + values(original["paid_operator"])
    equipment = values(original["free_item"]) + values(original["paid_item"])
    require(size(op) == size(operators) and size(it) == size(equipment), "Changed adapter denominator")
    add(f'在原始录播子集上对照旧的本地适配器记录，干员名称 {pct(op)} → {pct(operators)}，'
        f'装备名称 {pct(it)} → {pct(equipment)}。上表按最终命中的方法分列，名条字形也可以识别装备。'
        "旧记录排除了同片源观察模板，装备主要依赖原卡面。新读法可从透明图标合成不同底色，并用边缘和颜色复核。"
        "两条路径依赖的素材不同，提升包含扩库收益。")
    add("")
    scan = d["scan"]
    full = values(scan["older"]["paid"]) + values(scan["older"]["free"])
    recent = values(scan["fresh"]["paid"])
    add(f'把场景过滤加回扫描器后，原始录播子集为 {pct(full)}，新增付费为 {pct(recent)}。'
        "升级动画、确认购买和详情浮层会阻止读数。对已定位的 121 个三选一窗口，"
        f'取第 2、7、15 帧交给已有的连续帧分组规则，整组正确 {pct(values(scan["older"]["events"]))}。'
        "这一步使用本地适配器和已知时间窗，不能代表整场自动发现率。")
    add("")
    add("## 4. 响应与内存")
    add("")
    rows = []
    for key, name, n, repeats in (("original/pc/cards", "给定阶段", 26, 3),
                                  ("original/pc/shop", "自动读店", 26, 3),
                                  ("field", "单个已定位小人", 587, 4)):
        for side in SIDES:
            if key == "field" and side == "combined":
                continue
            t = timing(d[key]["trials"][side], n, repeats)
            rows.append((name, SIDES[side], f"{n} × {repeats}", *[f"{v:.2f}" for v in t]))
    table(lines, ["入口", "识别器", "样本 × 轮", "P50 ms", "P95 ms", "进程内首读 ms", "峰值 MiB", "CPU 核"], rows, 2)
    add("Windows 11 x64，i7-13650HX，16 GiB，Python 3.12.16，CPU 推理。不绑定自选编队。每轮新进程、轮换顺序、预热四次。"
        "商店取清单中最先出现的早期 6 帧、中段 6 帧、后段 4 帧、装备 4 帧和付费 6 帧。"
        "固定 26 帧反复计时，整店可能提前返回。小人每轮 587 个位置，包括合成前和四个合成后时点。")
    add("")
    add("逐帧时间从已解码画面开始，不含 ID 一致性探测、截图和网络。所有轮次的热读样本合并后线性插值，"
        "首读取各轮从脚本启动到首个结果的中位数，含导入、读图和初始化。"
        "峰值为所有轮次的最大进程工作集，CPU 核为各轮进程 CPU 秒除以循环墙钟秒的中位数，循环包含读图。"
        "每轮输出与不计时回放逐条核对。绝对值随硬件、缓存和本地素材而变。")
    add("")
    add("## 5. 样本与版本")
    add("")
    add("- [原组取样](../README.md#读表时要注意的边界)沿用 604 帧 PC 和 2 帧移动布局。"
        "同一事件可包含多个时点。原组和小人画面参与过诊断与优化。")
    add("- 新增五局来自相同片源范围。75 个付费候选剔除 3 个确认框和 1 个移动画面，保留 71 个。"
        "对照原图修正过一格空位。付费组用于诊断，不当作独立留出。")
    add("- 新增奖励从 8,828 个约半秒间隔的采样点筛出 532 帧，按间隔与画面变化得到 148 个候选，"
        "排除重复或遮挡后保留 59 组（58 组干员、1 组装备）。先目视录入，再对照两版结果。"
        "其中一处等级由 V 更正为 IV，按更正后的清单复跑，逐卡输出相同。"
        "奖励外观参与了取样，未知 UI 皮肤、其他录制质量和整场召回率需另测。")
    add("- 上游使用 v12 和独立精锐模型，校验值见汇总文件。商店索引使用 91 个装备标签，"
        "另备 698 张立绘、217 名干员的 1,362 个姿态、中文字体和 PC 控件。联用版额外加载 #135 的奖励索引。"
        "只分发汇总和方法，原图、标签、索引、字库及权重均由复测者本地提供。")
    add("")
    for label, repo, key in (("上游", "ArkStrongholdRL", "base"), ("互补", "PINKCONCRETE", "candidate"),
                             ("独立奖励补丁 #135", "PINKCONCRETE", "reward")):
        sha = refs[key]
        add(f"- [{label} `{sha[:10]}`](https://github.com/{repo}/ArkHarness/commit/{sha})")
    add(f'- 联用树 `{refs["combined_tree"]}`，静态资源 `{refs["static"]}`。')
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render(json.loads((ROOT / "measurements.json").read_bytes()))
    path = ROOT / "REPORT.md"
    if args.check:
        require(text == path.read_text(encoding="utf8"), "Regenerate the hybrid report")
    else:
        path.write_text(text, encoding="utf8", newline="\n")
    print("Verified hybrid measurements and report.")


if __name__ == "__main__":
    main()
