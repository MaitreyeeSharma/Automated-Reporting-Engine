from pathlib import Path
from playwright.sync_api import sync_playwright
Path("docs").mkdir(exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    page=browser.new_page(viewport={"width":1600,"height":1500},device_scale_factor=1)
    page.goto("http://127.0.0.1:5006/monitor",wait_until="networkidle",timeout=120000)
    page.get_by_text("Pipeline runs",exact=False).first.wait_for(timeout=120000)
    page.locator(".plotly").first.wait_for(timeout=120000)
    page.wait_for_timeout(2000)
    page.screenshot(path="docs/dashboard.png",full_page=True,animations="disabled")
    browser.close()
