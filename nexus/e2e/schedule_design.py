"""Check the local staff Schedule hierarchy and booking actions in Edge."""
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
    page.get_by_role("navigation", name="Staff workspace views").get_by_role("button", name="Schedule").click()
    expect(page.get_by_role("heading", name="Schedule", exact=True)).to_be_visible()


def main():
    base = os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:8015")
    output = os.getenv("NEXUS_DESIGN_SCREENSHOTS")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.getenv("NEXUS_BROWSER_CHANNEL", "msedge"))
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 920})
            sign_in(page, base)
            expect(page.get_by_label("Schedule selection")).to_be_visible()
            with page.expect_response(lambda response: "/availability?" in response.url):
                page.get_by_role("button", name="Check availability").click()
            with page.expect_response(lambda response: response.url.endswith("/bookings?status=confirmed")):
                page.get_by_label("Booking status").select_option("confirmed")
            table = page.get_by_role("table")
            first = table.locator("tbody tr").first
            expect(first).to_be_visible()
            first.get_by_role("button", name="Details").click()
            expect(first).to_have_attribute("data-selected", "true")
            expect(page.get_by_role("region", name="Appointment history")).to_be_visible()
            if output:
                destination = Path(output)
                destination.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=destination / "schedule-desktop.png", full_page=True)
            mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            sign_in(mobile, base)
            more = mobile.locator(".staff-schedule-more")
            expect(more).to_be_visible()
            extra = mobile.locator(".staff-schedule tbody tr").nth(10)
            expect(extra).to_be_hidden()
            more.click()
            expect(extra).to_be_visible()
            more.click()
            assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            if output:
                mobile.screenshot(path=destination / "schedule-mobile.png", full_page=True)
        finally:
            browser.close()
    print("PASS Schedule availability, status filter, selected history, mobile booking expansion, and layout")


if __name__ == "__main__":
    main()
