"""Check the real local model through the browser's streamed chat path."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    channel = os.getenv("NEXUS_BROWSER_CHANNEL")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 960})
            page.goto(os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:5173"))
            expect(page.get_by_text("Local AI configured", exact=False)).to_be_visible()
            page.get_by_role("button", name="Start booking").click()
            expect(page.get_by_text("Local AI ·", exact=False)).to_be_visible()
            question = "Is the local shuttle complimentary, and what distance does the shuttle cover?"
            page.get_by_role("textbox", name="Message", exact=True).fill(question)
            with page.expect_response(lambda response: response.url.endswith("/messages/stream")) as streamed:
                page.get_by_role("button", name="Send message", exact=True).click()
            assert streamed.value.headers["content-type"].startswith("text/event-stream")
            expect(page.get_by_text("A complimentary local shuttle operates", exact=False)).to_be_visible(timeout=35000)
            expect(page.get_by_text("Service policies · Shuttle and parking · version 2", exact=True)).to_be_visible()
            destination = os.getenv("NEXUS_SCREENSHOTS_DIR")
            if destination:
                target = Path(destination)
                target.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=target / "auto-grounded-chat.png", full_page=True)
            print("PASS live provider streamed the verified published source in the browser")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
