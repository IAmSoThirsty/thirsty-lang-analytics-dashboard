"""Render and interact with the installed local dashboard in real Chromium."""
import argparse
import json
from pathlib import Path
import select
import subprocess
import tempfile

from playwright.sync_api import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--launcher",required=True)
    p.add_argument("--chromium",default="/usr/bin/chromium")
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        workspace=Path(temp)
        base=[str(Path(args.launcher).absolute()),"--workspace",str(workspace)]
        def fixture(name):
            raw=(ROOT/"fixtures"/name).read_bytes()
            result=subprocess.run([*base,"ingest","--approve-ingest"],input=raw,capture_output=True,
                                  check=True,timeout=90)
            return json.loads(result.stdout)["revision"]
        server=subprocess.Popen([*base,"serve","--port","0"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            assert select.select([server.stdout],[],[],60)[0],"server startup"
            url=json.loads(server.stdout.readline())["url"]
            with sync_playwright() as play:
                browser=play.chromium.launch(executable_path=args.chromium,
                    args=["--disable-background-networking","--disable-component-update","--no-first-run"])
                page=browser.new_page(viewport={"width":950,"height":760})
                page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url+"/") else route.abort())
                errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto(url,wait_until="domcontentloaded")
                expect(page.locator("#status")).to_have_text("No approved dataset",timeout=10000)
                assert fixture("sales.csv")==1
                expect(page.locator("#revenue")).to_have_text("$48.47",timeout=10000)
                expect(page.locator("#orders")).to_have_text("4")
                expect(page.locator("#daily tr")).to_have_count(2)
                expect(page.locator("#chart polyline")).to_have_count(1)
                for value,geometry,count in [("bar","rect",3),("pie","circle",4),("scatter","circle",2)]:
                    page.select_option("#chart-mode",value)
                    expect(page.locator(f"#chart {geometry}")).to_have_count(count)
                assert fixture("later.csv")==2
                expect(page.locator("#revenue")).to_have_text("$55.00",timeout=10000)
                expect(page.locator("#status")).to_have_text("Live local · revision 2")
                actual=workspace/"dashboard.sqlite3"
                blocked=workspace/"temporarily-unavailable"
                actual.rename(blocked)
                try:
                    actual.write_bytes(b"invalid database")
                    expect(page.locator("#status")).to_have_text("Stale · showing revision 2",timeout=10000)
                    expect(page.locator("#revenue")).to_have_text("$55.00")
                finally:
                    actual.unlink()
                    blocked.rename(actual)
                expect(page.locator("#status")).to_have_text("Live local · revision 2",timeout=10000)
                assert not errors,errors
                print("Chromium version:",browser.version)
                print("PASS initial empty UI, live revisions, native KPI text, SVG line/bar/pie/scatter selection.")
                print("PASS transient DB failure marks the last good display stale, then recovers.")
                browser.close()
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                server.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.communicate()


if __name__=="__main__":
    main()
