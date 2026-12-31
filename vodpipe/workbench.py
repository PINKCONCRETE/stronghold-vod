"""Local interactive scan, calibration and human review desk (loopback only)."""
from __future__ import annotations

import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import threading
from urllib.parse import parse_qs, urlsplit
import uuid

from . import __version__
from .desk_jobs import Presets, Runner, load_source, source_meta
from .desk_media import Frames, MEDIA, byte_range
from .desk_review import ACTIONS, Batch, Conflict, MOVES, SPECIAL, Store, VALID, plain
from .io import load, records, save, valid_id

PUBLIC_FILES = {"/": ("workbench.html", "text/html; charset=utf-8"),
                "/desk.js": ("workbench.js", "text/javascript; charset=utf-8"),
                "/desk.css": ("workbench.css", "text/css; charset=utf-8")}


def register(sub):
    p = sub.add_parser("workbench", help="启动本机工作台，校准、扫描、复核并导出")
    p.add_argument("--workspace", type=Path, default=Path("local/workbench"))
    p.add_argument("--config", type=Path, help="可信的本地工作台清单，默认使用工作目录中的 desk.json")
    p.add_argument("--port", type=int, default=8765, help="监听本机端口，0 表示自动分配")
    p.add_argument("--open", action="store_true", help="就绪后在默认浏览器打开")
    p.add_argument("--demo", action="store_true", help="在独立子目录使用合成商店录播")
    p.add_argument("--studio", type=Path, help="可信任的本地识别器目录")
    p.add_argument("--controls", type=Path)
    p.add_argument("--board", type=Path)
    p.add_argument("--version-dir", type=Path)
    p.add_argument("--media-root", type=Path, action="append", help="允许选择的本地录播目录")
    p.add_argument("--jobs", type=Path, help="使用自备清单，替代配置中的数据批次")
    p.add_argument("--timeline", type=Path, help="匹配该清单的整备时间线 JSONL")
    p.add_argument("--shop", type=Path, help="含 candidates.jsonl 的商店批次")
    return p


def demo_config(folder):
    """Prepare a versioned, reproducible sample in a separate workspace."""
    from importlib.util import find_spec
    if find_spec("vodpipe.examples"):
        from .examples import demo
    else:
        from examples import demo  # Source checkout.
    sample = Path(folder).resolve() / "sample-v1"
    if not sample.exists():
        demo.build(sample, pages=False)
    adapter = sample / "studio" / "studio_frame.py"
    required = (sample / "shop.avi", sample / "jobs.jsonl", sample / "candidates.jsonl", adapter)
    if not all(p.is_file() for p in required) or adapter.read_bytes() != Path(demo.__file__).with_name(adapter.name).read_bytes():
        raise ValueError("示例目录不完整或适配器已变更，请用 --workspace 指定新的空目录")
    return dict(resources=dict(studio=adapter.parent),
                sources=[dict(id="sample", name="合成录播", file=sample/"jobs.jsonl")],
                batches=[dict(id="sample", name="示例 · 商店动作", source="sample", shop=sample)])


def options(args):
    file = args.config or args.workspace / "desk.json"
    data = json.loads(load(file)) if args.config or file.is_file() else {}
    if args.media_root:
        data["mediaRoots"] = args.media_root
    if args.jobs or args.timeline or args.shop:
        data["sources"] = [dict(id="source", name="本地录播", file=args.jobs or "local/reprise.jsonl")]
        data["batches"] = []
        if args.timeline:
            data["batches"].append(dict(id="prep", source="source", name="整备轨迹", timeline=args.timeline))
        if args.shop:
            data["batches"].append(dict(id="shop", source="source", name="商店动作", shop=args.shop))
    elif not data.get("sources") and Path("local/reprise.jsonl").is_file():
        data["sources"] = [dict(id="reprise", name="复奏录播", file="local/reprise.jsonl")]
    for k in ("studio", "board", "controls", "version_dir"):
        if value := getattr(args, k):
            data.setdefault("resources", {})["version" if k == "version_dir" else k] = value
    return data


