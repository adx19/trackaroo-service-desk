"""Browser smoke test of /app against a running agent (docker compose up) with at least one ticket.

Never submits a thread, so it spends no LLM quota. Skipped when the agent or Chromium is not available.
Run: PLAYWRIGHT_BROWSERS_PATH=0 pytest -m browser
"""

import os

import pytest
import requests

BASE = os.environ.get("COCKPIT_URL", "http://localhost:8000")
pytestmark = pytest.mark.browser


def agent_with_tickets() -> bool:
    try:
        return bool(requests.get(f"{BASE}/api/tickets", timeout=2).json())
    except (requests.RequestException, ValueError):
        return False


@pytest.fixture(scope="module")
def page():  # type: ignore[no-untyped-def]
    if not agent_with_tickets():
        pytest.skip("agent not running or queue empty")
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as e:  # noqa: BLE001 - browsers not installed
            pytest.skip(f"chromium unavailable: {e}")
        pg = browser.new_page(viewport={"width": 1440, "height": 900})
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{BASE}/app/")
        pg.wait_for_selector(".row")
        yield pg, errors
        browser.close()


def test_keyboard_opens_a_ticket(page) -> None:  # type: ignore[no-untyped-def]
    pg, errors = page
    pg.keyboard.press("j")
    pg.wait_for_selector("#ticket-body:not([hidden])")
    assert pg.locator(".row[aria-current=true]").count() == 1
    assert pg.locator("#fields dt").count() == 11
    assert "t=" in pg.url
    assert not errors


def test_handover_toggles_and_back(page) -> None:  # type: ignore[no-untyped-def]
    pg, _ = page
    pg.keyboard.press("h")
    pg.wait_for_selector("#handover[aria-pressed=true]")
    assert pg.locator("#verdict .verdict-title").inner_text() == "You are handling this"
    pg.keyboard.press("h")
    pg.wait_for_selector("#handover[aria-pressed=false]")


def test_process_dialog_lists_samples(page) -> None:  # type: ignore[no-untyped-def]
    pg, errors = page
    pg.keyboard.press("n")
    pg.wait_for_selector("#process[open]")
    pg.wait_for_function("document.querySelectorAll('#sample option').length > 50")
    pg.keyboard.press("Escape")
    assert not errors
