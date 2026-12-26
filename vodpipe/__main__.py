"""Run from the repo, e.g. python -m vodpipe --help."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .io import load, catalog, records, jsonl, save


def main():
    p=argparse.ArgumentParser(prog="vodpipe",description="录播分区识别与动作校对")
    s=p.add_subparsers(dest="op",required=True)
    def command(name,description,*fields):
        d=s.add_parser(name,help=description,description=description)
        if "root" in fields:
            d.add_argument("--studio",type=Path,default=Path("../ash-vod"),help="可信任的本地 ash-vod 目录")
        if "jobs" in fields:
            d.add_argument("--jobs",type=Path,default=Path("local/reprise.jsonl"))
        if "out" in fields:
            d.add_argument("--out",type=Path,default=Path("local/g04"))
        if "game" in fields:
            d.add_argument("--game",type=int,required=True)
        if "roi" in fields:
            d.add_argument("--roi",type=Path,help="校准页保存的 JSON 布局")
        return d
    command("catalog","创建本地复奏整备片段清单","root","jobs")
    cal=command("calibrate","生成本地可调 ROI 页面","jobs","game","roi")
    cal.add_argument("--round",type=int,default=1)
    cal.add_argument("--time",type=float,help="原片绝对秒数")
    cal.add_argument("--page",type=Path,default=Path("local/roi.html"))
    scan=command("scan","按清单批量识别，复用已有的逐回合缓存","root","jobs","out","roi")
    scope=scan.add_mutually_exclusive_group(required=True)
    scope.add_argument("--game",type=int)
    scope.add_argument("--all",action="store_true")
    scan.add_argument("--rounds",default="1",help="例如 1-8，或 1,3,5，或 all")
    scan.add_argument("--hz",type=float,default=10.)
    scan.add_argument("--templates-only",action="store_true")
    command("infer","从逐帧缓存重算动作候选","out")
    command("audit","和工作台已有人工动作只读比对","game","jobs","root","out")
    command("review","生成本地动作校对页面","out","jobs","roi")
    exp=command("export","仅导出已人工确认的动作","out")
    exp.add_argument("--review",type=Path,required=True)
    exp.add_argument("--file",type=Path,required=True)
    a=p.parse_args()
    if a.op=="catalog":
        rows=list(catalog(a.studio))
        if not rows:
            raise ValueError("No recordings found")
        jsonl(a.jobs,rows)
        print(f"{len({r['source'] for r in rows})} videos / {len({r['game'] for r in rows})} games / {len(rows)} rounds")
        return
    if a.op=="export":
        from .export import export
        print("reviewed labels:",export(a.out,a.review,a.file))
        return
    if a.op=="audit":
        from .audit import compare
        audit=compare(a.studio,records(a.jobs),a.out,a.game)
        print(audit["summary"])
        print("rounds to check:",[x["round"] for x in audit["rounds"] if x["differences"]])
        return
    if a.op=="infer":
        from .rules import assemble
        print(Counter(e["action"] for e in assemble(a.out)))
        return
    from .scan import scan as run_scan, cv2, config, ROI
    cv2.setNumThreads(1)
    if a.roi:
        roi=config(json.loads(load(a.roi)))
    elif a.op=="review" and (a.out/"profile.json").is_file():
        roi=config(json.loads(load(a.out/"profile.json")))
    else:
        roi=config(ROI)
    jobs=records(a.jobs)
    if a.op=="calibrate":
        from .views import calibrate
        picks=[j for j in jobs if (j["game"],j["round"])==(a.game,a.round)]
        if len(picks)!=1:
            p.error("No unique recording for this game/round")
        calibrate(picks[0],a.page,a.time,roi)
        print(a.page.resolve())
    elif a.op=="review":
        from .views import review
        review(jobs,a.out,roi)
        print((a.out/"review.html").resolve())
    elif a.op=="scan":
        from .rules import assemble
        rounds=set()
        if a.rounds!="all":
            for token in a.rounds.split(","):
                lo,_,hi=token.partition("-")
                if not (lo.isdigit() and (hi or lo).isdigit() and 0<int(lo)<=int(hi or lo)<=1000):
                    p.error("Invalid round selection")
                rounds.update(range(int(lo),int(hi or lo)+1))
        selected=[w for w in jobs if (a.all or w["game"]==a.game) and (not rounds or w["round"] in rounds)]
        if not selected or not rounds.issubset({w["round"] for w in selected}):
            p.error("No windows or not every requested round is present")
        run_scan(selected,a.studio,a.out,a.hz,not a.templates_only,roi)
        save(a.out/"profile.json",json.dumps(roi))
        work=assemble(a.out)
        print(Counter(x["action"] for x in work))
        print("flagged:",sum(bool(x["flags"]) for x in work))


if __name__=="__main__":
    main()