class Desk:
    def __init__(self, workspace, config):
        self.workspace = Path(workspace).resolve()
        self.store = Store(self.workspace)
        self.presets = Presets(self.workspace, self.store, config.get("resources", {}))
        self.sources = {}
        self.batches = {}
        self.snapshots = {}
        self.frames = Frames()
        self.lock = threading.RLock()
        # A browser can prepare a replacement file, never install or execute an adapter.
        self.manifest = {
            "resources": {r["key"]: r["path"] for r in self.presets.assets if r["path"]},
            "mediaRoots": [str(p) for p in config.get("mediaRoots", [])],
            "sources": [{k: str(s[k]) for k in ("id", "name", "file")} for s in config.get("sources", [])],
            "batches": [{k: str(b[k]) for k in ("id", "name", "source", "timeline", "shop", "snapshots", "itemNotes")
                         if b.get(k)} for b in config.get("batches", [])],
        }
        self.media_roots = [Path(path).resolve() for path in config.get("mediaRoots", [])]
        self.media_roots.append(self.workspace/"videos")
        self.media_roots[-1].mkdir(exist_ok=True)
        self.token = secrets.token_hex(24)
        for src in config.get("sources", []):
            self.add_source(src["id"], src["name"], records(src["file"]))
        for path in sorted((self.workspace/"inputs").glob("source_*.json")):
            src = json.loads(load(path))
            self.add_source(path.stem, src["name"], src["jobs"])
        for entry in config.get("batches", []):
            path = Path(entry["shop"])/"candidates.jsonl" if "shop" in entry else entry["timeline"]
            self.add_batch(entry["id"], entry["name"], entry["source"], path, "shop" in entry,
                           entry.get("itemNotes"), entry.get("snapshots"))
        self.runner = Runner(self.presets, self.register_run)

    def add_source(self, key, label, jobs):
        if key in self.sources:
            raise ValueError("重复的录播清单编号")
        self.sources[key] = load_source(key, label, jobs)

    def add_batch(self, key, label, sid, path, shop, notes=None, boards=None):
        batch = Batch(key, label, self.sources[sid], path, shop=shop, item_notes=notes)
        snapshots = {}
        if boards:
            for row in records(boards):
                snapshots[row["game"], row["round"]] = dict(time=row.get("t"), status=row.get("status"),
                    cells=[{k: c.get(k) for k in ("cell", "name", "facing", "review", "kind")} for c in row["cells"]])
        with self.lock:
            if key in self.batches:
                raise ValueError("重复的批次编号")
            self.snapshots[key] = snapshots
            self.batches[key] = batch

    def register_run(self, row, folder):
        shop = row["mode"] != "full"
        file = folder/("candidates.jsonl" if shop else "prep_timeline.all.jsonl")
        source = self.sources.get(row["source"])
        if not source:
            raise ValueError("录播清单未接入")
        available = {(w["game"], w["round"]): w for w in source["jobs"]}
        for saved in records(folder/"jobs.jsonl"):
            job = available.get((saved["game"], saved["round"]))
            if not job or any(saved[k] != job[k] for k in ("source", "start", "end")) or (
                    Path(saved["video"]).resolve() != source["videos"][saved["game"]]):
                raise ValueError("录播清单已改变，请重新载入原清单")
        boards = folder/"board_snapshots.jsonl"
        self.add_batch(row["id"], row["name"], row["source"], file, shop,
                       boards=boards if boards.is_file() else None)

    def media(self):
        paths = {video for source in list(self.sources.values()) for video in source["videos"].values()}
        for root in self.media_roots:
            if root.is_dir():
                paths.update(p.resolve() for p in root.iterdir() if p.is_file() and p.suffix.lower() in MEDIA
                             and p.resolve().is_relative_to(root))
        from .io import field_id
        return {field_id(str(p))[:20]: p for p in sorted(paths)
                if p.is_file() and p.suffix.lower() in MEDIA}

    def import_windows(self, data):
        media = self.media()
        if not isinstance(data.get("windows"), list) or not 1 <= len(data["windows"]) <= 1000:
            raise ValueError("片段数量应在 1 至 1000 之间")
        jobs = []
        lengths = {}
        for segment in data["windows"]:
            media_id = segment["media"]
            if media_id not in media:
                raise ValueError("未授权的原片，请先在本地配置录播目录")
            path = media[media_id]
            if path not in lengths:
                lengths[path] = self.frames.metadata(path)["duration"]
            if float(segment["end"]) > lengths[path]+.04:
                raise ValueError(f"片段超出原片时长 {lengths[path]:.2f} 秒")
            row = dict(source="video_"+media_id, video=str(path),
                       **{k: segment[k] for k in ("game", "round", "start", "end")})
            if data.get("reprise") is True:
                row["band"] = "band_bonus"
            jobs.append(row)
        key = "source_" + uuid.uuid4().hex[:12]
        name = plain(data["name"]) or "新录播"
        src = load_source(key, name, jobs)
        for game in src["videos"]:
            selected = sorted((r for r in jobs if r["game"] == game), key=lambda r: r["round"])
            if any(a["end"] > b["start"] for a, b in zip(selected, selected[1:])):
                raise ValueError("同局片段必须按回合顺序排列且不能重叠")
        with self.lock:
            save(self.workspace/"inputs"/(key+".json"), json.dumps(dict(name=name, jobs=jobs), ensure_ascii=False))
            self.sources[key] = src
        return source_meta(src)

    def initial(self):
        with self.lock:
            sources = [source_meta(s) for s in self.sources.values()]
            batches = [b.meta() for b in self.batches.values()]
        return dict(sources=sources, batches=batches, actions=ACTIONS, specials=SPECIAL, moves=sorted(MOVES),
                    shopActions=sorted(VALID), version=__version__, settings=self.presets.get(),
                    defaults=self.presets.default, resources=self.presets.assets, features=self.presets.flags,
                    jobs=self.runner.summary(), inbox=str(self.media_roots[-1]))

    def call(self, path, data):
        if path == "bootstrap":
            return self.initial()
        if path == "manifest":
            return self.manifest
        if path == "library":
            return self.presets.cues
        if path == "media":
            return [dict(id=i, name=p.name, size=p.stat().st_size) for i, p in self.media().items()]
        if path == "add-source":
            return self.import_windows(data)
        if path == "validate":
            return self.presets.validate(data["value"])
        if path == "inspect":
            bank = self.presets.validate(data["value"], preview=True)
            return self.frames.inspect(self.recording(data), float(data["t"]), bank, data["cue"])
        if path == "settings":
            return self.store.put("scan", data["rev"], self.presets.validate(data["value"]))
        if path == "runs":
            return self.runner.summary()
        if path == "scan":
            return self.runner.launch(self.sources[data["source"]], data)
        if path == "cancel":
            self.runner.cancel(valid_id(data["id"]))
            return {"ok": True}
        if path == "probe":
            return self.frames.metadata(self.recording(data))
        batch = self.batches[valid_id(data["batch"])]
        if path == "events":
            return dict(meta=batch.meta(), rows=batch.rows, edits=self.store.decisions(batch))
        if data.get("digest") != batch.digest:
            raise Conflict("页面对应的批次已变更，请刷新")
        if path == "detail":
            event = batch.by_id[data["id"]]
            details = batch.detail(data["id"])
            details["snapshot"] = self.snapshots[batch.key].get((event["game"], event["round"]))
            return details
        if path == "review":
            rid = valid_id(data["id"])
            return self.store.change(batch, data["digest"], {rid: data["value"]})[rid]
        if path == "restore":
            backup = data["backup"]
            if (not isinstance(backup, dict) or backup.get("schema") != "vodpipe.desk.1"
                    or backup.get("digest") != batch.digest):
                raise ValueError("这份复核存档不属于当前批次")
            edits = backup.get("edits")
            if not isinstance(edits, dict) or any(not isinstance(v, dict) for v in edits.values()):
                raise ValueError("无效的复核存档")
            # Merge only into untouched slots. Never clobber decisions made on this machine.
            existing = self.store.decisions(batch)
            if set(edits)-set(batch.index):
                raise ValueError("存档中有不属于这批的事件")
            missing = {k: dict(v, rev=existing.get(k, {}).get("rev", 0))
                       for k, v in edits.items() if existing.get(k, {}).get("state", "pending") == "pending"}
            return self.store.change(batch, batch.digest, missing) if missing else {}
        if path == "export":
            edits = self.store.decisions(batch)
            if data.get("kind") == "backup":
                return dict(schema="vodpipe.desk.1", digest=batch.digest,
                            edits={k: v for k, v in edits.items() if v["state"] != "pending"})
            if data.get("kind") == "labels":
                checked = batch.labels(edits)
                if not checked:
                    raise ValueError("当前批次还没有已确认的动作")
                return checked
        raise ValueError("未知操作")

    def recording(self, query):
        p = self.sources[query["source"]]["videos"][int(query["game"])]
        if not p.is_file() or p.suffix.lower() not in MEDIA:
            raise FileNotFoundError("原片不可用")
        return p


