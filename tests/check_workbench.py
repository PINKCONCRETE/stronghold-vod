"""Optional end-to-end UI check. Run python -m tests.check_workbench after installing Playwright."""
import argparse
import json
from pathlib import Path
import tempfile
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import sync_playwright, expect

from vodpipe.workbench import Desk, Handler, demo_config


def check(page):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(15000)
    name = page.locator("#editor [name=name]")
    fee = page.locator("#editor [name=payment]")
    expect(name).to_have_value("B")
    expect(page.locator("#exportBtn")).to_be_enabled()
    page.fill("#note", "local note")
    page.click("#next")
    expect(fee).to_be_visible()
    page.click("#prev")
    expect(page.locator("#note")).to_have_value("local note")
    name.fill("A")
    page.select_option("[name=slot]", "0")
    page.click("#keep")
    expect(fee).to_be_visible()
    page.click("#keep")
    expect(page.locator("#notice")).to_contain_text("刷新")
    fee.select_option("paid")
    page.click("#later")
    expect(page.locator("#status")).to_have_text("稍后再看")
    page.click("#undo")
    expect(page.locator("#status")).to_have_text("待复核")
    page.click("#skip")
    expect(page.locator("#status")).to_have_text("已排除")
    page.click("#exportBtn")
    with page.expect_download() as output:
        page.click("#downloadLabels")
    data = output.value.path().read_text("utf-8")
    label = json.loads(data)
    assert label["name"] == "A" and label["slot"] == 0 and "local note" not in data
    page.click("#exportBtn")
    with page.expect_download() as saved:
        page.click("#downloadReview")
    page.click("#undo")
    expect(page.locator("#status")).to_have_text("待复核")
    page.click("#exportBtn")
    with page.expect_file_chooser() as picker:
        page.click("#restore")
    picker.value.set_files(saved.value.path())
    expect(page.locator("#footStatus")).to_contain_text("1 已排除")
    page.reload()
    expect(page.locator("#footStatus")).to_contain_text("1 已确认")
    page.click("[data-tab=setup]")
    page.fill("#hz", "9")
    page.click("[data-section=roi]")
    expect(page.locator("#roiMessage")).to_be_hidden()
    page.click("#saveSettings")
    expect(page.locator("#configStatus")).to_have_text("已保存")
    page.click("[data-section=resources]")
    page.click("#editManifest")
    page.fill("#mediaRoots", "local/demo_videos")
    page.click("[data-part=sources]")
    page.click("[data-part=batches]")
    with page.expect_download() as manifest:
        page.click("#getManifest")
    config = json.loads(manifest.value.path().read_text("utf-8"))
    assert config["mediaRoots"] == ["local/demo_videos"]
    assert config["batches"][0]["source"] == config["sources"][0]["id"]
    page.click("[data-tab=scan]")
    page.click("#makeSource")
    page.fill("[name=sourceName]", "scan example")
    page.fill("#windows", "2, 1, 00:00, 00:03")
    page.click("#importSource")
    expect(page.locator("#dialog")).to_be_hidden()
    page.click("#start")
    page.click("[data-open]")
    expect(page.locator("#context")).to_contain_text("第 2 局")
    expect(page.locator("#exportCount")).to_be_hidden()
    for width, height in ((1440, 900), (1000, 750), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        for tab in ("review", "setup", "scan"):
            page.click(f"[data-tab={tab}]")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, tab)
        if width < 1000:
            page.click("[data-tab=review]")
            page.click("#showInbox")
            page.click("#closeInbox")
    assert not errors, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", help="An installed Chromium channel, for example msedge")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        root = Path(tmp)
        server.desk = Desk(root, demo_config(root))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel=args.channel, headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    check(page)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.desk.runner.close()
            server.desk.frames.close()
    print("Workbench demo OK")


if __name__ == "__main__":
    main()
