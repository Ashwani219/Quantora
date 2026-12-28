"""Exercise the Advanced Charts Lab through the local browser."""
import json

from playwright.sync_api import expect


def check_charts(page, url):
    page.goto(url)
    page.get_by_role("link", name="Advanced Charts Lab").click()
    expect(page.get_by_role("heading", name="Advanced Charts Lab")).to_be_visible()
    expect(page.locator("#chart_type option")).to_have_count(5)
    expect(page.locator("#timeframe option")).to_have_count(12)
    expect(page.locator("#indicator-choice option")).to_have_count(12)
    page.click("#run")
    expect(page.locator("#status")).to_contain_text("Upload an underlying CSV")
    page.click("#example")
    expect(page.locator("#source")).to_contain_text("Synthetic option premiums")
    expect(page.locator("#brick_size")).to_have_value("8")
    expect(page.locator("#timeframe")).to_have_value("3m")
    page.click("#run")
    expect(page.locator("#status")).to_have_text("Chart complete.")
    expect(page.locator("#fills-table tbody tr")).to_have_count(4)
    expect(page.locator("#trades-table tbody tr")).to_have_count(2)
    expect(page.locator("#strategy-summary")).to_contain_text("₹15")
    expect(page.locator("#price-chart [data-fill=buy]")).to_have_count(2)
    expect(page.locator("#price-chart [data-fill=sell]")).to_have_count(2)
    assert page.locator("#price-chart [data-bar]").count() > 0
    expect(page.locator("#oscillators svg")).to_have_count(1)
    assert page.locator("#oscillators [data-series]").count() > 0
    assert page.locator("#price-chart [data-series]").count() > 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    page.uncheck("#strategy")
    page.select_option("#chart_type", "heikin_ashi")
    page.select_option("#indicator-choice", "keltner")
    page.click("#add-indicator")
    added = page.locator("fieldset[data-indicator=keltner]")
    added.get_by_label("Indicator timeframe").select_option("15m")
    added.get_by_label("ATR period").fill("2")
    with page.expect_download() as event:
        page.click("#save")
    saved = event.value.path()
    exported = json.loads(saved.read_text())
    assert exported["indicators"][-1] == {
        "name": "keltner", "timeframe": "15m", "params": {"period": 20, "atr_period": 2, "multiplier": 2}
    }
    assert not {"csv_text", "premium_csv"} & exported.keys()
    page.click("#example")
    expect(page.locator("#status")).to_contain_text("Synthetic example loaded")
    page.set_input_files("#settings-file", saved)
    expect(page.locator("#chart_type")).to_have_value("heikin_ashi")
    expect(added.get_by_label("Indicator timeframe")).to_have_value("15m")
    page.click("#run")
    expect(page.locator("#status")).to_have_text("Chart complete.")
    expect(page.locator("#execution")).to_be_hidden()
    expect(page.locator("#chart-title")).to_have_text("Heikin-Ashi")
    expect(page.locator("#older")).to_be_enabled()
    page.click("#older")
    expect(page.locator("#newer")).to_be_enabled()

    for chart_type, size_field in [("range", "#range_size"), ("atr_renko", "#atr_period"), ("candle", None)]:
        page.select_option("#chart_type", chart_type)
        if size_field:
            expect(page.locator(size_field)).to_be_visible()
        page.click("#run")
        expect(page.locator("#status")).to_have_text("Chart complete.")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path="screens/advanced-charts-mobile.png", full_page=True)
