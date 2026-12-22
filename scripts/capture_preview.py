"""Capture docs/dashboard.png from a locally served dashboard (requires Playwright).

Start ``panel serve monitor.py`` first, then run this script from the repository root.
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

DASHBOARD_URL = "http://127.0.0.1:5006/monitor"
OUTPUT = Path("docs/dashboard.png")
TIMEOUT_MS = 120_000
VIEWPORT = {"width": 1600, "height": 1500}


def capture() -> None:
    """Open the dashboard headless and save a full-page screenshot."""
    OUTPUT.parent.mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport=VIEWPORT, device_scale_factor=1)
        page.goto(DASHBOARD_URL, wait_until="networkidle", timeout=TIMEOUT_MS)
        page.get_by_text("Pipeline runs", exact=False).first.wait_for(timeout=TIMEOUT_MS)
        page.locator(".plotly").first.wait_for(timeout=TIMEOUT_MS)
        page.wait_for_timeout(2000)
        page.screenshot(path=str(OUTPUT), full_page=True, animations="disabled")
        browser.close()


if __name__ == "__main__":
    capture()
