"""Check local staff Analytics date controls and mobile evidence layout in Edge."""
import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def sign_in(page, base):
    page.goto(base)
    page.get_by_role("button", name="Staff", exact=True).click()
    page.get_by_label("Password").fill(os.environ["DEMO_STAFF_PASSWORD"])
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("navigation", name="Staff workspace views").get_by_role("button", name="Analytics").click()
    expect(page.get_by_role("heading", name="Analytics and evaluation")).to_be_visible()
    expect(page.get_by_role("meter", name="Bookings confirmed")).to_be_visible()


def main():
    base = os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:8015")
    output = os.getenv("NEXUS_DESIGN_SCREENSHOTS")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.getenv("NEXUS_BROWSER_CHANNEL", "msedge"))
        try:
            desktop = browser.new_page(viewport={"width": 1440, "height": 920})
            sign_in(desktop, base)
            with desktop.expect_response(lambda response: "/analytics?" in response.url):
                desktop.get_by_role("button", name="Apply dates").click()
            if output:
                destination = Path(output)
                destination.mkdir(parents=True, exist_ok=True)
                desktop.screenshot(path=destination / "analytics-desktop.png", full_page=True)
            mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            sign_in(mobile, base)
            assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            if output:
                mobile.screenshot(path=destination / "analytics-mobile.png", full_page=True)
        finally:
            browser.close()
    print("PASS Analytics date request, recorded metrics, and mobile layout")


if __name__ == "__main__":
    main()
