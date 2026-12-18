"""Take README screenshots of the running Streamlit app (port 8541).

Needs: pip install playwright, and a Chromium that Playwright can find
(python -m playwright install chromium), or Chrome installed (channel="chrome").
"""
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"
OUT.mkdir(parents=True, exist_ok=True)
BASE = "http://localhost:8541"

PAGES = [
    ("", "alert_queue.png"),
    ("/Ask_the_queue", "ask_the_queue.png"),
    ("/Model_metrics", "model_metrics.png"),
]

with sync_playwright() as p:
    try:
        browser = p.chromium.launch()
    except Exception:
        browser = p.chromium.launch(channel="chrome")
    page = browser.new_page(viewport={"width": 1440, "height": 1300})
    for path, name in PAGES:
        page.goto(BASE + path)
        page.wait_for_selector("h1", timeout=60_000)
        page.wait_for_timeout(6000)  # let tables and plotly charts draw
        page.screenshot(path=str(OUT / name), full_page=True)
        print("saved", OUT / name)
    browser.close()
