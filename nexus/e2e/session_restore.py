"""Verify that sign-ins, bookings in progress and the open page survive a browser reload."""
from datetime import datetime, timedelta
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
INVALID_TOKEN = "x" * 43


def sign_in(page):
    page.get_by_role("button", name="Staff", exact=True).click()
    page.get_by_label("Password").fill(os.environ["DEMO_STAFF_PASSWORD"])
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("navigation", name="Staff workspace views")).to_be_visible()


def staff_page(page, name):
    return page.get_by_role("navigation", name="Staff workspace views").get_by_role("button", name=name)


def replace_token(page, key, field):
    """Swap the stored credential for one the server rejects, as if it had expired."""
    page.evaluate("""([key, field, token]) => {
        const saved = JSON.parse(sessionStorage.getItem(key));
        if (field === "session") saved.session.access_token = token; else saved.token = token;
        sessionStorage.setItem(key, JSON.stringify(saved));
    }""", [key, field, INVALID_TOKEN])


def staff_reload(page, base):
    page.goto(base)
    page.get_by_label("Demo workspace").select_option("hospitality")
    sign_in(page)
    staff_page(page, "Inbox").click()
    page.reload()
    expect(staff_page(page, "Inbox")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_label("Demo workspace")).to_have_value("hospitality")
    expect(page.get_by_role("heading", name="Inbox")).to_be_visible()

    page.get_by_label("Demo workspace").select_option("auto")
    expect(page.get_by_role("heading", name="Staff sign-in")).to_be_visible()
    page.get_by_label("Demo workspace").select_option("hospitality")
    expect(staff_page(page, "Inbox")).to_be_visible()


def staff_unavailable(page):
    page.route("**/api/v1/staff/me", lambda route: route.fulfill(status=503, json={"detail": "Database request failed"}))
    page.reload()
    expect(page.get_by_text("Your staff workspace could not be reopened.")).to_be_visible()
    page.unroute("**/api/v1/staff/me")
    page.get_by_role("button", name="Try again").click()
    expect(staff_page(page, "Inbox")).to_be_visible()


def staff_expiry(page):
    page.route("**/api/v1/conversations*", lambda route: route.fulfill(status=401, json={"detail": "Valid session required"}))
    page.get_by_role("button", name="Refresh inbox").click()
    expect(page.get_by_text("Your sign-in has ended. Sign in again to continue.")).to_be_visible()
    page.unroute("**/api/v1/conversations*")
    sign_in(page)
    replace_token(page, "nexus.staff.hospitality", "token")
    page.reload()
    expect(page.get_by_text("Your sign-in has ended. Sign in again to continue.")).to_be_visible()


def staff_sign_out(page):
    sign_in(page)
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("heading", name="Staff sign-in")).to_be_visible()
    assert page.evaluate("sessionStorage.getItem('nexus.staff.hospitality')") is None
    page.reload()
    expect(page.get_by_role("heading", name="Staff sign-in")).to_be_visible()


def customer_reload(page, base):
    page.goto(base)
    page.get_by_label("Demo workspace").select_option("auto")
    page.get_by_role("button", name="Start booking").click()
    day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=6)
    day += timedelta(days=day.weekday() == 6)
    page.get_by_label("Date", exact=True).fill(day.isoformat())
    page.get_by_role("button", name="Check availability").click()
    page.get_by_role("list", name="Available appointments").get_by_role("button").first.click()
    page.get_by_label("Contact email").fill("reload-browser@example.test")
    page.get_by_role("checkbox").check()
    page.get_by_role("button", name="Review appointment").click()
    expect(page.get_by_role("heading", name="Confirm appointment")).to_be_visible()

    page.reload()
    expect(page.get_by_role("heading", name="Confirm appointment")).to_be_visible()
    with page.expect_response(lambda response: "/confirmations/" in response.url) as confirmed:
        page.get_by_role("button", name="Confirm booking").click()
    assert confirmed.value.ok, confirmed.value.json()
    expect(page.get_by_role("heading", name="Booking confirmed")).to_be_visible()

    page.reload()
    appointments = page.get_by_role("region", name="Your appointments")
    expect(appointments.get_by_role("button", name="View appointment")).to_have_count(1)
    expect(page.get_by_role("heading", name="Confirm appointment")).to_have_count(0)


def customer_expiry(page):
    replace_token(page, "nexus.customer.auto", "session")
    page.reload()
    expect(page.get_by_text("Your booking session has ended.", exact=False)).to_be_visible()
    page.get_by_role("button", name="Start booking").click()
    expect(page.get_by_role("heading", name="Book an appointment")).to_be_visible()


def recovery_reload(page, base):
    """Email is not sent here, so the code check answers with a real session from the API."""
    started = page.request.post(base + "/api/v1/public/sessions", data={"workspace": "auto"})
    assert started.ok, started.text()
    page.route("**/api/v1/public/booking-recovery/requests", lambda route: route.fulfill(status=202, json={}))
    page.route("**/api/v1/public/booking-recovery/verifications", lambda route: route.fulfill(json=started.json()))
    page.goto(base)
    page.get_by_role("button", name="Find my bookings").click()
    page.get_by_label("Email address").fill("reload-browser@example.test")
    page.get_by_role("button", name="Send verification code").click()
    page.get_by_label("Verification code").fill(INVALID_TOKEN)
    page.get_by_role("button", name="Verify email").click()
    recovered = page.get_by_role("region", name="Recovered bookings")
    expect(recovered).to_be_visible()
    page.reload()
    expect(recovered).to_be_visible()
    replace_token(page, "nexus.recovery.auto", "session")
    page.reload()
    expect(page.get_by_text("Your verified session has ended.", exact=False)).to_be_visible()
    page.get_by_role("button", name="Close").click()
    page.reload()
    expect(page.get_by_role("button", name="Start booking")).to_be_visible()
    expect(page.get_by_role("heading", name="Find your bookings")).to_have_count(0)


def email_link_reload(page, base):
    page.goto(base + "/#reminder=" + INVALID_TOKEN + "&workspace=auto&action=cancel")
    heading = page.get_by_role("heading", name="Review your appointment")
    expect(heading).to_be_visible()
    assert "#" not in page.url
    page.reload()
    expect(heading).to_be_visible()
    page.get_by_role("button", name="Back to workspace").click()
    page.reload()
    expect(page.get_by_role("button", name="Start booking")).to_be_visible()
    expect(heading).to_have_count(0)


def main():
    base = os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:5173")
    channel = os.getenv("NEXUS_BROWSER_CHANNEL")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**({"channel": channel} if channel else {}))
        try:
            staff = browser.new_page(viewport={"width": 1440, "height": 960})
            staff_reload(staff, base)
            staff_unavailable(staff)
            staff_expiry(staff)
            staff_sign_out(staff)
            print("PASS staff sign-in, workspace and page survive a reload, and expiry returns to sign-in")
            customer = browser.new_page(viewport={"width": 1440, "height": 960})
            customer_reload(customer, base)
            customer_expiry(customer)
            print("PASS customer hold and bookings survive a reload, and expiry offers a new session")
            recovery_reload(browser.new_page(), base)
            email_link_reload(browser.new_page(), base)
            print("PASS verified bookings and email links survive a reload until they are closed")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
