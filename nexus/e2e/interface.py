"""Check the redesigned desktop and mobile NEXUS interface in a real browser."""
import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def verify(browser, base, output):
    desktop = browser.new_page(viewport={"width": 1440, "height": 920})
    desktop.goto(base)
    expect(desktop.get_by_role("heading", name="Cobalt Bay Motor Works")).to_be_visible()
    desktop.keyboard.press("Tab")
    expect(desktop.get_by_role("link", name="Skip to content")).to_be_focused()
    desktop.get_by_role("heading", name="Cobalt Bay Motor Works").click()
    if output:
        desktop.screenshot(path=output / "customer.png", full_page=True)

    desktop.get_by_role("button", name="Staff", exact=True).click()
    desktop.get_by_label("Password").fill(os.environ["DEMO_STAFF_PASSWORD"])
    desktop.get_by_role("button", name="Sign in").click()
    navigation = desktop.get_by_role("navigation", name="Staff workspace views")
    expect(navigation.get_by_role("button", name="Today")).to_have_attribute("aria-pressed", "true")
    expect(desktop.get_by_role("contentinfo")).to_have_count(0)
    if output:
        desktop.screenshot(path=output / "staff.png", full_page=True)
    navigation.get_by_role("button", name="Analytics").click()
    expect(desktop.get_by_role("heading", name="Analytics and evaluation")).to_be_visible()
    expect(desktop.get_by_role("meter", name="New enquiries")).to_be_visible()
    if output:
        desktop.screenshot(path=output / "analytics.png", full_page=True)

    mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    mobile.goto(base)
    mobile.get_by_label("Demo workspace").select_option("hospitality")
    expect(mobile.get_by_role("heading", name="Ivory Quay Guesthouse")).to_be_visible()
    assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    if output:
        mobile.screenshot(path=output / "mobile.png", full_page=True)
    mobile.get_by_role("button", name="Ask a question").click()
    expect(mobile.get_by_role("heading", name="Workspace assistant")).to_be_focused()
    expect(mobile.get_by_label("Message")).to_be_visible()
    mobile.get_by_role("button", name="Go to booking").click()
    expect(mobile.get_by_role("heading", name="Book an appointment")).to_be_focused()
    assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")


def main():
    destination = os.getenv("NEXUS_DESIGN_SCREENSHOTS")
    output = Path(destination) if destination else None
    if output:
        output.mkdir(parents=True, exist_ok=True)
    channel = os.getenv("NEXUS_BROWSER_CHANNEL")
    with sync_playwright() as playwright:
        options = {"channel": channel} if channel else {}
        browser = playwright.chromium.launch(**options)
        try:
            verify(browser, os.getenv("NEXUS_WEB_URL", "http://127.0.0.1:5173"), output)
        finally:
            browser.close()
    print("PASS desktop navigation, staff analytics, keyboard focus, and mobile workspace layout")


if __name__ == "__main__":
    main()
