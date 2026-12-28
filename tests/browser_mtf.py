"""Playwright exercise for the Multi-Timeframe Lab, called by browser_check.py."""
import json

from playwright.sync_api import expect


def check_mtf(page, url):
    page.goto(url)
    page.get_by_role("link", name="Multi-Timeframe Lab").click()
    expect(page.get_by_role("heading", name="Multi-Timeframe Lab")).to_be_visible()
    rules = page.locator("#rules .mtf-rule")
    expect(rules).to_have_count(5)
    assert page.locator("#source_timeframe option").count() == 11
    assert rules.first.locator("[data-key=timeframe] option").count() == 12
    page.click("#run")
    expect(page.locator("#status")).to_contain_text("Upload a CSV")
    page.click("#add")
    expect(rules).to_have_count(6)
    added = rules.last
    added.get_by_label("Indicator").select_option("ema")
    expect(added.get_by_label("Multiplier")).to_be_hidden()
    added.get_by_label("Period").fill("7")
    page.select_option("#mode", "and")
    expect(page.locator("#min_confirmations")).to_be_hidden()
    with page.expect_download() as event:
        page.click("#save")
    saved = event.value.path()
    config = json.loads(saved.read_text())
    assert config["rules"][-1] == {"timeframe": "5m", "indicator": "ema", "period": 7}
    assert config["mode"] == "and"
    page.click("#preset")
    expect(rules).to_have_count(5)
    page.set_input_files("#load", saved)
    expect(rules).to_have_count(6)
    expect(rules.last.get_by_label("Period")).to_have_value("7")
    page.get_by_role("button", name="Remove rule 6").click()
    expect(rules).to_have_count(5)
    page.set_input_files("#load", {
        "name": "invalid.json", "mimeType": "application/json", "buffer": b'{"rules":[]}',
    })
    expect(page.locator("#status")).to_contain_text("Invalid settings JSON")
    expect(rules).to_have_count(5)

    page.click("#preset")
    page.click("#sample")
    expect(page.locator("#source")).to_contain_text("Synthetic Silver MCX")
    with page.expect_response(lambda response:
            response.url.endswith("/api/multi-timeframe") and response.request.method == "POST") as run:
        page.click("#run")
    result = run.value.json()
    expect(page.locator("#status")).to_have_text("Backtest complete.")
    expect(page.locator("#metrics")).to_contain_text("Total P&L")
    expect(page.locator("#metrics")).to_contain_text("₹3,150.00")
    expect(page.locator("#votes tr")).to_have_count(5)
    expect(page.locator("#fills tr")).to_have_count(3)
    expect(page.locator("#trades tr")).to_have_count(1)
    assert "Buy:" in page.locator("#signal-summary").inner_text()
    assert page.locator("#signal option").count() > 1
    split = next(signal for signal in result["signals"]
                 if {signal["buy_votes"], signal["sell_votes"]} == {2, 3})
    page.select_option("#signal", label=split["timestamp"])
    expect(page.locator("#signal-summary")).to_contain_text(
        f"Buy: {split['buy_votes']} · Sell: {split['sell_votes']}")
    expect(page.locator("#votes tr")).to_have_count(5)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path="screens/multi-timeframe-mobile.png", full_page=True)
