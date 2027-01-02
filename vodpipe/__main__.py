"""Run from the repo, e.g. python -m vodpipe --help."""
import argparse
from collections import Counter
import json
from pathlib import Path

from . import __version__
from .io import load, catalog, records, jsonl, save


def main():
    p=argparse.ArgumentParser(prog="vodpipe",description="录播分区识别与动作校对")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    s=p.add_subparsers(dest="op",required=True)
    from .workbench import register as register_workbench
    register_workbench(s)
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
    listing=command("catalog","创建本地整备片段清单，默认仅复奏","root","jobs")
    listing.add_argument("--all-bands",action="store_true",help="包含其他策略的非残局，用于跨局检查")
    atlas=command("templates","生成离线模板目录和补样清单")
    atlas.add_argument("--controls",type=Path,required=True,help="控件目录或 manifest.json")
    atlas.add_argument("--settings",type=Path,help="以前导出的模板配置")
    atlas.add_argument("--studio",type=Path,help="可选，加载可信本地工作台的外观和地形目录")
    atlas.add_argument("--batch",type=Path,help="可选，附上这批扫描中重复出现的未知卡面")
    atlas.add_argument("--out",type=Path,default=Path("local/templates"))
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
    scan.add_argument("--controls",type=Path,help="控件模板目录或 manifest.json")
    scan.add_argument("--settings",type=Path,help="模板管理页导出的本地配置")
    scan.add_argument("--board",type=Path,help="启用开场棋盘扫描，目录内需有 poses.npz 和 emblems.npz")
    scan.add_argument("--board-only",action="store_true",help="只扫描棋盘，保留已有商店结果")
    scan.add_argument("--through-openings",type=Path,help="读取此目录下的 boards.jsonl，商店扫到每回合实测开战前")
    scan.add_argument("--no-dim",action="store_true",help="棋盘对照试验，关闭叙拉古暗化补偿")
    scan.add_argument("--board-peers",action="store_true",help="为疑难暗格找其他录播的相似姿态，仅供复核")
    command("infer","从逐帧缓存重算动作候选","out")
    report=command("prep-review","为一局生成可按动作、证据和 Gym 字段筛选的离线复核页","jobs","out","game")
    report.add_argument("--batch",action="store_true",help="从 prep-trace --all 的整批结果选择一局")
    report.add_argument("--link-video",action="store_true",help="在复核页中保存原片的本地相对地址")
    report.add_argument("--choices",action="store_true",help="加载开局策略和商店前的六选一证据")
    report.add_argument("--moves",action="store_true",help="加载疑难移动的前后姿态对照")
    report.add_argument("--ledger",action="store_true",help="加入实例、朝向和开战对照，另存为 ledger.html")
    report.add_argument("--timeline",action="store_true",help="与 --ledger 一起按时间导出待核轨迹，不生成可执行指令")
    report.add_argument("--board-coordinates",action="store_true",help="仅限已校准的整备视角，将有实例的棋盘落点换算为引擎行列，需 --ledger")
    overview=command("prep-index","汇总多局实例复核页、逐条待查片段和本地轨迹","out")
    overview.add_argument("--pages",nargs="+",type=Path,required=True,help="本地 ledger 复核页，需同时导出 --timeline")
    overview.add_argument("--separate",nargs="+",type=int,default=[],help="单列对照的局号，避免混合统计")
    draft=command("prep-choices","检查开局策略、悬赏、战术及机密商店选择","jobs","out","root","game")
    draft.add_argument("--batch",action="store_true",help="从 prep-trace --all 的整批结果选择一局")
    draft.add_argument("--rounds",nargs="+",type=int,help="只检查这些回合，默认检查第 2 回合起的所有整备")
    draft.add_argument("--templates",type=Path,help="本地选择面板标题和确认按钮 NPZ")
    draft.add_argument("--band",type=Path,help="本地复奏策略预览与确认模板 NPZ，同时检查开局")
    draft.add_argument("--panel-font",type=Path,help="与 --choices-db 配合，用本地中文字体匹配选择面板标题")
    draft.add_argument("--choices-db",type=Path,help="本地同版 choices.json，包含悬赏和战术卡名")
    draft.add_argument("--items",type=Path,help="补充同版 items.json，同时匹配机密商店的物品")
    draft.add_argument("--templates-only",action="store_true",help="禁用 OCR，未提供字库时只读选择位置")
    context=command("board-context","按时间维护同名干员份数，只为未定格提供复核提示","out")
    context.add_argument("--shop",type=Path,help="可选，含 candidates.jsonl 的匹配商店批次")
    context.add_argument("--prep",type=Path,help="可选，含 prep_trace.jsonl 的匹配整备批次")
    prep=command("prep-trace","读取整备区、升本、晋升和奖励等证据，生成独立的动作候选","jobs","out","root")
    scope=prep.add_mutually_exclusive_group(required=True)
    scope.add_argument("--game",type=int)
    scope.add_argument("--all",action="store_true")
    prep.add_argument("--shop",type=Path,help="商店批次目录，默认与开场棋盘相同")
    prep.add_argument("--board",type=Path,required=True,help="棋盘模板目录")
    prep.add_argument("--controls",type=Path,required=True,help="控件模板目录")
    prep.add_argument("--settings",type=Path,help="控件配置")
    prep.add_argument("--cues",type=Path,help="可选，整备区等级牌和出售按钮 NPZ")
    prep.add_argument("--gear",type=Path,help="可选，装备悬停与替换面板模板 NPZ")
    prep.add_argument("--items",type=Path,help="可选，本地 items.json，用物品栏与装备格交叉验证落点")
    prep.add_argument("--chess",type=Path,required=True,help="本地版本的干员规则 chess.json")
    prep.add_argument("--templates-only",action="store_true",help="不调用本地文字识别")
    prep.add_argument("--dense",action="store_true",help="移动后增加棋盘外形复查")
    prep.add_argument("--repair-drags",action="store_true",help="补查冰蓝地图上疑似观战遮挡的拖动")
    prep.add_argument("--panel-font",type=Path,help="在推导动作前用本地中文字体复核未读出的拖动标题")
    prep.add_argument("--moves",action="store_true",help="用小人模板复查疑难移动和同费交换，需要 --cues")
    icons=command("prep-item-icons","从已跟踪的物品构建本地图标库，按录播来源隔离核对","jobs","out")
    icons.add_argument("--games",type=int,nargs="+",required=True,help="提取模板的已扫描局号")
    icons.add_argument("--items",type=Path,required=True,help="对应版本 items.json")
    icons.add_argument("--bank",type=Path,required=True,help="写入本地 NPZ 与同名 .audit.json")
    icons.add_argument("--batch",action="store_true",help="读取整批 trace 和逐局 ledger")
    icons.add_argument("--exclude",type=Path,help="图标复核页导出的本地排除清单")
    show_icons=command("prep-icon-review","核对原图、跨录播匹配和物品模板，导出排除清单","jobs","out")
    show_icons.add_argument("--pages",type=Path,nargs="+",required=True,help="同步的逐局 ledger 复核页")
    show_icons.add_argument("--items",type=Path,required=True,help="对应版本 items.json")
    show_icons.add_argument("--bank",type=Path,required=True,help="prep-item-icons 生成的本地模板库")
    show_icons.add_argument("--page",type=Path,required=True,help="写入独立的本地图标复核 HTML")
    elite=command("prep-elite-templates","用已核对的合成与普通入手片段生成本地跨帧模板","jobs")
    elite.add_argument("--labels",type=Path,required=True,help="逐行标注 game、round、t_s、kind、slot 的 JSONL")
    elite.add_argument("--cues",type=Path,required=True,help="整备费用牌及出售按钮 NPZ")
    elite.add_argument("--bank",type=Path,required=True,help="输出本地精锐动效模板 NPZ")
    book=command("prep-ledger","按实例跟踪干员与物品，检查朝向、换位、出售和自动晋升","jobs","out","game")
    book.add_argument("--elite-templates",type=Path,help="可选，实际合成时复查六帧精锐动效与普通入手")
    book.add_argument("--batch",action="store_true",help="从 prep-trace --all 的整批结果选择一局")
    book.add_argument("--board",type=Path,required=True,help="小人模板目录")
    book.add_argument("--controls",type=Path,required=True,help="控件目录")
    book.add_argument("--settings",type=Path,help="控件配置")
    book.add_argument("--cues",type=Path,required=True,help="整备费用牌及出售按钮 NPZ")
    book.add_argument("--chess",type=Path,required=True,help="本地对应版本的 chess.json")
    book.add_argument("--tokens",type=Path,help="同版 tokens.json，复查无出售区的召唤物移动")
    book.add_argument("--panel-font",type=Path,help="本地中文字体，配合 --panels 补读干员名，配合 --tokens 核对召唤物")
    book.add_argument("--backups",type=Path,help="同版 backups.json，用自选池核对可变阶数，仍要求本局实例和画面证据")
    book.add_argument("--items",type=Path,help="本地 items.json，同时载入本批次 prep_items.jsonl")
    book.add_argument("--pointer",type=Path,help="可选的本地装备控件 NPZ，使用其中的鼠标指针模板")
    book.add_argument("--panels",action="store_true",help="用本局较早读清的姓名和图标复查短暂详情框")
    book.add_argument("--shop",type=Path,help="整备扫描对应的商店缓存，复查匿名购买和冲突的售罄信号")
    book.add_argument("--cards",type=Path,help="可选的本地道具模板，采用控件设置的 cards 格式，需 --shop 和 --studio")
    book.add_argument("--item-icons",type=Path,help="临时物品栏的本地 NPZ，排除与当前录播同来源、同局的模板")
    book.add_argument("--item-sources",action="store_true",help="追踪装备来源并用松手前后的物品栏、装备格和余额复查未决拖动")
    book.add_argument("--source-badges",type=Path,help="本机盟约图标和标签模板 NPZ，配合 --item-sources 使用")
    book.add_argument("--source-coins",type=Path,help="本机盟约之币面额与角标模板 NPZ，匹配时排除当前局")
    book.add_argument("--studio",type=Path,help="可选的本地读卡器，仅重读未认出的商品，需 --shop")
    book.add_argument("--templates-only",action="store_true",help="复查商品时禁用本地文字识别")
    for reader in (scan, prep, book):
        reader.add_argument("--shop-font",type=Path,help="可选，用本地中文字体生成商店卡名字形模板")
        reader.add_argument("--shop-art",type=Path,help="可选，使用 ArkHarness-static 的 data/<版本> 目录及配套商店美术索引")
    book.add_argument("--recheck",action="store_true",help="回看准备键遮挡和奖励面板后的精锐落点，需要 --shop 和 --studio")
    book.add_argument("--dense",action="store_true",help="配合 --recheck 读取原先带 --dense 的整备缓存")
    command("audit","和工作台已有人工动作只读比对","game","jobs","root","out")
    check=command("board-audit","分组对照棋盘格位、名字与朝向","out")
    check.add_argument("--reference",type=Path,required=True,help="独立棋盘参照 JSONL")
    check.add_argument("--tolerance",type=float,default=3.,help="与取样时间最多相差多少秒")
    check.add_argument("--screened",action="store_true",help="核对剔除风险名字的开场快照，原始计分另存")
    lock=command("board-lock","只用首领战开战提示和本人锁定整备画面，独立读整盘","jobs","out")
    lock.add_argument("--board",type=Path,required=True,help="本地棋盘模板目录")
    lock.add_argument("--controls",type=Path,required=True,help="本地控件模板目录")
    lock.add_argument("--settings",type=Path,help="控件配置")
    end=command("board-end","独立查找首领战结束提示与结算头像，核对开场名单","jobs","out")
    end.add_argument("--cues",type=Path,required=True,help="本地结算 UI 与头像模板目录")
    panorama=command("board-panorama","为锁定画面受阻的首领战回看入场全景，仅供复核","jobs","out")
    panorama.add_argument("--board",type=Path,required=True,help="本地全景标记与姿态模板目录")
    summons=command("board-summons","为首领战新增蓝条匹配小型召唤物，仅供复核","jobs","out")
    summons.add_argument("--board",type=Path,required=True,help="原开场扫描使用的棋盘模板目录")
    summons.add_argument("--controls",type=Path,required=True,help="原开场扫描使用的控件模板目录")
    summons.add_argument("--settings",type=Path,help="控件配置")
    summons.add_argument("--summons",type=Path,required=True,help="本地召唤物姿态 NPZ 文件")
    summons.add_argument("--no-dim",action="store_true",help="与原扫描的 --no-dim 选项保持一致")
    command("review","生成本地动作校对页面","out","jobs","roi")
    exp=command("export","仅导出已人工确认的动作","out")
    exp.add_argument("--review",type=Path,required=True)
    exp.add_argument("--file",type=Path,required=True)
    a=p.parse_args()
    if a.op=="workbench":
        from .workbench import serve
        serve(a)
        return
    if a.op=="prep-index":
        from .prep_index import build
        print(build(a.out,a.pages,separate=a.separate).resolve())
        return
    if a.op=="prep-item-icons":
        from .prep_item_icons import build
        print(dict(build(records(a.jobs),a.out,a.games,a.items,a.bank,batch=a.batch,exclude=a.exclude)))
        return
    if a.op=="prep-icon-review":
        from .prep_icon_review import build
        print(build(records(a.jobs),a.out,a.pages,a.items,a.bank,a.page).resolve())
        return
    if a.op=="prep-elite-templates":
        import cv2
        from . import prep_elite_templates as elite_templates
        from .prep_read import read_cues
        cv2.setNumThreads(1)
        samples=elite_templates.examples(records(a.jobs),records(a.labels),read_cues(a.cues)["ranks"])
        print(elite_templates.save(elite_templates.build(samples),a.bank).resolve())
        return
    if a.op=="prep-ledger":
        import cv2
        from .prep_ledger import scan as scan_ledger
        cv2.setNumThreads(1)
        print(scan_ledger(records(a.jobs),a.out,a.game,a.board,a.controls,a.settings,a.cues,
                          a.chess,a.items,batch=a.batch,gear=bool(a.items),pointer=a.pointer,panels=a.panels,
                          shop=a.shop,studio=a.studio,ocr=not a.templates_only,recheck=a.recheck,dense=a.dense,
                          cards=a.cards,backups=a.backups,tokens=a.tokens,panel_font=a.panel_font,shop_font=a.shop_font,
                          shop_art=a.shop_art,
                          item_icons=a.item_icons,item_sources=a.item_sources,
                          source_badges=a.source_badges,source_coins=a.source_coins,elite_templates=a.elite_templates))
        return
    if a.op=="prep-review":
        from .prep_review import build
        print(build(a.out,a.game,records(a.jobs) if a.link_video else None,batch=a.batch,
                    choices=a.choices,moves=a.moves,ledger=a.ledger,timeline=a.timeline,
                    board_coordinates=a.board_coordinates).resolve())
        return
    if a.op=="prep-choices":
        import cv2
        from .prep_choices import scan as scan_choices
        cv2.setNumThreads(1)
        print(scan_choices(records(a.jobs),a.out,a.studio,a.templates,a.game,batch=a.batch,
                           rounds=a.rounds,ocr=not a.templates_only,band=a.band,
                           panel_font=a.panel_font,choices_db=a.choices_db,items=a.items))
        return
    if a.op=="prep-trace":
        import cv2
        from .prep_scan import scan as scan_prep
        from .prep_windows import verify_batch
        if a.moves and not a.cues:
            prep.error("--moves 需要 --cues")
        if a.items and not (a.gear and a.cues):
            prep.error("--items 需要 --gear 和 --cues")
        cv2.setNumThreads(1)
        jobs=records(a.jobs)
        verify_batch(a.out,a.shop or a.out,a.game)
        print(scan_prep(jobs,a.out,a.studio,a.board,a.controls,a.settings,a.cues,a.chess,
                        game=a.game,shop=a.shop,ocr=not a.templates_only,dense=a.dense,shop_font=a.shop_font,shop_art=a.shop_art))
        if a.repair_drags or a.panel_font:
            from .prep_drag_repair import recover
            print(recover(jobs,a.out,a.studio,a.board,a.controls,a.settings,a.cues,a.chess,
                          game=a.game,shop=a.shop,ocr=not a.templates_only,dense=a.dense,shop_font=a.shop_font,
                          panel_font=a.panel_font,repair=a.repair_drags,shop_art=a.shop_art))
        if a.gear:
            from .prep_gear import scan as scan_items
            print(scan_items(jobs,a.out,a.studio,a.gear,game=a.game,ocr=not a.templates_only,
                             rules=a.items,board=a.board,plaques=a.cues))
        if a.moves:
            from .prep_links import scan as scan_moves
            print(scan_moves(jobs,a.out,a.board,a.cues,game=a.game))
        return
    if a.op=="board-context":
        from .board_context import build
        print(build(a.out,a.shop,a.prep))
        return
    if a.op=="templates":
        import cv2
        from .atlas import build
        cv2.setNumThreads(1)
        index=build(a.controls,a.out,a.settings,a.studio,a.batch)
        print(len(index["cues"]),"cues /",len(index["people"]),"outfits /",
              index["misses"],"unidentified groups")
        print((a.out/"index.html").resolve())
        return
    if a.op=="catalog":
        rows=list(catalog(a.studio,all_bands=a.all_bands))
        if not rows:
            raise ValueError("No recordings found")
        jsonl(a.jobs,rows)
        print(f"{len({r['source'] for r in rows})} videos / {len({r['game'] for r in rows})} games / {len(rows)} rounds")
        return
    if a.op=="export":
        from .export import export
        print("reviewed labels:",export(a.out,a.review,a.file))
        return
    if a.op=="board-audit":
        from .board_audit import audit
        print(audit(a.out,a.reference,a.tolerance,screened=a.screened))
        return
    if a.op=="board-lock":
        import cv2
        from .board_lock import scan_locks
        cv2.setNumThreads(1)
        print(scan_locks(records(a.jobs),a.out,a.board,a.controls,a.settings))
        return
    if a.op=="board-end":
        import cv2
        from .board_end import verify_endings
        cv2.setNumThreads(1)
        print(verify_endings(records(a.jobs),a.out,a.cues))
        return
    if a.op=="board-summons":
        import cv2
        from .board_summons import verify_summons
        cv2.setNumThreads(1)
        print(verify_summons(records(a.jobs),a.out,a.board,a.controls,a.settings,a.summons,
                             compensate=not a.no_dim))
        return
    if a.op=="board-panorama":
        import cv2
        from .board_panorama import verify_panorama
        cv2.setNumThreads(1)
        print(verify_panorama(records(a.jobs),a.out,a.board))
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
        if a.through_openings and a.board_only:
            p.error("--through-openings requires a shop scan")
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
        if (a.board_only or a.no_dim or a.board_peers) and not a.board:
            p.error("--board-only / --board-peers / --no-dim require --board")
        if a.board:
            if not a.controls:
                p.error("--board requires --controls")
            from .board_scan import bounded_jobs, scan_boards
            boards=scan_boards(list(bounded_jobs(jobs,selected)),a.board,a.out,a.controls,a.settings,
                               compensate=not a.no_dim)
            print("boards",Counter(w["status"] for w in boards))
            from .board_view import build
            neighbors=[]
            if a.board_peers:
                from .board_peers import peers
                neighbors=peers(boards,a.out)
                print(len(neighbors),"cross-video references")
            build(boards,a.out,neighbors,folder=a.board)
            print((a.out/"boards.html").resolve())
            if a.board_only:
                return
        if a.through_openings:
            from .prep_windows import scan as scan_through
            scan_through(jobs,selected,a.through_openings,a.out,a.studio,a.hz,
                         not a.templates_only,roi,a.controls,a.settings,shop_font=a.shop_font,shop_art=a.shop_art)
        else:
            run_scan(selected,a.studio,a.out,a.hz,not a.templates_only,roi,a.controls,a.settings,
                     shop_font=a.shop_font,shop_art=a.shop_art)
        save(a.out/"profile.json",json.dumps(roi))
        work=assemble(a.out)
        print(Counter(x["action"] for x in work))
        print("flagged:",sum(bool(x["flags"]) for x in work))


if __name__=="__main__":
    main()
