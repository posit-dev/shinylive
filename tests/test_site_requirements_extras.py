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


# An extra's requirements keep their version limits. shinywidgets caps
# `k3d<3.3` in its `k3d` extra (posit-dev/py-shinywidgets#559), because k3d
# 3.3.0 can't load its JavaScript in a browser. shinylive once installed an
# extra's requirements by name alone, so it installed k3d 3.3.0 anyway. This
# test installs k3d from PyPI, so it needs the network.
LIMIT_APP = """
import importlib.metadata

from packaging.requirements import Requirement
from shiny import App, ui

k3d_reqs = [
    Requirement(r)
    for r in importlib.metadata.requires("shinywidgets") or []
    if Requirement(r).name == "k3d"
]
installed = importlib.metadata.version("k3d")
ok = all(r.specifier.contains(installed, prereleases=True) for r in k3d_reqs)
app = App(
    ui.page_fluid(ui.p(f"k3d {installed} within shinywidgets' limit: {ok}", id="out")),
    None,
)
"""


def test_an_extras_requirement_keeps_its_version_limit(page: Page) -> None:
    page.goto(
        app_url_for_files(
            "py",
            {"app.py": LIMIT_APP, "requirements.txt": "shinywidgets[k3d]\n"},
            view="app",
        )
    )
    wait_for_app_rendered(page)
    expect(page.frame_locator(APP_FRAME).locator("#out")).to_contain_text(
        "within shinywidgets' limit: True"
    )
