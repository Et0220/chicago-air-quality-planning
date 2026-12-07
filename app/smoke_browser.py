"""Exercise the S21 browser flow against localhost or an authenticated proxy."""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def smoke(url, executable, screenshots=None):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=executable,
            headless=True,
            args=["--enable-unsafe-swiftshader"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 1410})
        page.set_default_timeout(30_000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def nav(label):
            page.get_by_test_id("stRadioOption").filter(
                has_text=re.compile(f"^{label}$")
            ).click()

        def choose(index, label):
            control = page.get_by_role("combobox").nth(index)
            control.click()
            if label.isdecimal():
                page.locator('input[aria-label="Year"]').fill(label)
            page.get_by_role("option", name=label, exact=True).click()

        def save(target, path):
            if screenshots:
                screenshots.mkdir(parents=True, exist_ok=True)
                target.screenshot(path=screenshots / path, animations="disabled")

        page.goto(url, wait_until="domcontentloaded")
        page.get_by_role("heading", name="Plan a park visit").wait_for()
        page.get_by_role("heading", name="Go now").wait_for()
        page.get_by_role("heading", name="Plan ahead").wait_for()
        page.locator(".visit-choice").first.wait_for()
        page.get_by_text("Historical mean", exact=False).wait_for()
        page.get_by_role("link", name="Chicago-area AirNow forecast").wait_for()
        save(page, "visit.png")
        nav("Compare")
        page.get_by_text("8.28 µg/m³", exact=True).wait_for()
        page.get_by_text("411", exact=True).wait_for()
        chart = page.locator(".js-plotly-plot").first
        chart.wait_for()
        assert chart.evaluate(
            "(chart) => chart.layout.yaxis.title.text === 'Mean PM2.5 (µg/m³)' "
            "&& chart.data.every(trace => trace.type === 'bar')"
        )
        page.get_by_role("tab", name="Paired details").wait_for()
        save(page, "compare.png")
        choose(3, "Monday")
        page.get_by_text("58", exact=True).wait_for()
        choose(3, "Weekday")
        page.get_by_text("293", exact=True).wait_for()
        choose(3, "Weekend")
        page.get_by_text("118", exact=True).wait_for()
        choose(1, "1990")
        page.get_by_text("No matched park dates in 1990", exact=False).wait_for()
        choose(1, "2026")
        choose(3, "Sunday")
        page.get_by_text("13", exact=True).wait_for()
        choose(3, "All days")
        choose(2, "Fall")
        page.get_by_text(
            "No matched dates are available for this combination"
        ).wait_for()
        choose(2, "Spring")
        page.get_by_text("Lowest session mean", exact=True).wait_for()
        nav("Live map")
        page.locator(".maplibregl-canvas").wait_for()
        page.get_by_text("View PurpleAir observations").wait_for()
        save(page, "live_map.png")
        choose(1, "AirNow")
        page.get_by_text("View AirNow observations").wait_for()
        before = page.get_by_text("Queried at", exact=False).first.inner_text()
        page.get_by_role("button", name="Refresh readings").click()
        page.wait_for_function(
            "(old) => !document.body.innerText.includes(old)", arg=before
        )
        page.get_by_text("View AirNow observations").wait_for()
        nav("Data quality")
        page.get_by_text("Venue-to-monitor coverage", exact=True).wait_for()
        page.get_by_text("PurpleAir correction check", exact=True).wait_for()
        save(page, "quality.png")
        nav("Methods")
        page.get_by_text("Methods and sources", exact=True).wait_for()
        nav("Ask data")
        page.get_by_role("button", name="Compare two parks").click()
        page.get_by_text("411 shared dates", exact=False).wait_for()
        page.get_by_text("8.28", exact=True).wait_for()
        page.get_by_text("Query provenance", exact=False).first.click()
        page.get_by_text("MCP tool · compare_venues", exact=True).wait_for()
        page.get_by_role("button", name="哪个公园下午最低？").click()
        page.get_by_text("Marquette Park · 下午 8.28 µg/m³", exact=True).wait_for()
        save(page, "ask.png")
        field = page.get_by_placeholder(
            "Ask about a park or time window · 问一个场地或时段"
        )
        field.fill("统计 2025 年 Garfield Park 和 Douglass Park 偏高事件")
        field.press("Enter")
        page.get_by_text("27 次偏高事件", exact=True).wait_for()
        page.get_by_role("button", name="Latest readings").click()
        page.get_by_text("AirNow uses preliminary NowCast AQI.", exact=True).wait_for()
        field.fill("Which park currently has the best air condition?")
        field.press("Enter")
        page.get_by_text(
            re.compile(r"Compared \d+ of 10 parks|No reliable current ranking")
        ).first.wait_for()
        field.fill("明天下午去哪个公园空气最好？")
        field.press("Enter")
        page.get_by_text("这是历史参考", exact=False).wait_for()
        page.get_by_text("Query provenance", exact=False).last.click()
        page.get_by_text("MCP tool · recommend_park", exact=True).last.wait_for()
        page.get_by_role("button", name="Clear chat").click()
        page.get_by_test_id("stChatMessage").first.wait_for(state="detached")
        page.get_by_text("Ask the Chicago air data", exact=True).wait_for()

        mobile = browser.new_page(
            viewport={"width": 390, "height": 1250}, is_mobile=True, has_touch=True
        )
        mobile.on("pageerror", lambda error: errors.append(str(error)))
        mobile.goto(url, wait_until="domcontentloaded")
        mobile.get_by_text("Historical mean", exact=False).wait_for(timeout=30_000)
        if not mobile.evaluate(
            "document.documentElement.scrollWidth <= innerWidth + 1"
        ):
            raise AssertionError("The dashboard overflows the mobile viewport")
        save(mobile, "mobile.png")
        browser.close()
        if errors:
            raise AssertionError(errors)
    return {
        "status": "passed",
        "checked": [
            "Visitor recommendations now and by future Chicago date",
            "Grouped bars with PM2.5 on the vertical axis",
            "411 shared dates and Marquette afternoon mean of 8.28",
            "1990–2026 year options, named weekdays, weekend counts, and empty states",
            "PurpleAir and AirNow map layers and manual refresh",
            "Data quality and methods pages",
            "English and Chinese chatbot answers verified against the MCP release",
            "MCP provenance, shared episodes, live values, and clear chat",
            "Exact customer question for best current conditions and a future visit",
            "390 px mobile layout without horizontal overflow",
        ],
        "browser_errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8513")
    parser.add_argument("--executable")
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "output/app/browser_debug.json"
    )
    args = parser.parse_args()
    report = smoke(args.url, args.executable, args.screenshots)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
