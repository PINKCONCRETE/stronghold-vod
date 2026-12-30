"""Render local labels on demand. No private video crops or system fonts are packaged."""
from __future__ import annotations

import json

import cv2
import numpy as np

from .io import field_id, load
from .prep_scan import digest


class Titles:
    """A closed vocabulary for the fixed 720p detail header, including distractors."""

    def __init__(self, chess, font, tokens=None):
        try:
            from PIL import ImageFont
        except ImportError as e:
            raise ValueError("Install the 'labels' extra to render --panel-font") from e
        cards = json.loads(load(chess))
        names = {v["name"] for v in cards.values() if v.get("name")}
        self.owners = {}
        if tokens:
            for token in json.loads(load(tokens)).values():
                title = token.get("name")
                if not title:
                    continue
                names.add(title)
                if token.get("placeable") is not True or token.get("kind") != "summon":
                    continue
                for key in token.get("owners", []):
                    owner = cards.get(key)
                    if owner and owner.get("name") and owner["name"] != title:
                        self.owners.setdefault(title, set()).add(owner["name"])
            if not self.owners:
                raise ValueError("No deployable summons with matching owners in --chess and --tokens")
        face = ImageFont.truetype(str(font), 72)
        self.patterns = {}
        for name in sorted(names):
            if 1 <= face.getlength(name)/72 <= 10:
                self.patterns[name] = render(name, face)
        if len(self.patterns) < 2:
            raise ValueError("Need competing title templates in --chess")
        self.tag = field_id([digest(__file__), digest(font), digest(chess), digest(tokens) if tokens else None])

    def read(self, image):
        return label(cv2.cvtColor(image[215:240, 75:268], cv2.COLOR_BGR2GRAY), self.patterns)


def render(name, face):
    from PIL import Image, ImageDraw
    width = round(face.getlength(name))
    image = Image.new("L", (width, face.getbbox(name, anchor="lt")[-1]+8))
    ImageDraw.Draw(image).text((0, 4), name, fill=255, font=face, anchor="lt")
    # Fractional character pitch accumulates across long names.
    strips = [np.asarray(image)]
    if name.count("·") == 1 and face.getlength("·") > 48:
        # UI punctuation may be half-width even in a full-width CJK font.
        mid = round(face.getlength(name.partition("·")[0])+face.getlength("·")/2)
        trim = round((face.getlength("·")-42)/2)
        strips.append(np.hstack((strips[0][:, :mid-21-trim], strips[0][:, mid-21:mid+21],
                                 strips[0][:, mid+21+trim:])))
    return [cv2.GaussianBlur(cv2.resize(img, (w, 19), interpolation=cv2.INTER_AREA), (3, 3), .6)
            for img in strips for w in sorted({round(p*img.shape[1]/72) for p in (17.35, 17.55)})]


def label(gray, patterns):
    """Anchor the left edge, so a short name cannot match a convenient suffix."""
    scores = []
    for name, versions in patterns.items():
        score = max(float(cv2.matchTemplate(gray[:, :p.shape[1]+6], p, cv2.TM_CCOEFF_NORMED).max())
                    for p in versions)
        scores.append((score, name))
    (peak, name), (runner, other) = sorted(scores, reverse=True)[:2]
    return dict(name=name, score=round(peak, 3), margin=round(peak-runner, 3), other=other)