class Handler(BaseHTTPRequestHandler):
    """Small same-origin interface with no file browser or arbitrary command endpoint."""
    server_version = "VodDesk"
    def log_message(self, *args):
        pass

    @property
    def desk(self):
        return self.server.desk

    def _allowed(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        # A clicked link may navigate to the UI from another site. Media and APIs
        # must still be requested directly or by the workbench itself.
        landing = (self.command == "GET" and self.path == "/"
                   and self.headers.get("Sec-Fetch-Mode") == "navigate"
                   and self.headers.get("Sec-Fetch-Dest") == "document")
        return (host in {f"localhost:{port}", f"127.0.0.1:{port}"}
                and self.headers.get("Origin") in (None, "http://"+host)
                and (landing or self.headers.get("Sec-Fetch-Site", "none") in {"none", "same-origin"}))

    def _headers(self, code, kind, length):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")

    def _send(self, data, kind="application/json; charset=utf-8", code=200):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        compress = len(data) > 4096 and "gzip" in self.headers.get("Accept-Encoding", "") and not kind.startswith("image")
        if compress:
            data = gzip.compress(data, compresslevel=3)
        self._headers(code, kind, len(data))
        if compress:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _stream(self, path):
        total = path.stat().st_size
        header = self.headers.get("Range")
        try:
            lo, hi = byte_range(header, total)
        except ValueError:
            self._headers(416, "text/plain", 0)
            self.send_header("Content-Range", f"bytes */{total}")
            self.end_headers()
            return
        self._headers(206 if header else 200, MEDIA[path.suffix.lower()], hi-lo+1)
        self.send_header("Accept-Ranges", "bytes")
        if header:
            self.send_header("Content-Range", f"bytes {lo}-{hi}/{total}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as f:
            f.seek(lo)
            length = hi-lo+1
            while length:
                buf = f.read(min(length, 256*1024))
                if not buf:
                    break
                self.wfile.write(buf)
                length -= len(buf)

    def _dispatch(self):
        if not self._allowed():
            return self._send({"error": "仅允许从本地工作台访问"}, code=403)
        url = urlsplit(self.path)
        if self.command == "POST":
            if (not url.path.startswith("/api/") or self.headers.get_content_type() != "application/json"
                    or self.headers.get("X-Desk-Key") != self.desk.token):
                return self._send({"error": "工作台已重启，请刷新页面"}, code=403)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 12 * 1024 * 1024:
                return self._send({"error": "请求为空或超过 12 MB"}, code=413)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("无效的请求")
            return self._send(self.desk.call(url.path.removeprefix("/api/"), data))
        if url.path in PUBLIC_FILES:
            file, mime = PUBLIC_FILES[url.path]
            content = Path(__file__).with_name(file).read_bytes()
            if url.path == "/":
                content = content.replace(b"__DESK_KEY__", self.desk.token.encode())
            return self._send(content, mime)
        args = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/video":
            return self._stream(self.desk.recording(args))
        if url.path == "/frame":
            return self._send(self.desk.frames.frame(self.desk.recording(args), float(args["t"]),
                                                     args.get("size", "full")), "image/jpeg")
        return self._send({"error": "未找到资源"}, code=404)

    def _request(self):
        try:
            self._dispatch()
        except (ConnectionError, TimeoutError):
            pass
        except Conflict as e:
            self._send({"error": str(e)}, code=409)
        except (KeyError, FileNotFoundError):
            self._send({"error": "找不到批次、片段或原片"}, code=404)
        except (TypeError, ValueError, IndexError, OverflowError) as e:
            self._send({"error": str(e)[:240]}, code=400)
        except Exception as exc:
            print(type(exc).__name__, str(exc)[:400], flush=True)
            self._send({"error": "本地服务处理失败，请查看工作台日志"}, code=500)

    do_GET = do_HEAD = do_POST = _request


def serve(args):
    import cv2
    cv2.setNumThreads(1)
    if args.demo and any((args.config, args.jobs, args.shop, args.timeline, args.studio,
                          args.board, args.version_dir, args.controls, args.media_root)):
        raise SystemExit("示例模式使用独立资源，请单独运行 workbench --demo")
    workspace = args.workspace / "demo" if args.demo else args.workspace
    if not 0 <= args.port <= 65535:
        raise SystemExit("端口必须在 0 至 65535 之间")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as exc:
        raise SystemExit(f"本机端口 {args.port} 不可用，可添加 --port 0 自动选择端口") from exc
    with server:
        config = demo_config(workspace) if args.demo else options(args)
        server.desk = Desk(workspace, config)
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Stronghold VOD  {url}   Ctrl+C 停止服务", flush=True)
        if args.open:
            import webbrowser
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.desk.runner.close()
            server.desk.frames.close()
