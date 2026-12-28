"""Optional release checks. Run from project root with Chrome and Playwright."""
import csv
import json
import os
import sys
import threading
import xml.etree.ElementTree as ET
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
from browser_mtf import check_mtf
from browser_charts import check_charts

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quantforge.dashboard import DashboardHandler

Path("screens").mkdir(exist_ok=True)
server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
threading.Thread(target=server.serve_forever, daemon=True).start()
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("QUANTORA_BROWSER_EXECUTABLE"),
        channel=None if os.environ.get("QUANTORA_BROWSER_EXECUTABLE") else "chrome",)
    page = browser.new_page(viewport={"width": 1440, "height": 1050})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(6000)
    page.goto(f"http://127.0.0.1:{server.server_port}/")

    def download(selector):
        with page.expect_download() as event:
            page.click(selector)
        return event.value.path()

    try:
        assert page.is_disabled("#download")
        page.click("#sample")
        expect(page.locator("#status")).to_contain_text("Data loaded")
        page.select_option("#strategy", "builder")
        page.click("#run")
        expect(page.locator("#status")).to_contain_text("Advanced strategy")
        expect(page.locator("#count")).to_have_text("7")
        page.fill("#cooldown", "3")
        page.locator("#groups details").first.get_by_text("+ Condition").click()
        saved = download("#save")
        page.click("#reset-rules")
        page.set_input_files("#restore", saved)
        expect(page.locator("#cooldown")).to_have_value("3")
        expect(page.locator("#groups details").first.locator(".rule")).to_have_count(3)
        page.select_option("#strategy", "ema_crossover_adx")
        page.click("#run")
        expect(page.locator("#count")).to_have_text("7")
        rows = list(csv.reader(download("#download").read_text().splitlines()))
        assert rows[0] == "entry_bar,exit_bar,side,entry,exit,pnl,reason".split(",")
        assert len(rows) == 8 and rows[1:] == sorted(rows[1:])
        assert abs(sum(float(r[5]) for r in rows[1:]) -
                   float(page.inner_text("#net").replace(",", ""))) < .006
        assert len(ET.parse(download("#excel")).getroot()) == 8
        expect(page.locator("#breakdown")).to_contain_text("Deepest drawdowns")
        report = download("#report-file").read_text(encoding="utf-8")
        assert "data:image/png" in report and "Direction" in report and "<script" not in report
        config = download("#save")
        assert "csv" not in json.loads(config.read_text())["settings"]
        page.hover("#chart")
        assert page.inner_text("#probe")
        page.screenshot(path="screens/desktop.png", full_page=True)
        page.click("#theme")
        page.select_option("#view", index=3)
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path="screens/mobile.png", full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.fill('[name="adx_min"]', "100")
        page.click("#run")
        expect(page.locator("#count")).to_have_text("0")
        assert page.is_disabled("#download")
        page.set_input_files("#restore", config)
        expect(page.locator("[name=adx_min]")).to_have_value("22")
        page.select_option("[name=confirm]", "both")
        page.fill("[name=trail]", "5")
        page.fill("[name=breakeven]", "3")
        page.click("#run")
        expect(page.locator("#runInfo")).to_contain_text("confirm both")
        assert page.pdf().startswith(b"%PDF")
        page.reload()
        page.select_option("#market", "NSE")
        expect(page.locator('#instrument option[value="NIFTY"]')).to_have_count(1)
        page.set_input_files("#csv", "examples/india_broker.csv")
        page.fill("#session-close", "09:20")
        page.fill("#contract-effective", "2025-12-01")
        page.fill("#contract-lot", "10")
        page.fill("#contract-tick", "0.5")
        page.fill("#contract-multiplier", "2")
        assert page.is_disabled("#run")
        page.click("#preview")
        expect(page.locator("#preview-summary")).to_contain_text("5 candles")
        expect(page.locator("#preview-summary")).to_contain_text("0 missing")
        expect(page.locator("#preview-rows tr")).to_have_count(10)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.fill('[name="fast"]', "2")
        page.fill('[name="slow"]', "3")
        page.click("#run")
        expect(page.locator("#count")).to_have_text("1")
        expect(page.locator("#net")).to_have_text("₹40.00")
        expect(page.locator("#trades")).to_contain_text("square-off")
        page.fill("#session-close", "09:19")
        assert page.is_disabled("#run")
        page.click("#preview")
        expect(page.locator("#status")).to_contain_text("outside the configured trading session")
        assert page.is_disabled("#run")
        page.fill("#session-close", "09:20")
        page.click("#preview")
        expect(page.locator("#preview-summary")).to_contain_text("5 candles")
        page.click("#run")
        expect(page.locator("#net")).to_have_text("₹40.00")
        page.click("#charge-trades")
        expect(page.locator("#charge-source")).to_contain_text("2 executions")
        page.select_option("#charge-segment", "nse_futures")
        page.click("#charge-run")
        expect(page.locator("#charge-results")).to_be_visible()
        expect(page.locator("#charge-metrics").get_by_text("₹40.00", exact=True).first).to_be_visible()
        page.get_by_role("link", name="Indian Options Lab").click()
        expect(page.get_by_role("heading", name="Indian Options Lab")).to_be_visible()
        page.click("#opt-run")
        expect(page.locator("#opt-status")).to_have_text("Select both CSV files.")
        page.click("#opt-demo")
        expect(page.locator('[name="lot_size"]')).to_have_value("25")
        expect(page.locator('[name="offset_points"]')).to_have_value("75")
        page.click("#opt-run")
        expect(page.locator("#opt-status")).to_have_text("Backtest complete.")
        expect(page.locator("#opt-metrics").get_by_text("750", exact=True).first).to_be_visible()
        expect(page.locator("#opt-equity polyline")).to_have_count(2)
        expect(page.locator("#opt-tables section").filter(has_text="Adjustment history")).to_contain_text("09:3")
        expect(page.locator("#opt-tables")).to_contain_text("Closed trades by leg")
        option_rows = list(csv.DictReader(download("#opt-download").read_text().splitlines()))
        assert len(option_rows) == 4
        assert sum(float(row["pnl"]) for row in option_rows) == 750
        assert {float(row["strike"]) for row in option_rows} == {25400, 25500}
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.set_input_files("#opt-underlying", "examples/nifty_options_underlying.csv")
        page.set_input_files("#opt-premiums", "examples/nifty_option_premiums.csv")
        page.click("#opt-run")
        expect(page.locator("#opt-status")).to_have_text("Backtest complete.")
        page.screenshot(path="screens/options-mobile.png", full_page=True)
        quotes = Path("examples/nifty_option_premiums.csv").read_text(encoding="utf-8")
        missing_exit = "\n".join(
            row for row in quotes.splitlines()
            if not row.startswith("2025-01-06 15:20:00,NIFTY,2025-01-09,weekly,25500,PE,")
        )
        page.set_input_files("#opt-premiums", {
            "name": "missing-exit.csv", "mimeType": "text/csv", "buffer": missing_exit.encode(),
        })
        page.click("#opt-run")
        expect(page.locator("#opt-warnings")).to_contain_text("Partial results")
        expect(page.locator("#opt-tables section").filter(has_text="Unresolved open legs")).to_contain_text("25,500")
        assert page.is_disabled("#opt-charges")
        page.select_option("#opt-template", "iron_condor")
        expect(page.locator("#opt-legs fieldset")).to_have_count(4)
        page.click("#opt-demo")
        page.click("#opt-run")
        expect(page.locator("#opt-status")).to_have_text("Backtest complete.")
        page.click("#opt-charges")
        expect(page.locator("#charge-source")).to_contain_text("4 closed legs")
        page.click("#charge-run")
        expect(page.locator("#charge-results")).to_be_visible()
        expect(page.locator("#charge-metrics").get_by_text("₹750.00",exact=True).first).to_be_visible()
        expect(page.locator("#charge-plan-warnings")).to_contain_text("Incomplete rate coverage")
        page.click("#charge-sample")
        expect(page.locator("#charge-source")).to_contain_text("eight synthetic fills")
        page.click("#charge-run")
        expect(page.locator("#charge-status")).to_have_text("Charge estimates ready.")
        expect(page.locator("#charge-metrics").get_by_text("₹474.00",exact=True)).to_be_visible()
        charge_rows=list(csv.DictReader(download('button:text-is("Detailed fills CSV")').read_text().splitlines()))
        assert len(charge_rows) == 8
        assert sum(float(row["expenses"]) for row in charge_rows) == 276
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.get_by_role("checkbox", name="Zero brokerage").check()
        page.click("#charge-run")
        expect(page.locator("#charge-comparison tbody tr")).to_have_count(2)
        page.select_option("#charge-plan", label="Zero brokerage")
        expect(page.locator("#charge-metrics").get_by_text("₹650.00", exact=True)).to_be_visible()
        assert page.locator("#charge-comparison-chart rect").count() == 2
        page.screenshot(path="screens/charges-mobile.png",full_page=True)
        check_mtf(page, f"http://127.0.0.1:{server.server_port}/")
        check_charts(page, f"http://127.0.0.1:{server.server_port}/")
        assert not errors, errors
    finally:
        print(page.locator("#charge-status, #opt-status, #status").first.inner_text(), errors)
        page.screenshot(path="screens/last.png")
        browser.close()
server.shutdown()
