"""Normalized shop strip. Cheap geometry first, templates next, ONNX on misses."""
from __future__ import annotations
import importlib
import re
import sys
from pathlib import Path
from collections import Counter
import cv2
import numpy as np

from .io import field_id

# Rectangles are [left, top, right, bottom], in 1728 x 1080 reference pixels.
# 'shop' covers all six possible card slots. Narrower layouts are flush right.
ROI = {"anchor":[120,810,770,891], "gold":[1536,798,1575,834],
       "free":[1460,675,1615,742], "shop":[378,798,1440,1020]}


def config(roi):
    if set(roi) != set(ROI):
        raise ValueError("Expected four ROI rectangles: " + ", ".join(ROI))
    rows = {}
    for k, bounds in roi.items():
        if not isinstance(bounds, list) or len(bounds)!=4 or any(type(v)!=int for v in bounds):
            raise ValueError(f"Invalid {k} rectangle")
        x,y,r,b = bounds
        w,h = {"anchor":(86,27), "gold":(10,10), "free":(62,30), "shop":(6*24,45)}[k]
        if not (0<=x<=r-w and 0<=y<=b-h and r<=1728 and b<=1080):
            raise ValueError(f"Invalid {k} bounds or rectangle too small")
        rows[k] = bounds[:]
    return rows


def canonical(bgr):
    h,w=bgr.shape[:2]
    if abs(w/h-16/10)<.018:
        return cv2.resize(bgr, (1728,1080))
    if abs(w/h-16/9)<.02:
        return cv2.copyMakeBorder(cv2.resize(bgr,(1728,972)),54,54,0,0,cv2.BORDER_CONSTANT)
    raise ValueError("Choose a 16:9 or 16:10 viewport before scanning")


def crop(frame, box):
    x,y,r,b=box
    return frame[y:b,x:r]


def locate(gray, tmpl, box):
    q=cv2.matchTemplate(crop(gray,box),tmpl,cv2.TM_CCOEFF_NORMED)
    _,s,_,(x,y)=cv2.minMaxLoc(q)
    return box[0]+x,box[1]+y,float(s)


def roman_templates():
    # Printed level glyphs, with no dependency on handwritten video annotations.
    out=[]
    for label in ["I","II","III","IV","V","VI"]:
        mat=np.zeros((16,58),np.uint8)
        x=(58-sum(8 if ch=="I" else 30 for ch in label)-2*(len(label)-1))//2
        for letter in label:
            if letter=="I":
                mat[:,x:x+8]=1
                x+=10
            else:
                for a,b in ((0,6),(22,15)):
                    cv2.fillConvexPoly(mat,np.int32([[x+a,0],[x+a+7,0],[x+b+8,15],[x+b,15]]),1)
                x+=32
        out.append(mat)
    return out


def read_roman(gray, cx, top, templates):
    if cx<37 or cx+37>gray.shape[1] or top+62>gray.shape[0]:
        return None
    crop_=gray[top+26:top+62,cx-37:cx+37]
    ink=(crop_[2:18]<min(133,float(np.median(crop_))*.70)).astype("uint8")
    if ink.sum()<60:
        return None
    scores=[float(cv2.matchTemplate(ink,z,cv2.TM_CCORR_NORMED).max()) for z in templates]
    a,b=sorted(scores)[-2:]
    return scores.index(b)+1 if b>.82 and b-a>.043 else None


def image_delta(a,b):
    return float(cv2.mean(cv2.absdiff(a,b))[0])


class Studio:
    """Explicit opt-in to a trusted existing local reader. No weight download, no DB writes."""
    def __init__(self,root,ocr=True):
        self.root=Path(root).resolve()
        module=self.root/"studio_frame.py"
        if not module.is_file():
            raise FileNotFoundError(module)
        sys.path.insert(0,str(self.root))
        self.sf=importlib.import_module("studio_frame")
        if Path(self.sf.__file__).resolve()!=module:
            raise RuntimeError("Wrong reader module in sys.path")
        self.ocr=ocr
        self.names=self.sf.dictionary()
        with np.load(self.root/"cache/hud/templates.npz",allow_pickle=False) as z:
            self.level,self.free=z["level"],z["free"]
        self.templates=roman_templates()
        self.stats=Counter()
        if ocr:
            for model in ("PaddleCharOCR","PaddleOCR"):
                if self.sf.model(model) is None:
                    raise RuntimeError(f"Missing {model}. Use --templates-only for a reduced scan.")

    def read(self,images,kind="PaddleOCR"):
        if not self.ocr or not images:
            return [("",0.)]*len(images)
        self.stats[kind]+=len(images)
        return self.sf.read_text(images,kind)

    def cards(self, large, small):
        if not small:
            return []
        self.stats["portrait_lookups"]+=len(small)
        guesses=self.sf.match(np.stack(small))
        names=[(s,"template") if s else (None,"unknown") for s in guesses]
        ids=[j for j,g in enumerate(guesses) if not g]
        words=self.read([large[i][165:195,39:168] for i in ids])
        for i,(s,score) in zip(ids,words):
            name=self.sf.canonical_name(s)
            if name in self.names and score>=.87:
                names[i]=(name,"ocr")
        return names

    def identity(self):
        paths=["studio_frame.py","appearance_index.py","purchase_ui.py","cache/hud/templates.npz",
               "data/reuse/ice_badge.npz","data/reuse/confirm_purchase.npz"]
        if self.ocr:
            paths += [f"cache/maa_ocr/{k}/{f}" for k in ("PaddleOCR","PaddleCharOCR")
                      for f in ("keys.txt","inference.onnx")]
        # SQLite files may have live WALs. A revision change invalidates this cache.
        files=[self.root/p for p in paths]+[Path(self.sf.DB),Path(str(self.sf.DB)+"-wal")]
        return field_id([(f.name,f.stat().st_size,f.stat().st_mtime_ns) for f in files if f.exists()])


