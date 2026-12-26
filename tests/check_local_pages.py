"""Check generated pages, using --demo for a synthetic run or the existing local batches."""
import argparse
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo",type=Path,help="Output directory of python -m examples.demo")
    demo=parser.parse_args().demo
    root=demo or Path("local")
    batch=demo or root/"g04"
    events=[json.loads(x) for x in (batch/"candidates.jsonl").read_text("utf8").splitlines() if x]
    assert events, "Generate the example before running this check"
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,channel="msedge")
        try:
            ctx=browser.new_context(viewport={"width":1440,"height":960},offline=True)
            page=ctx.new_page()
            page.set_default_timeout(8000)
            errors=[]
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            page.goto((root/"roi.html").resolve().as_uri())
            canvas=page.locator("#sheet")
            canvas.wait_for()
            box=canvas.bounding_box()
            x=box['x']+box['width']*.63
            y=box['y']+box['height']*.86
            old=page.locator("#readout").inner_text()
            page.mouse.move(x,y)
            page.mouse.down()
            page.mouse.move(x+12,y)
            page.mouse.up()
            assert page.locator("#readout").inner_text()!=old
            page.locator("#reset").click()
            assert page.locator("#readout").inner_text()==old
            with page.expect_download() as hit:
                page.locator("#export").click()
            assert len(json.loads(hit.value.path().read_text("utf8")))==4
            page.goto((batch/"review.html").resolve().as_uri())
            assert page.locator("article").count()>0
            page.locator("#filter").select_option("all")
            assert page.locator("article").count()==len(events)
            first=page.locator("article").first
            assert first.locator("img").count()==2
            first.get_by_text("确认",exact=True).click()
            assert page.locator("#progress").inner_text()==f"已处理 1 / {len(events)}"
            first.get_by_text("还原",exact=True).click()
            assert page.locator("#progress").inner_text()==f"已处理 0 / {len(events)}"
            with page.expect_download() as hit:
                page.locator("#save").click()
            assert json.loads(hit.value.path().read_text("utf8"))["changes"]=={}
            if demo:
                first.get_by_text("确认",exact=True).click()
                page.locator("#filter").select_option("todo")
                assert page.locator("article").count()==1
                page.locator("article").get_by_text("排除",exact=True).click()
                with page.expect_download() as hit:
                    page.locator("#save").click()
                with TemporaryDirectory() as tmp:
                    review=Path(tmp)/"review.local.json"
                    hit.value.save_as(review)
                    data=json.loads(review.read_text("utf8"))
                    assert [data["changes"][e["id"]]["choice"] for e in events]==["keep","skip"]
                    page.reload()
                    page.locator("#upload").set_input_files(review)
                    page.get_by_text(f"已处理 {len(events)} / {len(events)}",exact=True).wait_for()
            else:
                page.goto((root/"openers/review.html").resolve().as_uri())
                assert page.locator("article").count()>0
            assert not errors,errors
            ctx.close()
        finally:
            browser.close()
    print("OK: ROI drag/reset + local review/filter/actions + safe download")
if __name__=="__main__":
    main()
