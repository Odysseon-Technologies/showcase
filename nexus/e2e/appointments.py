"""Verify a customer appointment change and the staff history in a real browser."""
from datetime import datetime, timedelta
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def next_open_day(offset):
    day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=offset)
    return day + timedelta(days=day.weekday() == 6)


def main():
    base = os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:5173")
    channel = os.getenv("NEXUS_BROWSER_CHANNEL")
    options = {"channel": channel} if channel else {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**options)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        try:
            page.goto(base)
            page.get_by_label("Demo workspace").select_option("auto")
            page.get_by_role("button", name="Start booking").click()
            page.get_by_label("Date", exact=True).fill(next_open_day(8).isoformat())
            page.get_by_role("button", name="Check availability").click()
            page.get_by_role("list", name="Available appointments").get_by_role("button").first.click()
            page.get_by_label("Contact email").fill("change-browser@example.test")
            page.get_by_role("checkbox").check()
            page.get_by_role("button", name="Review appointment").click()
            with page.expect_response(lambda response: "/confirmations/" in response.url) as confirmed:
                page.get_by_role("button", name="Confirm booking").click()
            original = confirmed.value.json()
            assert confirmed.value.ok, original

            appointments = page.get_by_role("region", name="Your appointments")
            appointments.get_by_role("button", name="View appointment").click()
            expect(appointments.get_by_text("Appointment confirmed", exact=True)).to_be_visible()
            appointments.get_by_role("button", name="Reschedule", exact=True).click()
            appointments.get_by_label("New date").fill(next_open_day(10).isoformat())
            appointments.get_by_role("button", name="Find new times").click()
            appointments.get_by_role("list", name="Reschedule times").get_by_role("button").first.click()
            with page.expect_response(lambda response: "/reschedule/confirmations/" in response.url) as rescheduled:
                appointments.get_by_role("button", name="Confirm reschedule").click()
            changed = rescheduled.value.json()
            assert rescheduled.value.ok and changed["id"] == original["id"], changed
            assert changed["starts_at"] != original["starts_at"] and changed["version"] == 2
            expect(appointments.get_by_text("Appointment rescheduled.", exact=True)).to_be_visible()
            expect(page.get_by_role("heading", name="Booking rescheduled")).to_be_visible()
            expect(appointments.get_by_text("Appointment rescheduled", exact=True)).to_be_visible()
            if destination := os.getenv("NEXUS_APPOINTMENT_SCREENSHOTS"):
                path = Path(destination)
                path.mkdir(parents=True, exist_ok=True)
                appointments.screenshot(path=path / "customer-appointments.png")
            appointments.get_by_role("button", name="Cancel appointment", exact=True).click()
            appointments.get_by_role("button", name="Confirm cancellation").click()
            expect(appointments.get_by_text("Appointment cancelled.", exact=True)).to_be_visible()
            expect(page.get_by_role("heading", name="Booking cancelled")).to_be_visible()

            page.get_by_role("button", name="Staff", exact=True).click()
            page.get_by_label("Password").fill(os.environ["DEMO_STAFF_PASSWORD"])
            page.get_by_role("button", name="Sign in").click()
            page.get_by_role("navigation", name="Staff workspace views").get_by_role("button", name="Schedule").click()
            with page.expect_response(lambda response: response.url.endswith("/bookings?status=cancelled")) as filtered:
                page.get_by_label("Booking status").select_option("cancelled")
            results = filtered.value.json()
            index = next(i for i, item in enumerate(results) if item["id"] == original["id"])
            page.get_by_role("table").locator("tbody tr").nth(index).get_by_role("button", name="Details").click()
            history = page.get_by_role("region", name="Appointment history")
            expect(history.get_by_text("Appointment cancelled", exact=True)).to_be_visible()
            expect(history.get_by_text("Appointment rescheduled", exact=True)).to_be_visible()
            expect(history.get_by_text("Booking reference " + original["id"])).to_be_visible()
            print("PASS customer reschedule, customer cancellation, and staff booking filter and history")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
