"""Extras named in a Python app's requirements.txt.

Python packaging treats `charset_normalizer`, `charset-normalizer` and
`Charset.Normalizer` as one extra name (PEP 685). shinylive once compared the
names exactly as written, so `shinywidgets[embedding_atlas]` stopped the app with
"Invalid extras" because shinywidgets lists that extra as `embedding-atlas`.

beautifulsoup4 lists an extra `charset-normalizer`, and both packages ship with
Pyodide, so these tests need no network.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Locator, Page
from playwright.sync_api import expect

from shinylive_app import APP_FRAME, app_url_for_files, wait_for_app_rendered

pytestmark = pytest.mark.site

APP = """
import importlib.util

from shiny import App, ui

found = importlib.util.find_spec("charset_normalizer") is not None
app = App(ui.page_fluid(ui.p(f"charset_normalizer installed: {found}", id="out")), None)
"""


def charset_normalizer_status(page: Page, requirements: str) -> Locator:
    page.goto(
        app_url_for_files(
            "py", {"app.py": APP, "requirements.txt": requirements}, view="app"
        )
    )
    wait_for_app_rendered(page)
    return page.frame_locator(APP_FRAME).locator("#out")


def test_without_the_extra_it_is_not_installed(page: Page) -> None:
    out = charset_normalizer_status(page, "beautifulsoup4\n")
    expect(out).to_have_text("charset_normalizer installed: False")


@pytest.mark.parametrize(
    "extra", ["charset-normalizer", "charset_normalizer", "Charset.Normalizer"]
)
def test_an_extra_matches_in_any_spelling(page: Page, extra: str) -> None:
    # The first line installs the package; on the second, shinylive's own code
    # has to find and install the extra's requirements.
    out = charset_normalizer_status(page, f"beautifulsoup4\nbeautifulsoup4[{extra}]\n")
    expect(out).to_have_text("charset_normalizer installed: True")
