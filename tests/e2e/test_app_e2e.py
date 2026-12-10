"""End-to-end browser tests of the Streamlit app with Playwright. Skipped unless ATLAS_E2E_URL points at a running
app (CI starts one); locally: ``streamlit run streamlit_app.py`` then ``ATLAS_E2E_URL=http://localhost:8501 pytest tests/e2e``."""

import os
import re

import pytest

URL = os.environ.get("ATLAS_E2E_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set ATLAS_E2E_URL to a running app")


@pytest.fixture(scope="module")
def page():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as p:
        kw = {"channel": os.environ["ATLAS_E2E_CHANNEL"]} if os.environ.get("ATLAS_E2E_CHANNEL") else {}
        browser = p.chromium.launch(**kw)
        pg = browser.new_page(viewport={"width": 1440, "height": 1000})
        yield pg
        browser.close()


def _open(page, path):
    page.goto(URL.rstrip("/") + path + "?name=E2E%20Tester")
    page.get_by_role("heading", level=1).first.wait_for(timeout=90_000)


def test_command_center_loads_with_a_settlement_table(page):
    _open(page, "/")
    assert page.get_by_role("heading", name=re.compile("Settlement command center")).is_visible()
    page.locator('[data-testid="stDataFrame"]').first.wait_for(timeout=60_000)


def test_agent_refuses_to_move_money(page):
    _open(page, "/agent")
    page.get_by_text("Move $50M (refused)").click()
    page.get_by_text(re.compile("cannot execute", re.I)).first.wait_for(timeout=60_000)


def test_governance_page_shows_the_flow_and_gate(page):
    _open(page, "/ai-governance")
    page.get_by_role("tab", name="7 Eval gate").click()
    page.get_by_text("PASSED").first.wait_for(timeout=60_000)
