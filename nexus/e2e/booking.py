"""Verify the public and staff workflow against running NEXUS services."""
from datetime import datetime, timedelta
import os
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

PACKS = (
    ("auto", "Cobalt Bay Motor Works", "Asia/Kolkata", "Oil and filter service"),
    ("hospitality", "Ivory Quay Guesthouse", "Europe/London", "Guesthouse tour"),
)


def verify(page, base, password, screenshots):
    for slug, workspace, timezone, service in PACKS:
        page.goto(base)
        page.get_by_role("button", name="Customer", exact=True).click()
        expect(page.get_by_label("Demo workspace")).to_be_visible()
        page.get_by_label("Demo workspace").select_option(slug)
        expect(page.get_by_role("heading", name=workspace, exact=True)).to_be_visible()
        page.get_by_role("button", name="Start booking").click()
        page.get_by_label("Service", exact=True).select_option(label=f"{service} · {60 if slug == 'auto' else 45} min")
        target = datetime.now(ZoneInfo(timezone)).date() + timedelta(days=2)
        if slug == "auto" and target.weekday() == 6:
            target += timedelta(days=1)
        page.get_by_label("Date", exact=True).fill(str(target))
        page.get_by_role("button", name="Check availability").click()
        page.get_by_role("button", name="Select", exact=False).first.click()
        page.get_by_role("textbox", name="Contact email").fill(f"browser-{uuid4().hex[:8]}@example.test")
        page.get_by_role("checkbox").check()
        page.get_by_role("button", name="Review appointment").click()
        expect(page.get_by_role("heading", name="Confirm appointment")).to_be_visible()
        with page.expect_response(lambda response: "/confirmations/" in response.url and
                                  response.request.method == "POST") as confirmation:
            page.get_by_role("button", name="Confirm booking").click()
        result = confirmation.value.json()
        assert confirmation.value.ok, result
        expect(page.get_by_text("Booking reference " + result["id"])).to_be_visible()
        if screenshots:
            page.screenshot(path=screenshots / f"{slug}-customer.png", full_page=True)

        page.reload()
        page.get_by_label("Demo workspace").select_option(slug)
        page.get_by_role("button", name="Staff", exact=True).click()
        page.get_by_label("Password").fill(password)
        page.get_by_role("button", name="Sign in").click()
        page.get_by_role("navigation", name="Staff workspace views").get_by_role("button", name="Schedule").click()
        with page.expect_response(lambda response: response.url.endswith("/bookings")) as refreshed:
            page.get_by_role("button", name="Refresh bookings").click()
        assert result["id"] in {booking["id"] for booking in refreshed.value.json()}
        expect(page.get_by_role("row").filter(has_text=service).first).to_be_visible()
        if screenshots:
            page.screenshot(path=screenshots / f"{slug}-staff.png", full_page=True)
        print(f"PASS {slug}: customer confirmed a booking and staff retrieved its ID after reload")


def main():
    password = os.environ.get("DEMO_STAFF_PASSWORD")
    if not password:
        raise SystemExit("Set DEMO_STAFF_PASSWORD for the seeded workspace")
    destination = os.environ.get("NEXUS_SCREENSHOTS_DIR")
    screenshots = Path(destination) if destination else None
    if screenshots:
        screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        channel = os.environ.get("NEXUS_BROWSER_CHANNEL")
        browser = playwright.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        try:
            verify(browser.new_page(viewport={"width": 1440, "height": 960}),
                   os.environ.get("NEXUS_WEB_URL", "http://127.0.0.1:5173"), password, screenshots)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
