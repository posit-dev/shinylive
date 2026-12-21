"""Extras named in a Python app's requirements.txt.

Python packaging treats `charset_normalizer`, `charset-normalizer` and
`Charset.Normalizer` as one extra name (PEP 685). shinylive once compared the
names exactly as written, so `shinywidgets[embedding_atlas]` stopped the app with
"Invalid extras" because shinywidgets lists that extra as `embedding-atlas`.

beautifulsoup4 lists an extra `charset-normalizer`, and both packages ship with
Pyodide, so the name tests need no network. The version-limit and k3d tests
below install k3d from PyPI.
"""

from __future__ import annotations

import threading
import zipfile
from functools import partial
from typing import Iterator

import pytest
from playwright.sync_api import Locator, Page
from playwright.sync_api import expect

from shinylive_app import APP_FRAME, app_url_for_files, wait_for_app_rendered
from static_server import QuietHandler, StaticServer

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


# An extra's requirements keep their version limits. shinylive once installed
# an extra's requirements by name alone, so shinywidgets' `k3d<3.3` cap
# (posit-dev/py-shinywidgets#559) did not stop k3d 3.3.0. shinywidgets has
# since lifted that cap, so the test brings its own: a small wheel, `capdemo`,
# whose `k3d` extra asks for `k3d<3.3`. k3d's newest release is past 3.3, so
# dropping the limit installs a k3d outside it. The wheel is served from a
# second local server; k3d comes from PyPI, so this test needs the network.
CAPDEMO_METADATA = """\
Metadata-Version: 2.1
Name: capdemo
Version: 1.0
Provides-Extra: k3d
Requires-Dist: k3d<3.3; extra == "k3d"
"""


class _CorsHandler(QuietHandler):
    """The app page is cross-origin to this server and uses COEP `require-corp`."""

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
        super().end_headers()


@pytest.fixture(scope="module")
def capdemo_wheel_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    root = tmp_path_factory.mktemp("capdemo")
    name = "capdemo-1.0-py3-none-any.whl"
    with zipfile.ZipFile(root / name, "w") as whl:
        whl.writestr("capdemo/__init__.py", "")
        whl.writestr("capdemo-1.0.dist-info/METADATA", CAPDEMO_METADATA)
        whl.writestr(
            "capdemo-1.0.dist-info/WHEEL",
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\n"
            "Tag: py3-none-any\n",
        )
        whl.writestr("capdemo-1.0.dist-info/RECORD", "")
    server = StaticServer(
        ("127.0.0.1", 0), partial(_CorsHandler, directory=str(root))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/{name}"
    finally:
        server.shutdown()
        server.server_close()


LIMIT_APP = """
import importlib.metadata

from packaging.requirements import Requirement
from shiny import App, ui

k3d_reqs = [
    Requirement(r)
    for r in importlib.metadata.requires("capdemo") or []
    if Requirement(r).name == "k3d"
]
installed = importlib.metadata.version("k3d")
ok = bool(k3d_reqs) and all(
    r.specifier.contains(installed, prereleases=True) for r in k3d_reqs
)
app = App(
    ui.page_fluid(ui.p(f"k3d {installed} within capdemo's limit: {ok}", id="out")),
    None,
)
"""


def test_an_extras_requirement_keeps_its_version_limit(
    page: Page, capdemo_wheel_url: str
) -> None:
    # The first line installs capdemo from its URL; on the second, shinylive's
    # own code has to find the extra's requirements and install them.
    page.goto(
        app_url_for_files(
            "py",
            {
                "app.py": LIMIT_APP,
                "requirements.txt": f"{capdemo_wheel_url}\ncapdemo[k3d]\n",
            },
            view="app",
        )
    )
    wait_for_app_rendered(page)
    expect(page.frame_locator(APP_FRAME).locator("#out")).to_contain_text(
        "within capdemo's limit: True"
    )


# The bundled shinywidgets no longer caps k3d below 3.3 (posit-dev/py-
# shinywidgets#562): k3d 3.3.1 fixed the bundle that 3.3.0 could not load
# (K3D-tools/K3D-jupyter#587). Installs k3d from PyPI, so it needs the network.
K3D_APP = """
import importlib.metadata

from packaging.version import Version
from shiny import App, ui

installed = importlib.metadata.version("k3d")
ok = Version(installed) >= Version("3.3.1")
app = App(ui.page_fluid(ui.p(f"k3d {installed} is 3.3.1 or newer: {ok}", id="out")), None)
"""


def test_shinywidgets_k3d_extra_installs_k3d_3_3_1_or_newer(page: Page) -> None:
    page.goto(
        app_url_for_files(
            "py",
            {"app.py": K3D_APP, "requirements.txt": "shinywidgets[k3d]\n"},
            view="app",
        )
    )
    wait_for_app_rendered(page)
    expect(page.frame_locator(APP_FRAME).locator("#out")).to_contain_text(
        "is 3.3.1 or newer: True"
    )
