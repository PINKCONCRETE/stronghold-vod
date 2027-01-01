"""Synthetic controls, counters and shop changes. No recordings, studio or models."""

import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import cv2
import numpy as np

from vodpipe.controls import Controls
from vodpipe.digits import read_counter
from vodpipe.faces import Labels, Unidentified, card_key, encode_card, unresolved
from vodpipe.io import jsonl, save
from vodpipe.rules import detect
from vodpipe.scan import scan
from vodpipe.templates import Library, SCHEMA, FREE_LARGE, FREE_SMALL
from vodpipe.vision import ROI, Scanner, Studio, canonical, roman_templates, viewport


def pair(t, offers="ABCD", gold=6, free=2, kind="chess", **fields):
    """Two stable samples. Lowercase denotes an anonymous appearance."""
    def card(c):
        if c == "#":
            return dict(status="sold")
        if c.islower():
            return dict(status="offer", name=None, face="anon_" + c)
        return dict(status="offer", name=c, kind=kind)

    return [dict(t=t+dt, anchor=.99, level=1, gold=gold, free=free,
                 cards=[card(c) for c in offers], **fields) for dt in (0, .1)]


def events(rows):
    return detect(rows, dict(game=1, round=1, source="synthetic"))


class RefreshEvidence(unittest.TestCase):
    def test_single_replacement_needs_a_stable_payment(self):
        for gold, free, payment in ((5, 2, "paid"), (6, 1, "free")):
            with self.subTest(payment=payment):
                self.assertEqual(events(pair(0) + pair(.3, gold=gold, free=free)), [])
                event, = events(pair(0) + pair(.3, "ABXD", gold, free))
                self.assertEqual((event["action"], event["payment"]), ("refresh", payment))
                proof = event["proof"]["trigger"]
                self.assertEqual(proof["changed_slots"], [2])
                self.assertEqual((proof["gold_delta"], proof["free_delta"]), (gold-6, free-2))
                self.assertTrue(proof["matched"])
        for gold in (4, 6, 7, None):
            self.assertEqual(events(pair(0) + pair(.3, "ABXD", gold)), [])
        flicker = pair(.3, "ABXD", 5)
        flicker[1]["gold"] = None
        self.assertEqual(events(pair(0) + flicker), [])

    def test_conflicts_and_interruptions_require_review(self):
        for after, flag in ((pair(.3, "EFGH", 5, 1), "payment_conflict"),
                            (pair(.3, "EFGH", 3, 1), "payment_conflict"),
                            (pair(.3, "EFGH", 5, 0), "payment_conflict"),
                            (pair(3, "EFGH", 5), "interrupted_view"),
                            (pair(.3, "EF#H", 5), "multi_change")):
            with self.subTest(flag=flag):
                event, = events(pair(0) + after)
                self.assertEqual((event["action"], event["payment"]), ("refresh", "unknown"))
                self.assertIn(flag, event["flags"])
                self.assertFalse(event["proof"]["trigger"]["matched"])
        self.assertEqual(events(pair(0) + pair(3, "ABCX", 5)), [])

    def test_granting_a_credit_is_not_a_second_debit(self):
        event, = events(pair(0,free=0) + pair(.3,"EFGH",gold=5,free=1))
        self.assertEqual(event["payment"], "paid")
        self.assertNotIn("payment_conflict",event["flags"])

    def test_purchase_limits_depend_on_card_type(self):
        for limit,buy_kind in (("equipment_full","chess"),("roster_full","item"),
                               ("reserve_full",None),("unknown",None)):
            for kind in ("item","chess"):
                with self.subTest(limit=limit,kind=kind):
                    before=pair(0,view="full",capacity=limit,kind=kind)
                    event,=events(before+pair(.4,"#BCD",4))
                    self.assertEqual(event["action"],"buy" if buy_kind==kind else "uncertain")
                    self.assertEqual(event["capacity"],limit)
                    self.assertIn("capacity_warning",event["flags"])

    def test_never_compare_across_contexts(self):
        for field, a, b in (("viewport", "canvas_16x9", "full_16x10"),
                            ("perspective", "self", "ally"), ("segment", 1, 2)):
            with self.subTest(field=field):
                self.assertEqual(events(pair(0, **{field: a}) + pair(.3, "EFGH", 5, **{field: b})), [])
        self.assertEqual(events(pair(0) + pair(.2, perspective="ally") + pair(.4, "EFGH", 5)), [])
        self.assertEqual(events(pair(0) + pair(.3, "EFGHI", 5)), [])

    def test_anonymous_faces_are_evidence_only(self):
        before = pair(0, "abcd", button_frozen=True)
        event, = events(before + pair(.3, "abxy", 5, button_frozen=False))
        self.assertEqual((event["action"], event["payment"]), ("refresh", "paid"))
        self.assertEqual(event["shop"] + event["next_shop"], [None] * 8)
        self.assertNotIn("anon_", json.dumps(event))
        self.assertEqual(events(pair(0, "abcd") + pair(.3, "ABCD", 5)), [])
        buy, = events(pair(0, "abcd") + pair(.3, "a#cd", 4))
        self.assertIsNone(buy["name"])
        self.assertIn("unreadable_card", buy["flags"])

    def test_capacity_and_freeze_button(self):
        full = pair(0, view="full")
        refresh, = events(full + pair(.3, "EFGH", 5, view="full"))
        self.assertEqual(refresh["payment"], "paid")
        for kind, action in (("item", "buy"), ("chess", "uncertain")):
            event, = events(pair(0, kind=kind, view="full") + pair(.3, "#BCD", 4, view="full"))
            self.assertEqual(event["action"], action)
            self.assertIn("capacity_warning", event["flags"])
        toggles = events(pair(0, button_frozen=False) + pair(.3, button_frozen=True)
                         + pair(.6, button_frozen=False))
        self.assertEqual([e["action"] for e in toggles], ["freeze", "unfreeze"])
        self.assertTrue(all(e["proof"]["trigger"]["button"] for e in toggles))


