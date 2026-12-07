"""Files a Python app serves from an HTML dependency.

Shiny serves each dependency under `lib/<name>-<version>/`. In Pyodide, Shiny's
StaticFiles removed that prefix with a regex, so a version with a `+`, such as the
`+g<sha>` of a dev build, made every file of that dependency return 404.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from shinylive_app import APP_FRAME, app_url_for_files, wait_for_app_rendered

pytestmark = pytest.mark.site

APP = """
from pathlib import Path

from htmltools import HTMLDependency
from shiny import App, ui

dep = HTMLDependency(
    "plusdep",
    "1.0+local",
    source={"subdir": str(Path(__file__).parent)},
    script={"src": "plusdep.js"},
)

app = App(ui.page_fluid(dep, ui.div("not loaded", id="out")), None)
"""

SCRIPT = """
window.addEventListener("DOMContentLoaded", () => {
  document.getElementById("out").textContent = "loaded";
});
"""


def test_a_dependency_with_a_plus_in_its_version_loads(page: Page) -> None:
    page.goto(
        app_url_for_files("py", {"app.py": APP, "plusdep.js": SCRIPT}, view="app")
    )
    wait_for_app_rendered(page)

    frame = page.frame_locator(APP_FRAME)
    expect(frame.locator('script[src="lib/plusdep-1.0+local/plusdep.js"]')).to_have_count(
        1
    )
    expect(frame.locator("#out")).to_have_text("loaded")
