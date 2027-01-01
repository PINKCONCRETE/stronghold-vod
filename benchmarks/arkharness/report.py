"""Regenerate tables from anonymous histograms and per-process latency samples. Standard library only."""
import argparse
import csv
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from benchmark import ENTRIES, GROUPS, SIDES

LABELS = dict(zip(GROUPS, (
    "合成约 233 ms", "合成约 67 ms", "合成约 500 ms", "其他三选一", "留出三局", "自备干员奖励",
    "单张奖励", "装备奖励", "付费商店", "奖励裁图", "付费商店样例"), strict=True))
ENTRIES_ZH = {"cards": "已知阶段读卡", "shop": "完整商店入口"}
METRICS = ("correct", "wrong", "blank", "weak", "unresolved", "observed", "portrait", "title",
           "all_names", "offered", "whole", "phase", "level", "frames")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse_csv(path, columns):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        require(reader.fieldnames == columns, f"Unexpected columns in {path.name}")
        for row in reader:
            require(None not in row and None not in row.values(), "Ragged data")
            require(row["device"] in ("pc", "mobile") and row["entry"] in ENTRIES
                    and row["side"] in SIDES, "Unknown run")
            yield row


def counts(path):
    result = defaultdict(lambda: defaultdict(Counter))
    columns = ["device", "entry", "group", "side", *METRICS]
    for r in parse_csv(path, columns):
        require(r["group"] in GROUPS, "Unrecognized sample group")
        m = {k: int(r[k]) for k in METRICS}
        n = m.pop("frames")
        size = m["correct"] + m["wrong"] + m["blank"]
        require(n > 0 and min(m.values()) >= 0 and 1 <= size <= 6, "Invalid counts")
        require(all(m[k] in (0, 1) for k in ("all_names", "offered", "whole", "phase", "level")),
                "Invalid flags")
        require(m["all_names"] == int(size == m["correct"]) and m["whole"] <= min(m["all_names"], m["offered"]),
                "Invalid row accounting")
        require(m["unresolved"] + m["weak"] <= m["blank"], "Invalid abstention breakdown")
        matches = m["observed"] + m["portrait"] + m["title"]
        require(m["unresolved"] <= matches and matches + m["weak"] <= size, "Invalid template counts")
        target = result[r["device"], r["entry"], r["group"]][r["side"]]
        target.update({k: v * n for k, v in m.items()})
        target.update(frames=n, cards=n * size)
    require(bool(result), "Empty score file")
    for (device, entry, group), sides in result.items():
        require(set(sides) == set(SIDES), "Unpaired readers")
        require(all((device, other, group) in result for other in ENTRIES), "Missing entry point")
        for reference in (sides["base"], result[device, "cards", group]["base"]):
            require(all(reference[k] == sides["candidate"][k] for k in ("frames", "cards")), "Different denominators")
    return result


def percentile(values, q):
    # Linear interpolation between adjacent order statistics.
    i = (len(values) - 1) * q
    a = math.floor(i)
    return values[a] + (values[math.ceil(i)] - values[a]) * (i - a)


def trials(path):
    result = defaultdict(dict)
    if not path.exists():
        return result
    columns = ["device", "entry", "side", "trial", "peak_mib", "cold_ms", "cpu_cores", "ms"]
    for r in parse_csv(path, columns):
        times = json.loads(r["ms"])
        require(isinstance(times, list) and times and times == sorted(times), "Expected sorted latency samples")
        other = {k: float(r[k]) for k in ("peak_mib", "cold_ms", "cpu_cores")}
        require(all(type(v) in (float, int) and math.isfinite(v) and v >= 0
                    for v in [*times, *other.values()]), "Invalid measurement")
        run = result[r["device"], r["entry"], r["side"]]
        trial = int(r["trial"])
        require(trial >= 1 and trial not in run, "Invalid trial number")
        run[trial] = dict(n=len(times), p50=percentile(times, .5), p95=percentile(times, .95), **other)
    for (device, entry, side), run in result.items():
        require(set(run) == set(range(1, len(run) + 1)), "Non-contiguous trials")
        for peer in SIDES:
            other = result.get((device, entry, peer), {})
            require(run.keys() == other.keys(), "Unpaired timings")
            require(all(t["n"] == run[1]["n"] for t in other.values()), "Different timing sample sizes")
    return result


def versions(folder):
    path = folder / "revisions.json"
    if not path.is_file():
        return []
    refs = json.loads(path.read_bytes())
    keys = {"base", "base_static", "candidate", "candidate_static"}
    require(set(refs) in (keys, keys | {"patch"}) and all(re.fullmatch("[a-f0-9]{40}", v)
            for v in refs.values()), "Expected full Git revisions")
    lines = [f"上游 `{refs['base'][:12]}`，模板版 `{refs['candidate'][:12]}`。"
             "完整提交及静态资源版本见 [revisions.json](revisions.json)。", ""]
    if "patch" in refs:
        lines += [f"本轮使用的是移植前的本地提交。可在本轮上游应用公开提交 `{refs['patch'][:12]}` 的同一补丁。", ""]
    return lines