def noise(seed, shape=(12, 16)):
    return np.random.default_rng(seed).integers(0, 256, shape, dtype=np.uint8)


def png(image):
    return cv2.imencode(".png", image)[1].tobytes()


def variant(image, enabled=True):
    return dict(png=base64.b64encode(png(image)).decode(), enabled=enabled)


class SyntheticStudio(Studio):
    """A template-only adapter with no optional OCR methods."""
    def __init__(self):
        self.ocr, self.labels, self.stats = False, None, Counter()
        self.level, self.free = noise(10, (27, 86)), noise(11, (30, 62))
        self.templates = roman_templates()
        self.sf = SimpleNamespace(match=lambda images: [None] * len(images),
                                  is_confirmation=lambda im: False, frozen_card=lambda im: False)


class ControlBank(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "bank"
        self.path.mkdir()
        self.rows = []

    def add(self, key, x=20, y=20, shape=(12,16)):
        image = noise(len(self.rows),shape)
        h,w=shape
        data = png(image)
        file = self.path / f"{len(self.rows)}.png"
        file.write_bytes(data)
        meta = dict(file=file.name, sha256=hashlib.sha256(data).hexdigest(),
                    xyxy=[x, y, x+w, y+h], search_xyxy=[x-4, y-4, x+w+4, y+h+4])
        self.rows.append(dict(id=key, canonical=meta))
        return image

    def load(self, settings=None):
        save(self.path / "manifest.json", json.dumps(dict(templates=self.rows)))
        if settings is None:
            return Library(self.path)
        override = self.path / "settings.json"
        save(override, json.dumps(settings))
        return Library(self.path, override)

    def test_variants_switches_and_cache_identity(self):
        first, second, third = self.add("refresh"), self.add("refresh"), noise(3)
        bank = self.load()
        frame = np.zeros((50, 50), np.uint8)
        def hit(lib, image):
            frame[21:33, 22:38] = image
            return lib.hit(frame, "refresh")

        self.assertTrue(hit(bank, first) and hit(bank, second))
        self.assertFalse(hit(bank, third))
        extra = variant(third)
        cue = dict(threshold=.96, disabled=[self.rows[0]["canonical"]["sha256"]], extra=[extra])
        settings = dict(schema=SCHEMA, bank=bank.digest, cues={"refresh": cue})
        changed = self.load(settings)
        self.assertEqual(changed.digest, bank.digest)
        self.assertNotEqual(changed.identity, bank.identity)
        self.assertEqual(changed.threshold["refresh"], .96)
        self.assertEqual([hit(changed, im) for im in (first, second, third)], [False, True, True])
        extra["enabled"] = False
        cue["disabled"].append(self.rows[1]["canonical"]["sha256"])
        disabled = self.load(settings)
        self.assertFalse(disabled.has("refresh"))
        self.assertFalse(hit(disabled, third))
        self.assertEqual(self.load().identity, bank.identity)

    def test_invalid_settings_and_manifest(self):
        image = self.add("refresh")
        base = dict(schema=SCHEMA, bank=self.load().digest, cues={})
        for bad in (dict(schema="old"), dict(bank="foreign"), dict(cues={"missing": {}}),
                    dict(reviews={"x": "invalid"})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.load({**base, **bad})
        for cue in (dict(threshold=.49), dict(threshold=True), dict(disabled=["unknown"]),
                    dict(extra=[variant(image)]), dict(extra=[variant(noise(2, (8, 8)))]),
                    dict(extra=[variant(noise(2), enabled=1)])):
            with self.subTest(fields=list(cue)), self.assertRaises(ValueError):
                self.load({**base, "cues": {"refresh": cue}})
        original = self.rows[0]["canonical"]
        for bad in (dict(sha256="wrong"), dict(file="../outside.png"),
                    dict(search_xyxy=[20, 20, 22, 22]), dict(xyxy=[-1, 0, 10, 10])):
            self.rows[0]["canonical"] = {**original, **bad}
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.load()
        with self.assertRaises(ValueError):
            scan([dict(game=1, round=1, source="synthetic")], None, None, settings="unused")

    def test_moving_slot_and_overlays(self):
        confirm = self.add("confirm", 408, 830)
        free = self.add("zero_cost", 410, 900)
        full, detail = self.add("reserve_full"), self.add("range", 60)
        controls = Controls(self.load(), ROI)
        gray = np.zeros((1080, 1728), np.uint8)
        def inspect():
            return controls.inspect(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), gray, 663, 841, 4, 0, 0)

        gray[20:32, 20:36] = full
        self.assertEqual(inspect().state, "full")
        gray[20:32, 60:76] = detail
        self.assertEqual(inspect().state, "detail")
        # Second slot in a right-aligned four-card shop matches column four of six.
        gray[830:842, 939:955] = confirm
        reading = inspect()
        self.assertEqual((reading.state, reading.covers), ("confirm", (1,)))
        gray[900:912, 764:780] = gray[900:912, 941:957] = free
        self.assertEqual(inspect().state, "reward")
        gray[900:912, 764:780] = gray[900:912, 941:957] = 0
        gray[935:947, 764:780] = gray[935:947, 941:957] = free
        self.assertEqual(inspect().state, "reward")

    def test_reward_row_follows_two_consistent_prices_only(self):
        zero = self.add("zero_cost", 410, 801)
        controls = Controls(self.load(), ROI)
        gray = np.zeros((1080, 1728), np.uint8)
        self.assertIsNone(controls.reward_offset(gray))
        gray[835:847, 941:957] = zero
        self.assertIsNone(controls.reward_offset(gray))
        gray[835:847, 1118:1134] = zero
        self.assertEqual(controls.reward_offset(gray), (0, 34))
        gray[801:813, 1295:1311] = zero
        self.assertEqual(controls.reward_offset(gray), (0, 0))
        gray.fill(0)
        gray[801:813, 941:957] = gray[801:813, 1118:1134] = zero
        self.assertEqual(controls.reward_offset(gray), (0, 0))
        for dx in (13, -18):
            with self.subTest(dx=dx):
                gray.fill(0)
                for left in (941, 1118, 1295):
                    gray[816:828, left+dx:left+dx+16] = zero
                self.assertEqual(controls.reward_offset(gray), (dx, 15))

    def test_free_credit_fonts_and_missing_price(self):
        large = [self.add(key,shape=(19,13)) for key in FREE_LARGE]
        small = [self.add(key,shape=(15,9)) for key in FREE_SMALL]
        bank = self.load()
        sc = Scanner(SyntheticStudio(), ROI, bank)
        gray = np.zeros((1080,1728),np.uint8)
        def check(t):
            return sc.credits(cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR),gray,t)
        self.assertIsNone(check(0))
        # The true FREE anchor is the synthetic reader's 62 x 30 sample.
        x,y = 1499,696
        gray[y:y+30,x:x+62] = sc.r.free
        self.assertIsNone(check(1))
        for d,img in enumerate(large,1):
            gray[y+6:y+25,x+75:x+88] = img
            self.assertEqual(check(1+d),d)
        gray[:,x+62:] = 0
        for n in (10,14,21,29,33,54,99):
            gray[y+8:y+23,x+71:x+80] = small[n//10]
            gray[y+8:y+23,x+80:x+89] = small[n%10]
            self.assertEqual(check(20+n),n)
        gray[y+8:y+23,x+80:x+89] = 0
        self.assertIsNone(check(140))
        gray.fill(0)
        cv2.putText(gray,"1",(1541,718),cv2.FONT_HERSHEY_SIMPLEX,.64,230,2)
        self.assertEqual(check(141),0)

    def test_conflicting_limit_icons_do_not_depend_on_dictionary_order(self):
        roster = self.add("roster_full")
        equipment = self.add("equipment_full",60)
        controls=Controls(self.load(), ROI)
        gray=np.zeros((1080,1728),np.uint8)
        def read():
            return controls.inspect(cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR),gray,663,841,4,0,0)
        gray[20:32,60:76]=equipment
        self.assertEqual(read().capacity,"equipment_full")
        gray[20:32,20:36]=roster
        self.assertEqual(read().capacity,"unknown")

    def test_last_card_sale_and_segment_boundaries(self):
        reader = SyntheticStudio()
        gray = np.zeros((1080, 1728), np.uint8)
        gray[841:868, 620:706] = reader.level
        gray[20:32, 20:36] = self.add("rest")
        gray[20:32, 60:76] = self.add("collapse", 60)
        empty = self.add("empty", 408, 830)
        battle = np.zeros_like(gray)
        battle[20:32, 100:116] = self.add("battle", 100)
        scanner = Scanner(reader, ROI, self.load())

        def sample(image, t):
            return scanner.scan(cv2.cvtColor(image, cv2.COLOR_GRAY2BGR), t)

        for i in range(4):
            x = 762 + i*177
            gray[830:842, x:x+16] = empty
        shop = gray.copy()
        shop[798:1020, 732:906] = noise(20, (222, 174))
        before = [sample(shop, t) for t in (0, .1)]
        self.assertTrue(before[0]["cards"][0]["face"])
        dark = gray.copy()
        dark[830:842, 762:778] = 0
        self.assertEqual(events(before + [sample(dark, t) for t in (.2, .3)]), [])
        buy, = events(before + [sample(gray, t) for t in (.4, .5)])
        self.assertEqual((buy["action"], buy["slot"], buy["name"]), ("buy", 0, None))
        self.assertIsNone(sample(battle, .6))  # No LEVEL anchor during combat.
        after = [sample(shop, t) for t in (.7, .8)]
        self.assertNotEqual(after[0]["segment"], before[0]["segment"])
        self.assertIsNone(sample(np.zeros((90, 160), np.uint8), .9))
        self.assertNotEqual(sample(shop, 1)["segment"], after[0]["segment"])


