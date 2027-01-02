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
from .digits import read_counter
from .controls import Controls, Reading
from .faces import Unidentified
from .shop_icons import load_shop_icons
from .shop_portraits import load_shop_portraits
from .shop_titles import ShopTitles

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


def viewport(bgr):
    h,w=bgr.shape[:2]
    if abs(w/h-16/10)<.018:
        # A 16:10 file may already have matte bars on all four sides, or fill the frame.
        # Ignore narrow edge watermarks. Recheck each frame so a scene cut can reset it.
        a,b=max(1,h//28),max(1,w//28)
        borders=(bgr[:a:4,::8],bgr[-a::4,::8],bgr[::8,:b:4],bgr[::8,-b::4])
        def active(part):
            values=part.max(axis=2)
            return (values>24).mean()>.45 and (values.std()>15 or values.mean()>64)
        filled=sum(active(part) for part in borders)
        return "full_16x10" if filled>=3 else "inset_16x10"
    if abs(w/h-16/9)<.02:
        return "canvas_16x9"
    raise ValueError("Choose a 16:9 or 16:10 viewport before scanning")


def canonical(bgr, layout=None):
    layout = layout or viewport(bgr)
    if layout == "inset_16x10":
        return cv2.resize(bgr,(1728,1080))
    if layout not in ("canvas_16x9", "full_16x10"):
        raise ValueError("Unknown viewport")
    pad=86 if layout == "full_16x10" else 0
    return cv2.copyMakeBorder(cv2.resize(bgr,(1728-2*pad,972)),54,54,pad,pad,cv2.BORDER_CONSTANT)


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
    item_cards = None
    skin_cards = None
    title_cards = None

    def __init__(self,root,ocr=True,*,shop_font=None,shop_art=None):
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
        if shop_art:
            from .shop_static import load_art
            self.item_cards,self.skin_cards=load_art(shop_art,self.names)
        else:
            self.item_cards=load_shop_icons(self.root, self.names)
            self.skin_cards=load_shop_portraits(self.root, self.names)
        self.title_cards=ShopTitles(shop_font, self.names) if shop_font else None
        with np.load(self.root/"cache/hud/templates.npz",allow_pickle=False) as z:
            self.level,self.free=z["level"],z["free"]
        self.templates=roman_templates()
        self.stats=Counter()
        self.labels=None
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
        if self.labels and self.labels.rows:
            for i,guess in enumerate(guesses):
                if not guess:
                    found=self.labels.lookup(small[i])
                    if found:
                        names[i]=(found,"reviewed_template")
                        self.stats["reviewed_card_hits"]+=1
        for bank, method in ((self.item_cards, "item_template"), (self.skin_cards, "skin_template"),
                             (self.title_cards, "title_template")):
            if bank:
                for i, (name, _) in enumerate(names):
                    if not name and (found := bank.lookup(large[i])):
                        names[i]=(found, method)
                        self.stats[method+"_hits"]+=1
        if not self.ocr:
            return names
        ids=[j for j,(name,_) in enumerate(names) if not name]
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
        signatures=[(f.name,f.stat().st_size,f.stat().st_mtime_ns) for f in files if f.exists()]
        if self.item_cards:
            signatures.append(("item_template", self.item_cards.identity))
        if self.skin_cards:
            signatures.append(("skin_template", self.skin_cards.identity))
        if self.title_cards:
            signatures.append(("title_template", self.title_cards.identity))
        return field_id(signatures)


class Scanner:
    def __init__(self,reader,roi,bank=None):
        self.r=reader
        self.roi=config(roi)
        self.controls=Controls(bank,self.roi) if bank else None
        self.faces=Unidentified()
        self.state="no_shop"
        self.previous={}
        self.gold=None
        self.badge=None
        self.segment=0
        self.layout=None
        self.closed=False

    def separate(self):
        if not self.closed:
            self.segment+=1
        self.closed=True
        self.previous.clear()
        self.gold=self.badge=None

    def number(self,patch,t):
        small=cv2.resize(cv2.cvtColor(patch,cv2.COLOR_BGR2GRAY),(32,24))
        if self.gold and t-self.gold[0]<.64 and image_delta(small,self.gold[1])<3.1:
            return self.gold[2]
        n=read_counter(patch)
        if n is None and self.r.ocr:
            (s,q),=self.r.read([patch],"PaddleCharOCR")
            n=int(s) if q>=.93 and re.fullmatch(r"\d{1,3}",s,re.ASCII) else None
        elif n is not None:
            self.r.stats["gold_template"]+=1
        self.gold=(t,small,n)
        return n

    def credits(self,hd,gray,t):
        x,y,s=locate(gray,self.r.free,self.roi["free"])
        if s<.6:
            # Absence of FREE can also mean a popup, pointer or a cropped HUD.
            # Check the ordinary cost badge, including its grey disabled state.
            l,top,r,b=self.roi["free"]
            cx=round(l+(r-l)*89/155)
            cy=round(top+(b-top)*36/67)
            price=hd[cy-12:cy+12,cx-13:cx+13]
            if read_counter(price)==1 or read_counter(price,free=True)==1:
                return 0
            return None
        if s<.77 or x+94>1728 or y+28>1080:
            return None
        if self.controls and self.controls.bank.has("free") and not self.controls.bank.hit(gray,"free"):
            return None
        im=hd[y+2:y+28,x+4:x+94]
        mono=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
        if self.badge and t-self.badge[0]<.7 and image_delta(mono,self.badge[1])<3.0:
            return self.badge[2]
        if self.controls and self.controls.has_alphabet:
            value=self.controls.free_count(gray,x,y)
        else:
            value=read_counter(hd[y:y+30,x+58:x+97],free=True) if x+97<=1728 else None
        if value is not None:
            self.r.stats["free_template"]+=1
            self.badge=(t,mono,value)
            return value
        if not self.r.ocr:
            return None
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
        self.state="no_shop"
        layout=viewport(frame)
        if self.layout is not None and self.layout!=layout:
            self.separate()
        self.layout=layout
        hd=canonical(frame,layout)
        gray=cv2.cvtColor(hd,cv2.COLOR_BGR2GRAY)
        # The shop anchor is often absent during battle. Cut the comparison *before*
        # that fast rejection. Short prompts and drags still keep their before/after views.
        if self.controls and self.controls.bank.hit(gray,"battle"):
            self.separate()
            self.state="battle"
            return None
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
        ui=self.controls.inspect(hd,gray,cx,y,count,dx,dy) if self.controls else Reading()
        self.state=ui.state
        if self.state not in ("shop","confirm","full"):
            if self.state in ("battle","bounty","waiting"):
                self.separate()
            return None
        self.closed=False
        level=ui.tier or read_roman(gray,cx,y,self.r.templates)
        if level and (4,5,5,6,6,6)[level-1]!=count:
            level=None
        gold=self.number(crop(hd,self.roi["gold"]),t)
        free=self.credits(hd,gray,t)
        cards=[]
        pending=[]
        crops={}
        for i in range(count):
            sx=round(right-(count-i)*pitch)+dx
            part=hd[top+dy:bottom+dy,sx:sx+round(.983*pitch)]
            im=cv2.resize(part,(58,74),interpolation=cv2.INTER_AREA)
            if i in ui.covers or self.r.sf.is_confirmation(im):
                self.state="confirm"
                cards.append({"status":"cover"})
                continue
            dark=im[20:64,5:52].mean()
            def cue(key):
                return self.controls and self.controls.slot(gray,key,i,count,dx,dy)
            if dark<62 or (dark<96 and cue("empty")):
                self.previous.pop((count,i),None)
                cards.append({"status":"sold"})
                continue
            ice=bool(self.r.sf.frozen_card(im) or (ui.frozen is None and cue("ice")))
            c={"status":"offer","name":None,"kind":None,"frozen":ice,"via":"unknown"}
            cards.append(c)
            crops[i]=im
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
        if self.controls and self.state in ("shop","full"):
            for i,im in crops.items():
                if cards[i]["name"] is None:
                    face=self.faces.observe(im,round(t,3),i)
                    if face:
                        cards[i]["face"]=face
        empty_strip=(self.controls is not None and len(self.controls.stable)>=2 and
                     all(c["status"]=="sold" for c in cards) and self.controls.bank.has("empty") and
                     all(self.controls.slot(gray,"empty",i,count,dx,dy) for i in range(count)))
        return {"t":round(t,3),"level":level,"gold":gold,"free":free,
                "view":self.state,"viewport":layout,"segment":self.segment,
                "button_frozen":ui.frozen,"capacity":ui.capacity,
                "empty_strip":empty_strip,"anchor":round(q,3),"cards":cards}
