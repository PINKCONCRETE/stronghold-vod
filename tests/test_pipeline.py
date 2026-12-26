import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from vodpipe.io import field_id,jsonl,records
from vodpipe.rules import detect
from vodpipe.export import checked_rows, export
from vodpipe.vision import ROI,config,canonical,read_roman,roman_templates
import numpy as np

def row(t,cards="ABCD",lv=1,g=6,free=0,frozen=False):
    return dict(t=t,level=lv,gold=g,free=free,anchor=.98,cards=[
        dict(status="sold") if c=="#" else dict(status="cover") if c=="!" else
        dict(status="offer",name=c if c!="?" else None,kind="chess",via="template",frozen=frozen)
        for c in cards])


def block(at,cards="ABCD",**kw):
    return [row(at,cards,**kw),row(at+.1,cards,**kw)]


def infer(rs):
    return detect(rs,{"game":4,"round":2,"source":"sample_a"})


class TemporalRules(unittest.TestCase):
    def test_only_confirmed_disappearance(self):
        self.assertEqual(infer(block(0)+block(.3,"AB!D")+block(.6)),[])
        self.assertEqual(infer(block(0)+[row(.3,"AB#D")]+block(.6)),[])
        event,=infer(block(0)+block(.3,"AB!D")+block(.6,"AB#D",g=4))
        self.assertEqual((event["name"],event["slot"],event["proof"]["confirm_frames"]),("C",2,2))
        self.assertEqual(event["status"],"candidate")

    def test_shop_expands(self):
        e=infer(block(0)+block(.5,"#ABCD",lv=2,g=0))
        self.assertEqual([x["action"] for x in e],["upgrade"])

    def test_level_change_not_cost(self):
        self.assertEqual(infer(block(0)+block(.4,g=0)+block(.8,g=3)),[])
        self.assertEqual(infer(block(0)+block(.4,lv=3))[0]["action"],"uncertain")

    def test_both_refresh_types(self):
        for gold,free,expected in [(5,1,"paid"),(6,0,"free"),(6,1,"unknown")]:
            e,=infer(block(0,free=1)+block(.4,"EFGH",g=gold,free=free))
            self.assertEqual((e["action"],e["payment"]),("refresh",expected))
            self.assertEqual("unknown_payment" in e["flags"],expected=="unknown")

    def test_ice_and_auxiliary_income(self):
        es=infer(block(0)+block(.3,frozen=True)+block(.8,g=8)+block(1.25,g=9))
        self.assertEqual([e["action"] for e in es],["freeze","unfreeze"])

    def test_choice_interrupt(self):
        es=infer(block(0,"ABCDEG")+block(.25,"ABCDE!")+block(.55,"###XYZ")+
                 block(1.5,"###PQR")+block(4,"ABCDE#",g=4))
        self.assertEqual(len(es),1)
        self.assertEqual(es[0]["name"],"G")
        self.assertIn("interrupted_view",es[0]["flags"])

    def test_ambiguity_not_training(self):
        e=infer(block(0)+block(1,"A##D",g=2))
        self.assertTrue(all("order_unknown" in z["flags"] for z in e))
        self.assertEqual(list(checked_rows(e,{"digest":field_id(e),"changes":{}},{})),[])
        with self.assertRaises(ValueError):
            infer([row(0),row(0)])

    def test_empty_segment(self):
        self.assertEqual(infer([]),[])


class Layout(unittest.TestCase):
    def test_rectangles(self):
        with self.assertRaises(ValueError):
            config({**ROI,"shop":[20,80,8,50]})
        with self.assertRaises(ValueError):
            config({**ROI,"free":[900,82,1742,126]})
        for h in (720,800):
            self.assertEqual(canonical(np.zeros((h,1280,3),np.uint8)).shape,(1080,1728,3))

    def test_roman_glyphs(self):
        templates=roman_templates()
        for i,ref in enumerate(templates):
            gray=np.full((128,220),225,dtype=np.uint8)
            gray[48:64,81:139][ref>0]=0
            self.assertEqual(read_roman(gray,110,20,templates),i+1)


class ReviewIsolation(unittest.TestCase):
    def test_only_kept_minimal_fields(self):
        es=infer(block(0)+block(.5,"AB#D",g=4))
        r={"digest":field_id(es),"changes":{es[0]["id"]:{"choice":"keep","action":"buy","slot":1,"name":"示例装备"}}}
        x,=checked_rows(es,r,{"sample_a":1})
        self.assertTrue(x["reviewed"])
        self.assertEqual(x["name"],"示例装备")
        self.assertNotIn("sample_a",json.dumps(x))
        self.assertNotIn("t_s",x)
        for bad in ({"digest":"old","changes":{}},{"digest":field_id(es),"changes":{"missing":{"choice":"keep"}}}):
            with self.assertRaises(ValueError):
                list(checked_rows(es,bad,{}))
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            jsonl(p/"candidates.jsonl",es)
            (p/"review.json").write_text(json.dumps(r),"utf8")
            dest=p/"confirmed.jsonl"
            self.assertEqual(export(p,p/"review.json",dest),1)
            with self.assertRaises(ValueError):
                export(p,p/"review.json",dest)
            self.assertEqual(records(dest)[0]["slot"],1)

    def test_invalid_data_refused(self):
        es=infer(block(0)+block(1,"#BCD"))
        for slot,name in [(4,"A"),(-1,"B"),(True,"AA"),(0,""),(0,"invalid/card")]:
            review={"digest":field_id(es),"changes":{es[0]["id"]:{"choice":"keep","action":"buy","slot":slot,"name":name}}}
            with self.assertRaises(ValueError):
                list(checked_rows(es,review,{"sample_a":0}))

if __name__=="__main__":
    unittest.main()