class Pixels(unittest.TestCase):
    def test_counter_glyphs_and_invalid_crops(self):
        def render(text, free=False):
            image = np.zeros((30 if free else 36, 39, 3), np.uint8)
            color = (255, 255, 255) if free else (0, 190, 255)
            font = cv2.FONT_HERSHEY_SIMPLEX
            (w, h), _ = cv2.getTextSize(text, font, .75, 2)
            cv2.putText(image, text, ((39-w)//2, (len(image)+h)//2), font, .75, color, 2)
            return image

        for n in (0, 1, 12, 34, 58):
            with self.subTest(n=n):
                self.assertEqual(read_counter(render(str(n))), n)
                self.assertEqual(read_counter(render(str(n), True), free=True), n or None)
        self.assertIsNone(read_counter(render("02")))
        self.assertIsNone(read_counter(render("5"), free=True))
        self.assertIsNone(read_counter(np.full((36, 39, 3), 220, np.uint8)))

    def test_full_inset_and_wide_viewports(self):
        full = np.full((100, 160, 3), 180, np.uint8)
        wide = full[:90]
        inset = canonical(full)
        self.assertEqual([viewport(f) for f in (full, wide, inset)],
                         ["full_16x10", "canvas_16x9", "inset_16x10"])
        self.assertTrue(np.array_equal(canonical(inset), inset))
        self.assertEqual(cv2.boundingRect(inset[:, :, 0]), (86, 54, 1556, 972))
        self.assertEqual(cv2.boundingRect(canonical(wide)[:, :, 0]), (0, 54, 1728, 972))
        with self.assertRaises(ValueError):
            viewport(full[:, :120])


class MissingCards(unittest.TestCase):
    def test_repeated_crops_merge_across_windows(self):
        image = noise(1, (74, 58, 3))
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            windows = [dict(game=1, round=i, key=f"w{i}") for i in (1, 2)]
            jsonl(folder / "windows.jsonl", windows)
            for w in windows:
                seen = Unidentified()
                self.assertIsNone(seen.observe(np.full_like(image, 140), 0, 1))
                seen.observe(noise(2, image.shape), .1, 0)  # one-off
                image[:4] = w["round"]  # frame border does not affect identity
                seen.observe(image, .3, 2)
                seen.observe(image, .4, 1)
                save(folder / "cache" / (w["key"] + ".faces.json"), json.dumps(seen.repeated()))
            row, = unresolved(folder)
            self.assertEqual((row["count"], row["round"], row["t"], row["slot"]), (4, 1, .3, 2))
            self.assertNotIn("name", row)

    def test_labels_only_supplement_misses_and_reject_ambiguity(self):
        image = noise(4, (74, 58, 3))
        row = dict(id=card_key(image), png=encode_card(image), name="B")
        labels = Labels([row])
        image[:4] = 0
        self.assertEqual(labels.lookup(image), "B")
        self.assertIsNone(labels.lookup(noise(3, image.shape)))
        conflict = dict(id=card_key(image), png=encode_card(image), name="C")
        self.assertIsNone(Labels([row, conflict]).lookup(image))
        for rows in ([row, row], [{**row, "id": "wrong"}], [{**row, "name": " "}]):
            with self.assertRaises(ValueError):
                Labels(rows)
        studio = SyntheticStudio()
        studio.labels = labels
        studio.sf.match = lambda images: ["A", None]
        self.assertEqual(studio.cards([image, image], [image, image]),
                         [("A", "template"), ("B", "reviewed_template")])
