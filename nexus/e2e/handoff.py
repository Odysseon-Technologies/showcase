"""Verify real customer-to-staff handoff and paused assistant in Edge or Chromium."""
import os
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def run(page, base, password, screenshots):
    marker = uuid4().hex[:8]
    question = "Could staff review my warranty request " + marker + "?"
    staff_reply = "A staff member will review your request " + marker + "."
    page.goto(base)
    page.get_by_label("Demo workspace").select_option("auto")
    page.get_by_role("button", name="Start booking").click()
    page.get_by_role("textbox", name="Message", exact=True).fill(question)
    page.get_by_role("button", name="Send message", exact=True).click()
    expect(page.get_by_text("Your conversation is waiting for staff.")).to_be_visible()
    page.get_by_role("button", name="Staff", exact=True).click()
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("button", name="Inbox", exact=True).click()
    page.get_by_role("button").filter(has_text=question).click()
    page.get_by_role("button", name="Take over", exact=True).click()
    expect(page.get_by_text("Staff handling · admin.auto@example.test", exact=True)).to_be_visible()
    page.get_by_role("textbox", name="Staff reply").fill(staff_reply)
    page.get_by_role("button", name="Send staff reply").click()
    expect(page.get_by_role("list", name="Staff conversation").get_by_text(staff_reply, exact=True)).to_be_visible()
    if screenshots:
        page.screenshot(path=screenshots / "auto-inbox.png", full_page=True)
    page.get_by_role("button", name="Customer", exact=True).click()
    expect(page.get_by_role("list", name="Conversation", exact=True).get_by_text(staff_reply, exact=True)).to_be_visible(timeout=10_000)
    expect(page.get_by_text("A staff member is handling your conversation.")).to_be_visible()
    with page.expect_response(lambda response: response.url.endswith(("/messages", "/messages/stream")) and
                              response.request.method == "POST") as posted:
        page.get_by_role("textbox", name="Message", exact=True).fill("Thank you " + marker)
        page.get_by_role("button", name="Send message", exact=True).click()
    assert posted.value.ok
    thread = page.get_by_role("list", name="Conversation", exact=True)
    expect(thread.get_by_text("Thank you " + marker, exact=True)).to_be_visible(timeout=10_000)
    expect(thread.get_by_role("listitem")).to_have_count(3)
    expect(page.get_by_text("A staff member is handling your conversation.")).to_be_visible()

    if screenshots:
        page.screenshot(path=screenshots / "auto-handoff.png", full_page=True)
    print("PASS customer handoff persisted, staff reply arrived and assistant stayed paused")


def main():
    password = os.environ.get("DEMO_STAFF_PASSWORD")
    if not password:
        raise SystemExit("Set DEMO_STAFF_PASSWORD")
    destination = os.environ.get("NEXUS_SCREENSHOTS_DIR")
    screenshots = Path(destination) if destination else None
    if screenshots:
        screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        channel = os.environ.get("NEXUS_BROWSER_CHANNEL")
        browser = playwright.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        try:
            run(browser.new_page(viewport={"width": 1440, "height": 960}),
                os.environ.get("NEXUS_WEB_URL", "http://127.0.0.1:5173"), password, screenshots)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