def library_comparison(folder, data):
    path = folder / "libraries.csv"
    if not path.exists():
        return []
    main = data["pc", "cards", "main"]["candidate"]
    libraries = {"stock": Counter(), "stock_font": Counter()}
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            values = {k: int(row[k]) for k in ("correct", "wrong", "blank", "whole")}
            n = int(row["frames"])
            require(n > 0 and min(values.values()) >= 0 and 0 <= values["whole"] <= int(values["correct"] == 3)
                    and values["correct"] + values["wrong"] + values["blank"] == 3, "Bad library comparison")
            bucket = libraries[row["library"]]
            bucket.update({k: v * n for k, v in values.items()})
            bucket.update(frames=n)
    lines = ["", "## 同一批画面换模板库", "",
             "比较标记起点后约 233 ms 的已知阶段读卡。按实际返回的 ID 计分。"
             "部分行无法确认是干员时会沿用上游识别，数字包含这些回退。"
             "前两行由 [libraries.csv](libraries.csv) 重算。", "",
             "| 建库材料 | 正确 / 卡 | 错 / 空 | 整组可选 / 帧 |", "|---|---:|---:|---:|"]
    for label, stats in (("仅通用立绘", libraries["stock"]), ("通用立绘、字形和控件", libraries["stock_font"]),
                         ("复核卡面、含皮肤立绘、字形和控件", main)):
        require(stats["frames"] == main["frames"] and 3 * stats["frames"] == main["cards"], "Unequal test sets")
        lines.append(f"| {label} | {stats['correct']} / {main['cards']} | {stats['wrong']} / {stats['blank']} "
                     f"| {stats['whole']} / {main['frames']} |")
    return lines


def render(folder):
    data = counts(folder / "counts.csv")
    timed = trials(folder / "trials.csv")
    lines = ["# ArkHarness 合成奖励识别对照", "", *versions(folder),
             "两版读取同一批画面。正确数以返回的商店 ID 对应的干员或装备名称为准。"
             "“错 / 空”分别统计返回错误名称和没有返回 ID。整组可选要求所有奖励名称正确，且原槽位与选项一一对应。"
             "付费对照行的可选数用于检查误触。", ""]
    for entry in ENTRIES:
        lines += ["## " + ENTRIES_ZH[entry], ""]
        if entry == "cards":
            lines += ["给定商店等级、是否奖励和目标格数。两侧读取相同的奖励位，付费对照读取整行。", ""]
        else:
            lines += ["由 `Reader.read_shop` 从画面判断等级与阶段。识别到名字后仍可能没有可选奖励。"
                      "这里不要求资金、回合等字段齐全，也没有测试点击或对局决策。", ""]
        lines += ["| 样本 | 帧 | 卡 | 上游正确 | 上游错 / 空 | 模板版正确 | 模板版错 / 空 | 整组可选（上游 → 模板版） | 有可选奖励（上游 → 模板版） |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for device in ("pc", "mobile"):
            for group in GROUPS:
                sides = data.get((device, entry, group))
                if not sides:
                    continue
                a, b = sides["base"], sides["candidate"]
                def accuracy(row):
                    return f"{row['correct']} ({row['correct']/row['cards']:.2%})"
                name = ("PC" if device == "pc" else "移动") + " · " + LABELS[group]
                lines.append(f"| {name} | {a['frames']} | {a['cards']} | {accuracy(a)} | {a['wrong']} / {a['blank']} "
                             f"| {accuracy(b)} | {b['wrong']} / {b['blank']} | {a['whole']} → {b['whole']} "
                             f"| {a['offered']} → {b['offered']} |")
        lines.append("")
    lines += ["## 模板版的读卡证据", "",
              "前三列只统计通过相似度和分差门槛的匹配，包含未能映射到商店 ID 的候选。"
              "未进入模板分支的槽位不计入这三列。", "",
              "| 样本 | 卡面 | 脸部 | 字形 | 分数或分差不足 | ID 未绑定 |",
              "|---|---:|---:|---:|---:|---:|"]
    for (device, entry, group), sides in sorted(data.items()):
        b = sides["candidate"]
        if entry == "cards" and sum(b[k] for k in ("observed", "portrait", "title", "weak")):
            lines.append(f"| {device} · {LABELS[group]} | {b['observed']} | {b['portrait']} | {b['title']} "
                         f"| {b['weak']} | {b['unresolved']} |")
    lines += library_comparison(folder, data)
    if timed:
        lines += ["", "## 独立进程性能", "",
                  "每轮使用新进程，预热 4 次，交替先后次序。表中给出各轮中位数及最小值–最大值。"
                  "P50 和 P95 先在每轮内按线性插值计算。延迟不含文件解码。峰值内存涵盖进程启动和预热。"
                  "CPU 核数为计量循环的进程 CPU 时间除以墙钟时间。", "",
                  "| 入口 | 版本 | 轮 × 帧 | P50 ms | P95 ms | 峰值 MiB | 进程内启动至首结果 ms | CPU 核数 |",
                  "|---|---|---:|---:|---:|---:|---:|---:|"]
        for (device, entry, side), values in sorted(timed.items()):
            def cell(k):
                numbers = [x[k] for x in values.values()]
                return f"{statistics.median(numbers):.2f} ({min(numbers):.2f}–{max(numbers):.2f})"
            metrics = " | ".join(cell(k) for k in ("p50", "p95", "peak_mib", "cold_ms", "cpu_cores"))
            label = "上游" if side == "base" else "模板版"
            lines.append(f"| {device} · {ENTRIES_ZH[entry]} | {label} | {len(values)} × {values[1]['n']} | {metrics} |")
    lines += ["", "各时点可能来自同一窗口，不能把它们视为独立对局。完整商店入口的路径长度受识别完成率影响。"
              "使用自备截图时请同时报告样本选择、两个版本、设备标定及模板来源。", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=Path(__file__).resolve().parent / "results")
    parser.add_argument("--check", action="store_true", help="Compare against the existing report without writing")
    args = parser.parse_args()
    path = args.folder / "REPORT.md"
    text = render(args.folder)
    if args.check:
        if path.read_text(encoding="utf8") != text:
            raise SystemExit("Report differs from the supplied results")
        print("Report verified")
    else:
        path.write_text(text, encoding="utf8", newline="\n")
        print(path)
