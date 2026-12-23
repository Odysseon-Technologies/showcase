"""Verify the interactive appointment workflow and customer workspace in Edge."""
from datetime import datetime, timedelta
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def screenshot(locator, name):
    output = os.getenv("NEXUS_WORKFLOW_SCREENSHOTS")
    if output:
        folder = Path(output)
        folder.mkdir(parents=True, exist_ok=True)
        locator.screenshot(path=folder / name)


def open_workflow(page, base):
    page.goto(base)
    page.get_by_role("button", name="Staff", exact=True).click()
    page.get_by_label("Password").fill(os.environ["DEMO_STAFF_PASSWORD"])
    page.get_by_role("button", name="Sign in").click()
    nav = page.get_by_role("navigation", name="Staff workspace views")
    link = nav.get_by_role("button", name="Workflow", exact=True)
    link.focus()
    page.keyboard.press("Enter")
    return nav, link, page.get_by_role("region", name="Appointment workflow")


def verify_graph(page, base, *, mobile):
    nav, workflow_button, section = open_workflow(page, base)
    expect(section.get_by_role("heading", name="Appointment workflow")).to_be_visible()
    if mobile:
        expect(section.get_by_text("Direct cancellations also enter the waitlist.")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    else:
        expect(section.locator(".workflow-route-map").get_by_text("Direct cancellation", exact=True)).to_be_visible()
        expect(section.locator(".workflow-route-map svg > path")).to_have_count(4)

    details = section.get_by_role("region", name="Selected stage")
    details.get_by_role("button", name="Reminder", exact=False).click()
    reminder = section.get_by_role("button", name="Reminder", exact=True)
    expect(reminder).to_be_focused()
    expect(reminder).to_have_attribute("aria-pressed", "true")
    expect(details.get_by_text("NEXUS queues a reminder", exact=False)).to_be_visible()

    for name, screen, heading in (
        ("Reminder", "Today", "Today"),
        ("Booking confirmed", "Schedule", "Schedule"),
        ("Waitlist", "Waitlist", "Waitlist"),
        ("Slot rebooked", "Schedule", "Schedule"),
        ("Staff Today", "Today", "Today"),
    ):
        stage = section.get_by_role("button", name=name, exact=True)
        stage.focus()
        page.keyboard.press("Space")
        expect(stage).to_have_attribute("aria-pressed", "true")
        expect(details.get_by_role("heading", name=name, exact=True)).to_be_visible()
        details.get_by_role("button", name="Open " + screen, exact=True).click()
        expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
        destination = nav.get_by_role("button", name=screen, exact=True)
        expect(destination).to_have_attribute("aria-pressed", "true")
        expect(destination).to_be_focused()
        workflow_button.click()

    section.get_by_role("button", name="Waitlist", exact=True).click()
    expect(details.get_by_text("A cancellation checks", exact=False)).to_be_visible()
    if mobile:
        assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    screenshot(section, "NEXUS Interactive Workflow Mobile.png" if mobile else "NEXUS Interactive Workflow.png")


def verify_customer(page, base, *, mobile):
    page.goto(base)
    page.get_by_label("Demo workspace").select_option("auto")
    workspace = page.get_by_role("region", name="Cobalt Bay Motor Works")
    expect(workspace.get_by_role("heading", name="Cobalt Bay Motor Works")).to_be_visible()
    expect(page.get_by_role("contentinfo")).to_have_count(0)
    if mobile:
        assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    screenshot(page.locator(".customer-view"), "NEXUS Customer Workspace Mobile.png" if mobile else "NEXUS Customer Workspace.png")

    recovery = page.get_by_role("button", name="Find my bookings", exact=True)
    recovery.click()
    expect(page.get_by_role("heading", name="Find your bookings")).to_be_focused()
    page.get_by_role("button", name="Close", exact=True).click()
    expect(recovery).to_be_focused()
    waitlist = page.get_by_role("button", name="Join the waitlist", exact=True)
    waitlist.click()
    expect(page.get_by_role("heading", name="Verify your email")).to_be_focused()
    page.get_by_role("button", name="Close", exact=True).click()
    expect(waitlist).to_be_focused()
    page.get_by_role("button", name="Ask a question", exact=True).click()
    expect(page.get_by_role("heading", name="Workspace assistant")).to_be_focused()
    page.get_by_role("button", name="Go to booking", exact=True).click()
    expect(page.get_by_role("heading", name="Book an appointment")).to_be_focused()
    if mobile:
        assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
        return

    day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=44)
    day += timedelta(days=day.weekday() == 6)
    page.get_by_label("Date", exact=True).fill(day.isoformat())
    page.get_by_role("button", name="Check availability").click()
    panel = page.get_by_role("region", name="Book an appointment")
    progress = panel.get_by_role("list", name="Booking progress")
    expect(progress.get_by_text("Choose a time")).to_have_attribute("aria-current", "step")
    panel.get_by_role("list", name="Available appointments").get_by_role("button").first.click()
    expect(progress.get_by_text("Review and confirm")).to_have_attribute("aria-current", "step")
    panel.get_by_label("Contact email").fill("customer-layout-test@example.test")
    panel.get_by_role("checkbox").check()
    panel.get_by_role("button", name="Review appointment").click()
    panel.get_by_role("button", name="Confirm booking").click()
    expect(panel.get_by_role("heading", name="Booking confirmed")).to_be_visible()
    current = page.locator(".customer-current-booking")
    expect(current.get_by_text("Confirmed", exact=True)).to_be_visible()
    current.get_by_role("button", name="View appointment").click()
    expect(page.get_by_role("heading", name="Your appointments")).to_be_focused()
    expect(page.get_by_role("region", name="Your appointments").get_by_role("button", name="View appointment")).to_be_visible()
    screenshot(page.locator(".customer-workspace"), "NEXUS Customer Booking.png")


def main():
    base = os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:8015")
    channel = os.getenv("NEXUS_BROWSER_CHANNEL")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**({"channel": channel} if channel else {}))
        try:
            for mobile in (False, True):
                options = ({"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
                           if mobile else {"viewport": {"width": 1440, "height": 900}})
                verify_graph(browser.new_page(**options), base, mobile=mobile)
                verify_customer(browser.new_page(**options), base, mobile=mobile)
        finally:
            browser.close()
    print("PASS all interactive Grapht destinations, customer entry points, booking confirmation and mobile layout")


if __name__ == "__main__":
    main()
