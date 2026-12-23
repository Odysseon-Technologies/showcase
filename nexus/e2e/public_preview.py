"""Smoke test the public HTTPS preview through its published URL."""
import os
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from playwright.sync_api import expect, sync_playwright


def main():
    url = os.environ["NEXUS_PUBLIC_URL"]
    assert urlsplit(url).scheme == "https"
    with httpx.Client(base_url=url, timeout=15, trust_env=False) as http:
        assert http.get("/").status_code == 200
        assert http.get("/api/v1/staff/me").status_code == 404
        assert http.post("/api/v1/auth/login", json={}).status_code == 404
        assert http.get("/docs").status_code == 404
        assert http.get("/", headers={"Origin": "https://unapproved.example.test"}).status_code == 403
        packs = http.get("/api/v1/demo/workspaces").raise_for_status().json()
        assert {pack["slug"] for pack in packs} == {"auto", "hospitality"}
        model = http.get("/api/v1/model-status").raise_for_status().json()
    with sync_playwright() as playwright:
        args = {"channel": os.environ["NEXUS_BROWSER_CHANNEL"]} if os.getenv("NEXUS_BROWSER_CHANNEL") else {}
        browser = playwright.chromium.launch(**args)
        try:
            for pack in packs:
                page = browser.new_page()
                page.goto(url)
                expect(page.get_by_text("Public synthetic preview")).to_be_visible()
                assert page.get_by_role("button", name="Staff", exact=True).count() == 0
                page.get_by_label("Demo workspace").select_option(pack["slug"])
                page.get_by_role("button", name="Start booking").click()
                if model["status"] == "configured":
                    choices = page.get_by_label("Sample question")
                    expect(choices.locator("option")).to_have_count(4)
                    choices.select_option(index=1)
                    page.get_by_role("button", name="Send message").click()
                    expect(page.get_by_role("list", name="Answer sources")).to_be_visible(timeout=35000)
                day = datetime.now(ZoneInfo(pack["timezone"])).date() + timedelta(days=2)
                if pack["slug"] == "auto" and day.weekday() == 6:
                    day += timedelta(days=1)
                page.get_by_label("Date", exact=True).fill(day.isoformat())
                page.get_by_role("button", name="Check availability").click()
                page.get_by_role("button", name="Select", exact=False).first.click()
                expect(page.get_by_text("Demo contact · visitor@example.test", exact=True)).to_be_visible()
                page.get_by_role("checkbox").check()
                page.get_by_role("button", name="Review appointment").click()
                page.get_by_role("button", name="Confirm booking").click()
                expect(page.get_by_role("heading", name="Booking confirmed")).to_be_visible()
                print(f"PASS {pack['slug']}: public HTTPS booking and customer-only boundary")
                page.close()
        finally:
            browser.close()
    print("Live cited answers passed in both workspaces." if model["status"] == "configured"
          else "Model is disabled. Both booking workflows passed.")


if __name__ == "__main__":
    main()
