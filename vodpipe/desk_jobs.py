"""Typed presets and local jobs for the desktop review server."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from .board_scan import bounded_jobs
from .desk_review import Conflict, plain
from .io import jsonl, load, records, save, valid_id
from .scan import check_jobs
from .shop_static import art_files
from .templates import Library, SCHEMA
from .vision import ROI, config

ASSETS = {
    "studio": ("识别适配器", "studio_frame.py"), "controls": ("控件模板", "manifest.json"),
    "board": ("棋盘姿态", "poses.npz"), "version": ("游戏版本表", "chess.json"),
    "cues": ("费用与出售", ""), "gear": ("装备指针", ""), "band": ("策略选择", ""),
    "drafts": ("选择面板", ""), "font": ("标题字体", ""), "icons": ("物品图标", ""),
    "badges": ("盟约徽标", ""), "coins": ("面额模板", ""), "cards": ("补充卡面", ""),
    "elite": ("精锐跨帧模板", ""), "shopArt": ("ArkHarness 商店美术", "")
}
OPTIONS = ("templatesOnly", "compensate", "dense", "moves", "repair", "gear", "recheck",
           "itemSources", "choices", "through", "boardCoordinates")


def load_source(key, name, rows):
    valid_id(key)
    check_jobs(rows)
    videos = {}
    sources = {}
    for r in rows:
        if not all(type(r.get(k)) in (float, int) and math.isfinite(r[k]) for k in ("start", "end")) \
                or not 0 <= r["start"] < r["end"]:
            raise ValueError("片段时间无效")
        path = Path(r["video"]).resolve()
        if videos.setdefault(r["game"], path) != path or sources.setdefault(r["game"], r["source"]) != r["source"]:
            raise ValueError("同一局必须使用同一份录播")
    return dict(id=key, name=name, jobs=rows, videos=videos)


def source_meta(source):
    rows = source["jobs"]
    return dict(id=source["id"], name=source["name"], count=len(rows),
                games=[dict(game=g, ready=p.is_file(), file=p.name,
                            rounds=[dict(n=w["round"], start=w["start"], end=w["end"])
                                    for w in sorted(rows, key=lambda item: item["round"]) if w["game"] == g])
                       for g, p in sorted(source["videos"].items())])


class Presets:
    def __init__(self, folder, store, paths):
        self.root, self.store = folder, store
        self.paths, self.assets = {}, []
        for key, (title, test) in ASSETS.items():
            value = paths.get(key)
            if value:
                p = Path(value).resolve()
                try:
                    files = art_files(p) if key == "shopArt" else (p / test if test else p,)
                except ValueError:
                    files = ()
                if files and all(f.is_file() for f in files):
                    self.paths[key] = p
            self.assets.append(dict(key=key, name=title, ready=key in self.paths,
                                    path=str(value or "")))
        version = self.paths.get("version")
        if version:
            for file in ("chess", "items", "tokens", "backups", "choices", "garrisons", "bonds"):
                f = version / (file + ".json")
                if f.is_file():
                    self.paths[file] = f
        self.bank = Library(self.paths["controls"]) if "controls" in self.paths else None
        self.cues = [r for r in self.bank.listing() if r["geometry"]] if self.bank else []
        self.flags = dict(
            shop=self.has("studio"), board=self.has("studio", "board", "controls"),
            full=self.has("studio", "board", "controls", "version", "cues"),
            gear=self.has("items", "gear"), itemSources=self.has("gear", "items", "garrisons", "choices", "bonds"),
            choices="drafts" in self.paths or "band" in self.paths)
        self.default = dict(name="默认方案", hz=10, roi=ROI, bank=self.bank.digest if self.bank else "",
                            cues={}, templatesOnly=True, compensate=True, dense=False, moves=True,
                            repair=True, gear=self.flags["gear"], recheck=True, itemSources=self.flags["itemSources"],
                            choices=self.flags["choices"], through=True, boardCoordinates=False)

    def has(self, *keys):
        return all(k in self.paths for k in keys)

    def get(self):
        return self.store.settings("scan", self.default)

    def validate(self, raw, *, preview=False):
        if not isinstance(raw, dict) or set(raw) != set(self.default):
            raise ValueError("方案字段不完整，请检查配置文件")
        value = {k: raw[k] for k in OPTIONS}
        if any(type(v) is not bool for v in value.values()):
            raise ValueError("选项必须为开关")
        hz = raw["hz"]
        if type(hz) not in (float, int) or not 1 <= hz <= 30:
            raise ValueError("采样率应为 1 至 30 帧/秒，不能高于原片帧率")
        if not isinstance(raw["roi"], dict):
            raise ValueError("请提供四个识别区域")
        try:
            roi = config(raw["roi"])
        except ValueError as e:
            raise ValueError("识别区越界或尺寸过小，请检查区域坐标") from e
        if raw["bank"] != self.default["bank"]:
            raise ValueError("控件库已变更，请重置方案或选用配套的模板库")
        if not isinstance(raw["cues"], dict) or (raw["cues"] and not self.bank):
            raise ValueError("未找到可用的控件模板库")
        if value["gear"] and not self.flags["gear"] or value["choices"] and not self.flags["choices"]:
            raise ValueError("当前环境缺少对应模板")
        if value["itemSources"] and not (self.flags["itemSources"] and value["gear"] and value["recheck"]):
            raise ValueError("装备来源要求同时启用物品追踪和松手后复查")
        if value["dense"] and not value["recheck"]:
            raise ValueError("密集复查需要启用松手后复查")
        value.update(roi=roi, hz=hz, bank=raw["bank"], cues=raw["cues"], name=plain(raw["name"]) or "默认方案")
        if self.bank:
            try:
                with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                    path = Path(tmp) / "settings.json"
                    self.write_settings(value, path)
                    bank = Library(self.paths["controls"], path)
                    if bank.digest != value["bank"]:
                        raise ValueError("控件库已变更，请重启工作台")
                    if preview:
                        return bank
            except (KeyError, TypeError, AttributeError) as exc:
                raise ValueError("控件配置格式错误") from exc
        if preview:
            raise ValueError("未连接控件模板库")
        return value

    @staticmethod
    def write_settings(v, path):
        save(path, json.dumps(dict(schema=SCHEMA, bank=v["bank"], cues=v["cues"]), ensure_ascii=False))

    def stages(self, folder, jobs, mode, p):
        """Compose argv from trusted paths and typed switches. No user shell commands."""
        paths = self.paths
        if mode not in ("shop", "board", "full") or not self.flags[mode]:
            raise ValueError("此扫描模式缺少本地资源，请检查识别配置")
        args = ["--jobs", folder/"jobs.jsonl", "--out", folder]
        studio = ["--studio", paths["studio"]]
        pure = ["--templates-only"] if p["templatesOnly"] else []
        titles = ["--shop-font", paths["font"]] if self.has("font") else []
        if self.has("shopArt"):
            titles.extend(["--shop-art", paths["shopArt"]])
        bank = ["--controls", paths["controls"], "--settings", folder/"settings.json"] if self.bank else []
        board = ["--board", paths["board"]] if mode != "shop" else []
        cmd = ["scan", *args, "--all", "--rounds", "all", *studio, *pure, *bank, *board,
               "--hz", p["hz"], "--roi", folder/"roi.json", *titles]
        if board and not p["compensate"]:
            cmd.append("--no-dim")
        if mode == "full" and p["through"]:
            cmd.extend(["--through-openings", folder])
        yield ("商店与开场棋盘" if board else "商店动作", cmd)
        if mode != "full":
            return
        for game in sorted({j["game"] for j in jobs}):
            scope = args + ["--game", game]
            base = scope + studio + board + pure + bank + titles + ["--cues", paths["cues"], "--chess", paths["chess"]]
            trace = ["prep-trace", *base]
            if pure and self.has("font"):
                trace.extend(["--panel-font", paths["font"]])
            ledger = ["prep-ledger", *base, "--shop", folder]
            if self.has("elite"):
                ledger.extend(["--elite-templates", paths["elite"]])
            review = ["prep-review", *scope, "--ledger", "--timeline"]
            if p["repair"]:
                trace.append("--repair-drags")
            if p["moves"]:
                trace.append("--moves")
                review.append("--moves")
            if p["dense"]:
                trace.append("--dense")
                ledger.append("--dense")
            if p["gear"]:
                trace.extend(["--gear", paths["gear"], "--items", paths["items"]])
                ledger.extend(["--items", paths["items"], "--pointer", paths["gear"]])
            yield (f"第 {game} 局 · 整备追踪", trace)
            rounds = {j["round"] for j in jobs if j["game"] == game}
            band = 1 in rounds and self.has("band")
            draft = bool(rounds - {1}) and self.has("drafts")
            if p["choices"] and (band or draft):
                choice = ["prep-choices", *scope, *studio, *pure]
                if band:
                    choice.extend(["--band", paths["band"]])
                if draft:
                    choice.extend(["--templates", paths["drafts"]])
                    if self.has("font", "choices"):
                        choice.extend(["--panel-font", paths["font"], "--choices-db", paths["choices"]])
                        if self.has("items"):
                            choice.extend(["--items", paths["items"]])
                yield (f"第 {game} 局 · 回合选择", choice)
                review.append("--choices")
            if p["recheck"]:
                ledger.extend(["--recheck", "--panels"])
                if self.has("font"):
                    ledger.extend(["--panel-font", paths["font"]])
                    if p["gear"] and self.has("tokens"):
                        ledger.extend(["--tokens", paths["tokens"]])
                for key, flag in [("cards", "cards"), ("backups", "backups"), ("icons", "item-icons")]:
                    if self.has(key) and (key != "icons" or p["gear"]):
                        ledger.extend(["--"+flag, paths[key]])
                if p["itemSources"]:
                    ledger.append("--item-sources")
                    for key in ("badges", "coins"):
                        if self.has(key):
                            ledger.extend(["--source-"+key, paths[key]])
            if p["boardCoordinates"]:
                review.append("--board-coordinates")
            yield (f"第 {game} 局 · 实例队列", ledger)
            yield (f"第 {game} 局 · 时间线", review)


class Runner:
    def __init__(self, presets, register):
        self.p = presets
        self.register = register
        self.root = presets.root / "runs"
        self.lock = threading.RLock()
        self.active = self.proc = self.worker = None
        self.stop = threading.Event()
        self.runs = {}
        for file in sorted(self.root.glob("run_*/status.json")):
            try:
                row = json.loads(load(file))
                if not isinstance(row, dict) or valid_id(row["id"]) != file.parent.name:
                    raise ValueError("任务目录和任务标识不匹配")
                if row["state"] == "done":
                    self.register(row, file.parent)
                elif row["state"] in ("running", "stopping"):
                    row.update(state="stopped", stage="上次服务已中断")
            except (KeyError, ValueError, OSError, TypeError) as exc:
                # Leave the saved status intact. Restoring a moved input can recover the run.
                row = dict(id=file.parent.name, name=file.parent.name, mode="unknown", state="offline",
                           stage="历史任务未接入", logs=[], error=str(exc), created=int(file.stat().st_mtime))
            self.runs[row["id"]] = row

    def summary(self):
        with self.lock:
            return [dict(r, logs=r["logs"][-12:]) for r in reversed(list(self.runs.values()))]

    def _update(self, row, **updates):
        with self.lock:
            row.update(updates)
            save(self.root / row["id"] / "status.json", json.dumps(row, ensure_ascii=False))

    def launch(self, source, data):
        with self.lock:
            if self.active:
                raise Conflict("已有扫描在运行，请等待结束或先停止")
            latest = self.p.get()
            if latest["rev"] != data.get("rev"):
                raise Conflict("扫描配置已变更，请刷新")
            settings = self.p.validate(latest["value"])
            requested = data.get("windows")
            if not isinstance(requested, list) or not requested or len(requested) > len(source["jobs"]):
                raise ValueError("请至少选择一段录播")
            keys = set()
            for pair in requested:
                if not isinstance(pair, list) or len(pair) != 2 or any(type(v) is not int for v in pair):
                    raise ValueError("无效的局号或回合")
                keys.add(tuple(pair))
            chosen = [w for w in source["jobs"] if (w["game"], w["round"]) in keys]
            if len(chosen) != len(requested) or any(not source["videos"][w["game"]].is_file() for w in chosen):
                raise ValueError("找不到片段或原片已离线")
            jobs = list(bounded_jobs(source["jobs"], chosen))
            ident = "run_" + time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:8]
            folder = self.root / ident
            mode = data["mode"]
            steps = list(self.p.stages(folder, jobs, mode, settings))
            name = plain(data.get("name", "")) or f'{source["name"]} · {time.strftime("%m/%d %H:%M")}'
            folder.mkdir(parents=True)
            jsonl(folder/"jobs.jsonl", jobs)
            save(folder/"roi.json", json.dumps(settings["roi"]))
            save(folder/"preset.json", json.dumps(settings, ensure_ascii=False))
            self.p.write_settings(settings, folder/"settings.json")
            row = dict(id=ident, name=name, source=source["id"], preset=settings["name"], hz=settings["hz"],
                       mode=mode, created=int(time.time()), count=len(jobs), games=len({j["game"] for j in jobs}),
                       stage="准备扫描", step=0, total=len(steps), state="running", logs=[], progress=0)
            self._update(row)
            self.stop.clear()
            self.runs[ident] = self.active = row
            self.worker = threading.Thread(target=self._run, args=(row, steps, folder), daemon=True)
            self.worker.start()
            return row.copy()

    def cancel(self, ident):
        with self.lock:
            if not self.active or self.active["id"] != ident or self.active["state"] != "running":
                raise Conflict("该任务已结束")
            self.stop.set()
            self._update(self.active, state="stopping", stage="正在停止")
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()

    def close(self):
        with self.lock:
            if self.active and self.active["state"] == "running":
                self.cancel(self.active["id"])
            worker = self.worker
        if worker:
            worker.join(timeout=10)

    def _run(self, row, steps, folder):
        try:
            for step, (name, cmd) in enumerate(steps):
                with self.lock:
                    if self.stop.is_set():
                        raise InterruptedError
                    self._update(row, step=step+1, stage=name, progress=int(100*step/len(steps)))
                    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
                    self.proc = subprocess.Popen([sys.executable, "-u", "-m", "vodpipe", *map(str, cmd)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf8", errors="replace", env=env,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                frames = 0
                with self.proc as process, (folder/"scan.log").open("a", encoding="utf8") as log:
                    for line in process.stdout:
                        log.write(line)
                        log.flush()
                        with self.lock:
                            if line.strip():
                                row["logs"] = (row["logs"] + [line.strip()[:450]])[-30:]
                            if step == 0 and re.match(r"G\d+ R\d+", line):
                                frames += 1
                                expected = row["count"] * (1 if row["mode"] == "shop" else 2)
                                row["progress"] = min(99, int(100 * min(1, frames / expected) / len(steps)))
                if self.stop.is_set():
                    raise InterruptedError
                if process.returncode:
                    raise RuntimeError(row["logs"][-1] if row["logs"] else "扫描器退出")
            with self.lock:
                if self.stop.is_set():
                    raise InterruptedError
                if row["mode"] == "full":
                    groups = [records(p) for p in sorted((folder/"prep").glob("game-*/prep_timeline.jsonl"))]
                    if len(groups) != row["games"]:
                        raise ValueError("整备时间线缺失")
                    jsonl(folder/"prep_timeline.all.jsonl", [e for group in groups for e in group])
                self.register(row, folder)
                self._update(row, state="done", stage="扫描完成", progress=100)
        except InterruptedError:
            self._update(row, state="stopped", stage="已停止")
        except Exception as exc:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
            self._update(row, state="failed", stage="扫描失败", error=str(exc)[:650])
        finally:
            with self.lock:
                self.active = self.proc = None