class Scanner:
    def __init__(self,reader,roi):
        self.r=reader
        self.roi=config(roi)
        self.previous={}
        self.gold=None
        self.badge=None

    def number(self,patch,t):
        small=cv2.resize(cv2.cvtColor(patch,cv2.COLOR_BGR2GRAY),(32,24))
        if self.gold and t-self.gold[0]<.64 and image_delta(small,self.gold[1])<3.1:
            return self.gold[2]
        (s,q),=self.r.read([patch],"PaddleCharOCR")
        n=int(s) if q>=.93 and re.fullmatch(r"\d{1,3}",s,re.ASCII) else None
        self.gold=(t,small,n)
        return n

    def credits(self,hd,gray,t):
        x,y,s=locate(gray,self.r.free,self.roi["free"])
        if s<.6:
            return 0
        if s<.77 or x+94>1728 or y+28>1080:
            return None
        im=hd[y+2:y+28,x+4:x+94]
        mono=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
        if self.badge and t-self.badge[0]<.7 and image_delta(mono,self.badge[1])<3.0:
            return self.badge[2]
        (label,conf),(digits,dconf)=self.r.read([im,im[:,58:]])
        m=re.fullmatch(r"FREE[X×*](\d{1,2})",label.replace(" ","").upper())
        number=re.fullmatch(r"[Xx×*]?(\d{1,2})",digits.strip())
        n=None
        if m and conf>=.77 and (not number or dconf<.65 or number[1]==m[1]):
            n=int(m[1])
        elif not m and s>.9 and number and dconf>.93:
            n=int(number[1])
        self.badge=(t,mono,n)
        return n

    def scan(self,frame,t):
        hd=canonical(frame)
        gray=cv2.cvtColor(hd,cv2.COLOR_BGR2GRAY)
        x,y,q=locate(gray,self.r.level,self.roi["anchor"])
        if q<.82:
            return None
        l,top,right,bottom=self.roi["shop"]
        pitch=(right-l)/6.
        cx=x+self.r.level.shape[1]//2
        count=round((right-cx)/pitch-.39)
        dx=round(cx-(right-pitch*(count+.39)))
        dy=round(y-top-43)
        if count not in (4,5,6) or abs(dx)>13 or abs(dy)>7:
            return None
        dx=0 if abs(dx)<=3 else dx
        dy=0 if abs(dy)<=2 else dy
        if l+dx<0 or right+dx>1728 or top+dy<0 or bottom+dy>1080:
            return None
        level=read_roman(gray,cx,y,self.r.templates)
        gold=self.number(crop(hd,self.roi["gold"]),t)
        free=self.credits(hd,gray,t)
        cards=[]
        pending=[]
        for i in range(count):
            sx=round(right-(count-i)*pitch)+dx
            part=hd[top+dy:bottom+dy,sx:sx+round(.983*pitch)]
            im=cv2.resize(part,(58,74),interpolation=cv2.INTER_AREA)
            if self.r.sf.is_confirmation(im):
                cards.append({"status":"cover"})
                continue
            if im[20:64,5:52].mean()<62:
                self.previous.pop((count,i),None)
                cards.append({"status":"sold"})
                continue
            ice=bool(self.r.sf.frozen_card(im))
            c={"status":"offer","name":None,"kind":None,"frozen":ice,"via":"unknown"}
            cards.append(c)
            desc=cv2.cvtColor(im[13:64,4:54],cv2.COLOR_BGR2GRAY)
            prev=self.previous.get((count,i))
            if prev and t-prev[0]<1.1 and image_delta(desc,prev[1])<6 and (prev[2] or t-prev[0]<.18):
                c.update(name=prev[2],kind=prev[3],via=prev[4])
                self.r.stats["card_cache_hits"]+=1
            else:
                hi=part if part.shape[:2]==(222,174) else cv2.resize(part,(174,222))
                pending.append((i,desc,hi,im))
        for (i,desc,_,_),(s,method) in zip(pending,self.r.cards([v[2] for v in pending],
                                                             [v[3] for v in pending])):
            kind=("item" if self.r.names[s] else "chess") if s else None
            cards[i].update(name=s,kind=kind,via=method)
            self.previous[count,i]=(t,desc,s,kind,method)
        return {"t":round(t,3),"level":level,"gold":gold,"free":free,
                "anchor":round(q,3),"cards":cards}
