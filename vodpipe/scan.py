from __future__ import annotations
import json
import math
import time
from collections import Counter
from pathlib import Path
import cv2
from .vision import Scanner, Studio, ROI, config
from .templates import Library
from .io import field_id, jsonl, records, load, save, valid_id

SCHEMA=2


def video(path):
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    cap=cv2.VideoCapture(str(path),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,2])
    if not cap.isOpened():
        raise ValueError(f"Could not read local video {Path(path).name}")
    return cap


def sample(cap,start,end,hz):
    fps=cap.get(cv2.CAP_PROP_FPS)
    if not (0<hz<=fps+.01 and 0<=start<end<=cap.get(cv2.CAP_PROP_FRAME_COUNT)/fps+.05):
        raise ValueError(f"invalid time window {start}..{end} or sampling rate {hz}")
    first=math.ceil(start*fps-1e-5)
    cap.set(cv2.CAP_PROP_POS_FRAMES,first)
    j=0
    for n in range(first,math.ceil(end*fps-1e-5)):
        if not cap.grab():
            raise ValueError(f"Video ended before frame {n}")
        if n<first+round(j*fps/hz):
            continue
        j+=1
        ok,frame=cap.retrieve()
        if not ok or abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-n-1)>.1:
            raise ValueError(f"Decode failed at frame {n}")
        yield n/fps,frame


def check_jobs(jobs):
    seen=set()
    for w in jobs:
        pair=w["game"],w["round"]
        if not all(type(x)==int and 0<x<1000000 for x in pair) or pair in seen:
            raise ValueError(f"Invalid or duplicate game/round {pair}")
        seen.add(pair)
        valid_id(w["source"])
    if not seen:
        raise ValueError("No matching windows")


def scan(jobs,root,out,hz=10,ocr=True,roi=None,controls=None,settings=None,*,shop_font=None,shop_art=None):
    check_jobs(jobs)
    if settings and not controls:
        raise ValueError("Supply --controls together with --settings")
    bank=Library(controls,settings) if controls else None
    reader=Studio(root,ocr=ocr,shop_font=shop_font,shop_art=shop_art)
    if bank:
        reader.labels=bank.labels
        if any(row["name"] not in reader.names for row in bank.labels.rows.values()):
            raise ValueError("A reviewed card name is not in the local dictionary")
    profile=config(roi if roi is not None else ROI)
    helpers=("vision.py","scan.py","digits.py","templates.py","controls.py","faces.py")
    profile_id=field_id([SCHEMA,reader.identity(),profile,hz,ocr,bank.identity if bank else None,
                         [field_id(load(Path(__file__).parent/f)) for f in helpers]])
    path,cap=None,None
    rows=[]
    start_time=time.perf_counter()
    try:
        for w in jobs:
            f=Path(w["video"]).resolve()
            fstat=f.stat()
            key=field_id([profile_id,w,fstat.st_size,fstat.st_mtime_ns])
            target=Path(out)/"cache"/(key+".jsonl")
            states=target.with_suffix(".states.json")
            faces=target.with_suffix(".faces.json")
            if target.is_file() and states.is_file() and (not bank or faces.is_file()):
                samples=records(target)
                counts=json.loads(load(states))
            else:
                if path!=f:
                    if cap is not None:
                        cap.release()
                    cap=video(f)
                    path=f
                sc=Scanner(reader,profile,bank)
                counts=Counter()
                samples=[]
                for t,im in sample(cap,float(w["start"]),float(w["end"]),hz):
                    row=sc.scan(im,t)
                    counts[sc.state]+=1
                    if row is not None:
                        samples.append(row)
                jsonl(target,samples)
                if bank:
                    save(faces,json.dumps(sc.faces.repeated()))
                save(states,json.dumps(counts))
            print("G%02d R%02d"%(w["game"],w["round"]),len(samples),"shop frames",
                  round(time.perf_counter()-start_time,1),"s",flush=True)
            rows.append(dict(game=w["game"],round=w["round"],source=w["source"],key=key,
                             profile=profile_id,frames=len(samples),hz=hz,views=counts))
    finally:
        if cap is not None:
            cap.release()
    jsonl(Path(out)/"windows.jsonl",rows)
    print(dict(reader.stats),flush=True)
    return rows
