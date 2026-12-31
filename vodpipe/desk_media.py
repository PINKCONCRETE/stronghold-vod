"""Serve only indexed local recordings and bounded, cached evidence frames."""
from __future__ import annotations

import base64
from collections import OrderedDict
from contextlib import contextmanager
import math
import re
import threading

import cv2

from .scan import video
from .vision import canonical

MEDIA = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
         ".mkv": "video/x-matroska", ".webm": "video/webm", ".avi": "video/x-msvideo"}


def byte_range(header, size):
    if not header:
        return (0, size-1)
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if match is None or not any(match.groups()):
        raise ValueError("Invalid byte range")
    left, right = match.groups()
    first = int(left) if left else max(0, size-int(right))
    last = min(size-1, int(right)) if right and left else size-1
    if not 0 <= first <= last < size:
        raise ValueError("Range outside file")
    return (first, last)


class Frames:
    """Serialize seeking per decoder, not across the entire HTTP server."""
    def __init__(self):
        self.lock = threading.Condition()
        self.caps = {}
        self.busy = set()
        self.cache = OrderedDict()
        self.cache_bytes = 0

    @contextmanager
    def reader(self, path):
        with self.lock:
            self.lock.wait_for(lambda: len(self.busy) < 2)
            available = [k for k in self.caps if k not in self.busy]
            key = next((k for k in available if k[0] == path), None)
            if key is None:
                if len(self.caps) >= 3:
                    self.caps.pop(available[0]).release()
                key = (path, object())
                self.caps[key] = video(path)
            self.busy.add(key)
            cap = self.caps[key]
        try:
            yield cap
        finally:
            with self.lock:
                self.busy.remove(key)
                self.lock.notify_all()

    def close(self):
        with self.lock:
            self.lock.wait_for(lambda: not self.busy)
            for cap in self.caps.values():
                cap.release()
            self.caps.clear()

    def metadata(self, path):
        with self.reader(path) as cap:
            fps = cap.get(cv2.CAP_PROP_FPS)
            if not 0 < fps < 1000:
                raise ValueError("无法读取原片帧率")
            return dict(width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                        fps=round(fps, 6), duration=cap.get(cv2.CAP_PROP_FRAME_COUNT)/fps)

    def read(self, path, t):
        if not math.isfinite(t) or t < 0:
            raise ValueError("无效的取帧时间")
        with self.reader(path) as cap:
            fps = cap.get(cv2.CAP_PROP_FPS)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            if not 0 < fps < 1000 or frame_count < 1 or t*fps > frame_count + 1:
                raise ValueError("画面超出录播范围")
            n = min(round(t*fps), frame_count-1)
            current = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
            if 0 <= n-current <= 10:
                for _ in range(n-current):
                    cap.grab()
            else:
                cap.set(cv2.CAP_PROP_POS_FRAMES, n)
            ok, image = cap.read()
            if not ok or abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-n-1) > 1:
                raise ValueError("原片无法定位到所选帧")
        return image

    def inspect(self, path, t, bank, cue):
        """Measure a cue at its reference search area, before any JPEG compression."""
        if cue not in bank.geometry:
            raise ValueError("未知控件")
        gray = cv2.cvtColor(canonical(self.read(path, t)), cv2.COLOR_BGR2GRAY)
        (x, y, right, bottom), (l, top, r, b) = bank.geometry[cue]
        region = gray[top:b, l:r]
        score, point = None, (x-l, y-top)
        for sample in bank.active.get(cue, []):
            result = cv2.matchTemplate(region, sample, cv2.TM_CCOEFF_NORMED)
            _, best, _, xy = cv2.minMaxLoc(result)
            if score is None or best > score:
                score, point = best, xy
        ok, data = cv2.imencode(".png", region)
        if not ok:
            raise ValueError("无法预览控件区域")
        return dict(png=base64.b64encode(data).decode("ascii"), score=score,
                    threshold=bank.threshold[cue], point=point, corner=(l, top),
                    reference=(x-l, y-top), width=right-x, height=bottom-y)

    def frame(self, path, t, size):
        if not (math.isfinite(t) and t >= 0 and size in ("full", "roi", "small", "tiny", "play")):
            raise ValueError("无效的取帧参数")
        key = (path, round(t, 4), size)
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        image = self.read(path, t)
        if size == "roi":
            image = canonical(image)
        else:
            h, w = image.shape[:2]
            width = min(w, {"full": 1920, "small": 384, "tiny": 160, "play": 960}[size])
            if w > width:
                image = cv2.resize(image, (width, max(1, round(h*width/w))), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 94 if size in ("full", "roi") else 82])
        if not ok:
            raise ValueError("无法生成画面")
        data = jpg.tobytes()
        with self.lock:
            if key not in self.cache:
                self.cache[key] = data
                self.cache_bytes += len(data)
            while self.cache_bytes > 48 * 1024 * 1024 or len(self.cache) > 600:
                self.cache_bytes -= len(self.cache.popitem(last=False)[1])
        return data
