"""Check the local staff Waitlist queue and detail panel in Edge."""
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
    page.get_by_role("navigation", name="Staff workspace views").get_by_role("button", name="Waitlist").click()
    expect(page.get_by_role("navigation", name="Waitlist status filters")).to_be_visible()


def main():
    base = os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:8015")
    output = os.getenv("NEXUS_DESIGN_SCREENSHOTS")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.getenv("NEXUS_BROWSER_CHANNEL", "msedge"))
        try:
            desktop = browser.new_page(viewport={"width": 1440, "height": 920})
            sign_in(desktop, base)
            filters = desktop.get_by_role("navigation", name="Waitlist status filters")
            expect(filters.get_by_role("button", name="All")).to_have_attribute("aria-pressed", "true")
            queue = desktop.get_by_role("list", name="Waitlist requests")
            expect(queue.locator("li").first).to_be_visible()
            first = queue.locator("li button").first
            expect(first).to_have_attribute("aria-pressed", "true")
            detail = desktop.get_by_role("region", name="Selected waitlist request")
            expect(detail).to_be_visible()
            selected_service = first.locator("strong").inner_text()
            expect(detail.get_by_role("heading", name=selected_service)).to_be_visible()
            filters.get_by_role("button", name="Claimed").click()
            expect(filters.get_by_role("button", name="Claimed")).to_have_attribute("aria-pressed", "true")
            if output:
                destination = Path(output)
                destination.mkdir(parents=True, exist_ok=True)
                desktop.screenshot(path=destination / "waitlist-desktop.png", full_page=True)
            mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            sign_in(mobile, base)
            expect(mobile.get_by_role("heading", name="Waitlist", exact=True)).to_be_visible()
            assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            if output:
                mobile.screenshot(path=destination / "waitlist-mobile.png", full_page=True)
        finally:
            browser.close()
    print("PASS waitlist status filters, selected request details, and mobile layout")


if __name__ == "__main__":
    main()
