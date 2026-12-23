"""Check the local Today queue filters and appointment drilldown in Edge."""
import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def main():
    base = os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:8015")
    output = os.getenv("NEXUS_DESIGN_SCREENSHOTS")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.getenv("NEXUS_BROWSER_CHANNEL", "msedge"))
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 920})
            page.goto(base)
            page.get_by_role("button", name="Staff", exact=True).click()
            page.get_by_label("Password").fill(os.environ["DEMO_STAFF_PASSWORD"])
            page.get_by_role("button", name="Sign in").click()
            filters = page.get_by_role("navigation", name="Today activity filters")
            expect(filters.get_by_role("button", name="All activity")).to_have_attribute("aria-pressed", "true")
            expect(page.get_by_role("heading", name="Upcoming appointments")).to_be_visible()
            expect(page.get_by_role("heading", name="Needs a reply")).to_be_visible()
            filters.get_by_role("button", name="Needs a reply").click()
            expect(page.get_by_role("heading", name="Needs a reply")).to_be_visible()
            expect(page.get_by_role("heading", name="Upcoming appointments")).to_have_count(0)
            filters.get_by_role("button", name="Appointments").click()
            expect(page.get_by_role("heading", name="Upcoming appointments")).to_be_visible()
            page.get_by_role("button", name="Details", exact=True).first.click()
            expect(page.get_by_role("heading", name="Appointment details")).to_be_focused()
            page.get_by_role("button", name="Close details").click()
            filters.get_by_role("button", name="Cancellations").click()
            expect(page.get_by_role("heading", name="Cancelled today")).to_be_visible()
            if output:
                destination = Path(output)
                destination.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=destination / "today-cancellations.png", full_page=True)
            mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            mobile.goto(base)
            mobile.get_by_role("button", name="Staff", exact=True).click()
            mobile.get_by_label("Password").fill(os.environ["DEMO_STAFF_PASSWORD"])
            mobile.get_by_role("button", name="Sign in").click()
            expect(mobile.get_by_role("heading", name="Today", exact=True)).to_be_visible()
            expect(mobile.get_by_role("navigation", name="Today activity filters")).to_be_visible()
            assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            if output:
                mobile.screenshot(path=destination / "today-mobile.png", full_page=True)
        finally:
            browser.close()
    print("PASS Today counts, filters, appointment drilldown, and mobile layout")


if __name__ == "__main__":
    main()
