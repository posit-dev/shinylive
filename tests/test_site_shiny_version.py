"""Pinning shiny to a bundled version: startup on the right lock, the fallback
when a lock is missing, the warning for pins outside the window, and an export
that includes one version under the default name.

The app shows the version the engine really loaded, so every assertion is on
`shiny.__version__` (or `packageVersion("shiny")`) as rendered in the iframe.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from pathlib import Path

import lzstring
import pytest
from playwright.sync_api import ConsoleMessage, Page, expect

from shinylive_app import (
    APP_FRAME,
    MOD_KEY,
    app_url_for_files,
    example_app_titles,
    is_benign_console_error,
    site_url,
    terminal_text,
    wait_for_app_rendered,
    wait_until,
)

pytestmark = pytest.mark.site

VERSIONS = json.loads(
    (Path(__file__).resolve().parent.parent / "shiny_versions.json").read_text()
)
PY_MINORS = VERSIONS["python"]
NEWEST_PY = next(iter(PY_MINORS.values()))
OLDEST_PY = list(PY_MINORS.values())[-1]

# Tests that pick, pin or fall back between two Python shiny versions. A build
# that lists only the bundled py-shiny has nothing to switch to.
needs_two_python_versions = pytest.mark.skipif(
    len(PY_MINORS) < 2, reason="shiny_versions.json lists one Python shiny version"
)

VERSION_APP_PY = """from shiny import App, ui
import shiny

app_ui = ui.page_fluid(ui.h1(shiny.__version__, id="version"))


def server(input, output, session):
    pass


app = App(app_ui, server)
"""


def py_files(pin: str | None) -> dict[str, str]:
    files = {"app.py": VERSION_APP_PY}
    if pin is not None:
        files["requirements.txt"] = f"{pin}\n"
    return files


def expect_running_version(page: Page, exact: str) -> None:
    wait_for_app_rendered(page)
    expect(page.frame_locator(APP_FRAME).locator("#version")).to_have_text(exact)


def collect_console_errors(page: Page) -> list[tuple[str, str]]:
    """Console errors from here on, as `(url, text)`, for tests that opt out of
    conftest's fail_on_page_errors.

    A lock probe that finds nothing is a 404, which Chromium reports on the
    console as "Failed to load resource". The tests that provoke one take this
    list and assert that the probe is the only error. The predicate shared with
    fail_on_page_errors forgives the same noise that fixture forgives.
    """
    errors: list[tuple[str, str]] = []

    def collect(message: ConsoleMessage) -> None:
        if message.type == "error" and not is_benign_console_error(message):
            errors.append((message.location["url"], message.text))

    page.on("console", collect)
    page.on("pageerror", lambda error: errors.append(("", str(error))))
    return errors


def expect_only_the_probe_failed(errors: list[tuple[str, str]], path: str) -> None:
    assert errors, f"expected the probe for {path} to fail on the console"
    assert all(
        url.endswith(path) and text.startswith("Failed to load resource")
        for url, text in errors
    ), errors


def expect_only_the_lock_probe_failed(
    errors: list[tuple[str, str]], minor: str
) -> None:
    expect_only_the_probe_failed(errors, f"/pyodide-lock-shiny-{minor}.json")


def expect_only_the_image_probe_failed(
    errors: list[tuple[str, str]], minor: str
) -> None:
    expect_only_the_probe_failed(errors, f"/webr/shiny-{minor}/library.data.gz")


@pytest.mark.parametrize("minor", list(PY_MINORS))
def test_each_bundled_python_version_runs(page: Page, minor: str) -> None:
    exact = PY_MINORS[minor]
    page.goto(app_url_for_files("py", py_files(f"shiny=={exact}")))
    expect_running_version(page, exact)
    assert "requested shiny" not in terminal_text(page)


def test_an_unpinned_python_app_runs_the_newest(page: Page) -> None:
    page.goto(app_url_for_files("py", py_files(None)))
    expect_running_version(page, NEWEST_PY)


@needs_two_python_versions
def test_a_pin_to_an_older_patch_reports_the_patch_it_runs(page: Page) -> None:
    # The oldest minor's exact version with its patch number changed. Every
    # bundled minor has exactly one patch, so this never matches.
    major, minor, patch = OLDEST_PY.split(".")
    requested = f"{major}.{minor}.{int(patch) + 7}"
    page.goto(app_url_for_files("py", py_files(f"shiny=={requested}")))
    expect_running_version(page, OLDEST_PY)
    assert f"requested shiny {requested}, running {OLDEST_PY}" in terminal_text(page)


def test_a_pin_outside_the_window_runs_the_closest_and_warns(page: Page) -> None:
    page.goto(app_url_for_files("py", py_files("shiny==0.1.0")))
    expect_running_version(page, OLDEST_PY)
    assert "shiny 0.1.0 is outside the bundled versions" in terminal_text(page)


@needs_two_python_versions
@pytest.mark.allow_page_errors
def test_a_missing_lock_falls_back_to_the_newest_with_a_warning(page: Page) -> None:
    oldest_minor = list(PY_MINORS)[-1]
    errors = collect_console_errors(page)
    # The runtime probes the per-version lock with a HEAD request; a 404 is
    # what an export without that version looks like.
    page.route(
        f"**/pyodide-lock-shiny-{oldest_minor}.json",
        lambda r: r.fulfill(status=404, body=""),
    )
    page.goto(app_url_for_files("py", py_files(f"shiny=={OLDEST_PY}")))
    expect_running_version(page, NEWEST_PY)
    assert f"requested shiny {OLDEST_PY}, running {NEWEST_PY}" in terminal_text(page)
    expect_only_the_lock_probe_failed(errors, oldest_minor)


@needs_two_python_versions
@pytest.mark.allow_page_errors
def test_an_export_of_an_app_pinned_to_a_release_version_runs_the_bundled_one(
    page: Page, exported_app: Callable[..., str]
) -> None:
    # An export carries only the bundled shiny; the older versions are the
    # Pyodide folders of earlier releases, which only the site has.
    oldest_minor = list(PY_MINORS)[-1]
    errors = collect_console_errors(page)
    warnings: list[str] = []

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "warning" and "requested shiny" in message.text:
            warnings.append(message.text)

    page.on("console", on_console)
    url = exported_app(py_files(f"shiny=={OLDEST_PY}"), name="pinned")
    page.goto(url)
    expect_running_version(page, NEWEST_PY)
    wait_until(
        page,
        lambda: warnings
        == [f"[shinylive] requested shiny {OLDEST_PY}, running {NEWEST_PY}"],
        "the fallback warning",
    )
    expect_only_the_lock_probe_failed(errors, oldest_minor)


# Each release Pyodide folder loads stock packages from the jsDelivr CDN,
# except wheels with a .libs/ folder, which stay local. Each Pyodide version
# loads them its own way, so one release per Pyodide version is tested: the
# oldest one on it.
RELEASES = VERSIONS.get("python_releases") or {}
needs_a_python_release = pytest.mark.skipif(
    not RELEASES, reason="shiny_versions.json lists no earlier Python release"
)
RELEASE_PER_PYODIDE: dict[str, dict[str, str]] = {}
for _minor in sorted(RELEASES, key=lambda m: tuple(map(int, m.split(".")))):
    RELEASE_PER_PYODIDE.setdefault(RELEASES[_minor]["pyodide"], RELEASES[_minor])

PACKAGE_APP_PY = """from shiny import App, render, ui
{code}

app_ui = ui.page_fluid(ui.output_text("value"))


def server(input, output, session):
    @render.text
    def value():
        return str(result)


app = App(app_ui, server)
"""


@needs_a_python_release
@pytest.mark.parametrize("pyodide", list(RELEASE_PER_PYODIDE))
@pytest.mark.parametrize(
    "code, expected, wheel, on_cdn",
    [
        # numpy comes from the CDN.
        ("import numpy as np\nresult = int(np.arange(5).sum())", "10", "numpy-", True),
        # shapely is kept local: Pyodide 0.27 finds its .libs/ by file name.
        (
            "from shapely.geometry import box\nresult = box(0, 0, 2, 3).area",
            "6.0",
            "shapely-",
            False,
        ),
    ],
    ids=["numpy", "shapely"],
)
def test_a_release_loads_stock_packages(
    page: Page, pyodide: str, code: str, expected: str, wheel: str, on_cdn: bool
) -> None:
    release = RELEASE_PER_PYODIDE[pyodide]
    cdn_prefix = f"https://cdn.jsdelivr.net/pyodide/v{pyodide}/full/"
    local_part = f"/pyodide-{pyodide}/"
    urls: list[str] = []
    page.on("request", lambda request: urls.append(request.url))
    files = {
        "app.py": PACKAGE_APP_PY.format(code=code),
        "requirements.txt": f"shiny=={release['shiny']}\n",
    }
    page.goto(app_url_for_files("py", files))
    wait_for_app_rendered(page)
    expect(page.frame_locator(APP_FRAME).locator("#value")).to_have_text(expected)

    wheels = [u for u in urls if u.rsplit("/", 1)[-1].startswith(wheel)]
    assert wheels, f"no request for a {wheel}* wheel"
    for url in wheels:
        if on_cdn:
            assert url.startswith(cdn_prefix), url
        else:
            assert local_part in url and not url.startswith(cdn_prefix), url


PICKER = 'select[aria-label="Shiny version"]'
# The file tab list in FileTabs.tsx; each tab's name sits in .editor-filename.
REQUIREMENTS_TAB = (
    ".shinylive-editor .editor-files .editor-filename:has-text('requirements.txt')"
)
# Editor.tsx labels the button "Re-run app (<mod>-Shift-Enter)"; the modifier varies by platform.
RERUN_BUTTON = '.shinylive-editor button[aria-label^="Re-run app"]'


@needs_two_python_versions
def test_the_picker_switches_the_version_and_writes_the_pin(page: Page) -> None:
    page.goto(app_url_for_files("py", py_files(None)))
    expect_running_version(page, NEWEST_PY)
    expect(page.locator(PICKER)).to_have_value(NEWEST_PY)

    page.select_option(PICKER, OLDEST_PY)
    # The engine restarts: the loader shows, then the app comes back on the
    # other version.
    expect(page.locator(".shinylive-viewer .loading-status")).to_be_visible()
    expect_running_version(page, OLDEST_PY)
    expect(page.locator(PICKER)).to_have_value(OLDEST_PY)

    page.locator(REQUIREMENTS_TAB).click()
    expect(page.locator(".shinylive-editor .cm-content")).to_contain_text(
        f"shiny=={OLDEST_PY}"
    )
    assert "requested shiny" not in terminal_text(page)
    assert "#code=" in page.url


def test_the_picker_is_aria_disabled_while_the_engine_starts(page: Page) -> None:
    page.goto(app_url_for_files("py", py_files(None)))
    picker = page.locator(PICKER)
    # aria-disabled rather than disabled, so the select keeps keyboard focus.
    expect(picker).to_have_attribute("aria-disabled", "true")
    expect(picker).not_to_have_attribute("disabled", "")
    expect_running_version(page, NEWEST_PY)
    expect(picker).not_to_have_attribute("aria-disabled", "true")


def expect_engine_ready_on(page: Page, exact: str) -> None:
    """The picker shows the version the engine reports once it is ready."""
    picker = page.locator(PICKER)
    expect(picker).to_have_value(exact)
    expect(picker).not_to_have_attribute("aria-disabled", "true")
    expect(picker).to_have_value(exact)


def hash_files(url: str) -> dict[str, str]:
    """The files in a `#code=` URL, decoded the way runApp() decodes them."""
    code = url.split("#code=", 1)[1]
    payload = json.loads(lzstring.LZString().decompressFromEncodedURIComponent(code))
    return {f["name"]: f["content"] for f in payload}


@needs_two_python_versions
def test_the_picker_on_the_examples_page_writes_the_pin_to_the_hash(
    page: Page,
) -> None:
    # The examples page sets updateUrlHashOnRerun, so a pick rewrites #code=.
    page.goto(f"{site_url()}/py/examples/")
    wait_for_app_rendered(page)
    expect_engine_ready_on(page, NEWEST_PY)

    page.select_option(PICKER, OLDEST_PY)
    expect_engine_ready_on(page, OLDEST_PY)
    wait_until(page, lambda: "#code=" in page.url, "the hash never got #code=")
    files = hash_files(page.url)
    assert f"shiny=={OLDEST_PY}" in files.get("requirements.txt", ""), files

    page.reload()
    wait_for_app_rendered(page)
    expect_engine_ready_on(page, OLDEST_PY)


def test_an_unpinned_example_after_a_pick_runs_the_newest(page: Page) -> None:
    page.goto(f"{site_url()}/py/examples/")
    wait_for_app_rendered(page)
    page.select_option(PICKER, OLDEST_PY)
    expect_engine_ready_on(page, OLDEST_PY)

    # Examples have no pin, so the next one restarts on the newest version.
    page.on("dialog", lambda dialog: dialog.accept())
    second = example_app_titles("py")[1]
    page.locator(".shinylive-example-selector .example h4.title").filter(
        has_text=second
    ).first.click()
    expect(
        page.locator(".shinylive-example-selector .example.selected h4.title")
    ).to_have_text(second)
    expect_engine_ready_on(page, NEWEST_PY)
    wait_for_app_rendered(page)


@needs_two_python_versions
@pytest.mark.allow_page_errors
def test_a_failed_first_load_can_be_retried_from_the_picker(page: Page) -> None:
    # The first load uses pyodide-lock.json. With it unreachable, the engine
    # never starts and no viewer becomes ready, so the pick itself restarts.
    page.route("**/pyodide-lock.json", lambda route: route.abort())
    page.goto(app_url_for_files("py", py_files(None)))
    expect(page.locator(".error-message")).to_have_text("Error loading Python!")
    expect(page.locator(PICKER)).not_to_have_attribute("aria-disabled", "true")

    page.unroute("**/pyodide-lock.json")
    page.select_option(PICKER, OLDEST_PY)
    # The restart clears the failure before the new engine loads.
    expect(page.locator(".error-message")).to_have_count(0)
    expect_running_version(page, OLDEST_PY)
    expect_engine_ready_on(page, OLDEST_PY)


def test_editing_the_pin_and_rerunning_restarts_the_engine(page: Page) -> None:
    page.goto(
        app_url_for_files(
            "py", {**py_files(None), "requirements.txt": f"shiny=={NEWEST_PY}\n"}
        )
    )
    expect_running_version(page, NEWEST_PY)

    page.locator(REQUIREMENTS_TAB).click()
    editor = page.locator(".shinylive-editor .cm-content")
    editor.click()
    page.keyboard.press(f"{MOD_KEY}+a")
    page.keyboard.type(f"shiny=={OLDEST_PY}")
    page.locator(RERUN_BUTTON).click()

    expect_running_version(page, OLDEST_PY)
    expect(page.locator(PICKER)).to_have_value(OLDEST_PY)


@needs_two_python_versions
@pytest.mark.allow_page_errors
def test_a_failed_restart_can_be_retried_from_the_picker(page: Page) -> None:
    oldest_minor = list(PY_MINORS)[-1]
    page.goto(app_url_for_files("py", py_files(None)))
    expect_running_version(page, NEWEST_PY)
    errors = collect_console_errors(page)

    # Both locks the restart could load fail, so the new engine cannot start.
    lock_patterns = [
        f"**/pyodide-lock-shiny-{oldest_minor}.json",
        "**/pyodide-lock.json",
    ]
    for pattern in lock_patterns:
        page.route(pattern, lambda route: route.abort())
    page.select_option(PICKER, OLDEST_PY)
    expect(page.locator(".error-message")).to_have_text("Error loading Python!")
    expect(page.locator(PICKER)).to_be_enabled()

    for pattern in lock_patterns:
        page.unroute(pattern)
    page.select_option(PICKER, NEWEST_PY)
    expect_running_version(page, NEWEST_PY)
    expect(page.locator(PICKER)).to_have_value(NEWEST_PY)

    # The aborted lock requests, and the engine load that they made fail.
    assert errors
    assert all(
        url.endswith(f"/pyodide-lock-shiny-{oldest_minor}.json")
        or "Failed to fetch" in text
        for url, text in errors
    ), errors


def test_a_rerun_with_a_changed_pin_on_the_same_version_reports_again(
    page: Page,
) -> None:
    page.goto(app_url_for_files("py", py_files(f"shiny=={OLDEST_PY}")))
    expect_running_version(page, OLDEST_PY)
    assert "outside the bundled versions" not in terminal_text(page)

    # 0.1.0 resolves to the oldest bundled version, which the engine already
    # runs, so the re-run does not restart the engine.
    page.locator(REQUIREMENTS_TAB).click()
    editor = page.locator(".shinylive-editor .cm-content")
    editor.click()
    page.keyboard.press(f"{MOD_KEY}+a")
    page.keyboard.type("shiny==0.1.0")
    page.locator(RERUN_BUTTON).click()

    expect_running_version(page, OLDEST_PY)
    for _ in range(60):
        if "shiny 0.1.0 is outside the bundled versions" in terminal_text(page):
            break
        page.wait_for_timeout(500)
    text = terminal_text(page)
    assert "shiny 0.1.0 is outside the bundled versions" in text, text
    assert f"requested shiny 0.1.0, running {OLDEST_PY}" in text, text


def test_the_picker_does_not_appear_without_the_option(page: Page) -> None:
    # The app view renders the same header bar, but never sets showVersionPicker.
    page.goto(app_url_for_files("py", py_files(None), view="app"))
    expect(page.locator(".HeaderBar")).to_be_visible()
    expect(page.locator(PICKER)).to_have_count(0)


QUARTO_BLOCK = """#| standalone: true
#| components: [editor, terminal, viewer]
#| shiny-version: "{minor}"
## file: app.py
{app}"""


def test_a_quarto_embed_honors_shiny_version_and_has_no_picker(
    page: Page, quarto_page: Callable[..., str]
) -> None:
    # A Quarto page has only the bundled shiny (the assets release carries one
    # py-shiny), so the option names the bundled minor.
    newest_minor = next(iter(PY_MINORS))
    page.goto(quarto_page(QUARTO_BLOCK.format(minor=newest_minor, app=VERSION_APP_PY)))
    expect_running_version(page, NEWEST_PY)
    expect(page.locator(".HeaderBar")).to_be_visible()
    expect(page.locator(PICKER)).to_have_count(0)
    page.locator(REQUIREMENTS_TAB).click()
    expect(page.locator(".shinylive-editor .cm-content")).to_contain_text(
        f"shiny=={NEWEST_PY}"
    )


@pytest.mark.allow_page_errors
def test_an_unquoted_shiny_version_is_rejected(
    page: Page, quarto_page: Callable[..., str]
) -> None:
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    block = QUARTO_BLOCK.replace('"{minor}"', "1.10").format(
        minor="", app=VERSION_APP_PY
    )
    page.goto(quarto_page(block, name="quarto-unquoted"))
    wait_until(
        page,
        lambda: any(
            "shiny-version option must be a quoted string" in e for e in errors
        ),
        f"no error about the unquoted shiny-version: {errors}",
    )


@needs_two_python_versions
def test_two_apps_on_one_page_share_the_engine_and_show_the_notice(
    page: Page, quarto_page: Callable[..., str]
) -> None:
    newest_minor = next(iter(PY_MINORS))
    oldest_minor = list(PY_MINORS)[-1]
    first = QUARTO_BLOCK.replace("[editor, terminal, viewer]", "[viewer]").format(
        minor=newest_minor, app=VERSION_APP_PY
    )
    second = QUARTO_BLOCK.replace("[editor, terminal, viewer]", "[viewer]").format(
        minor=oldest_minor, app=VERSION_APP_PY
    )
    warnings: list[str] = []
    page.on(
        "console",
        lambda m: warnings.append(m.text) if m.type == "warning" else None,
    )
    url = quarto_page(first, name="quarto-two")
    page.goto(url)
    # The helper writes one block per page; the second is appended here and
    # processed by loading run-python-blocks.js again.
    page.evaluate(
        """(block) => {
            const pre = document.createElement("pre");
            pre.className = "shinylive-python";
            pre.style.height = "400px";
            pre.textContent = block;
            document.body.appendChild(pre);
            const s = document.createElement("script");
            s.type = "module";
            s.src = "./shinylive/run-python-blocks.js?second";
            document.body.appendChild(s);
        }""",
        second,
    )
    frames = page.locator(APP_FRAME)
    expect(frames).to_have_count(2)
    expect(frames.nth(1).content_frame.locator("#version")).to_have_text(NEWEST_PY)
    # Every viewer has the notice's live region; only the second app's has text.
    notices = page.locator(".shinylive-version-notice")
    expect(notices).to_have_count(2)
    expect(notices.nth(0)).to_have_text("")
    expect(notices.nth(1)).to_have_text(
        f"This app requests shiny {oldest_minor}; this page runs {newest_minor}."
    )
    expect(notices.nth(1)).to_have_attribute("role", "status")
    # A viewer-only layout has no terminal, so the report goes to console.warn.
    message = f"[shinylive] requested shiny {OLDEST_PY}, running {NEWEST_PY}"
    wait_until(page, lambda: message in warnings, f"no {message!r} in {warnings}")


QUARTO_PINNED_BLOCK = """#| standalone: true
#| components: [editor, terminal, viewer]
#| shiny-version: "{minor}"
## file: app.py
{app}
## file: requirements.txt
shiny=={exact}
"""


def test_a_quarto_shiny_version_beside_a_pin_notes_it_was_ignored(
    page: Page, quarto_page: Callable[..., str]
) -> None:
    oldest_minor = list(PY_MINORS)[-1]
    block = QUARTO_PINNED_BLOCK.format(
        minor=oldest_minor, app=VERSION_APP_PY, exact=NEWEST_PY
    )
    page.goto(quarto_page(block, name="quarto-pinned"))
    expect_running_version(page, NEWEST_PY)
    note = (
        f'shiny-version "{oldest_minor}" ignored: requirements.txt already pins shiny'
    )
    wait_until(
        page, lambda: note in terminal_text(page), f"no {note!r} in the terminal"
    )


def replace_pin_and_rerun(page: Page, pin: str) -> None:
    page.locator(REQUIREMENTS_TAB).click()
    editor = page.locator(".shinylive-editor .cm-content")
    editor.click()
    page.keyboard.press(f"{MOD_KEY}+a")
    page.keyboard.type(pin)
    page.locator(RERUN_BUTTON).click()


@needs_two_python_versions
def test_main_thread_pyodide_reloads_onto_a_new_pin(page: Page) -> None:
    # Pyodide on the main thread cannot be terminated. The editor page starts
    # from #code=, so a version change writes the files there and reloads.
    url = app_url_for_files("py", py_files(f"shiny=={NEWEST_PY}")).replace(
        "/editor/#", "/editor/?webworker=0#"
    )
    page.goto(url)
    expect_running_version(page, NEWEST_PY)

    with page.expect_event("load"):
        replace_pin_and_rerun(page, f"shiny=={OLDEST_PY}")
    expect_running_version(page, OLDEST_PY)
    assert "webworker=0" in page.url
    assert f"shiny=={OLDEST_PY}" in hash_files(page.url)["requirements.txt"]


@needs_two_python_versions
def test_main_thread_pyodide_on_a_quarto_page_keeps_the_edit(
    page: Page, quarto_page: Callable[..., str]
) -> None:
    # A Quarto page passes its files to runApp and ignores the hash, so a
    # reload would lose the edit. The engine keeps its version and the notice
    # says so.
    newest_minor = next(iter(PY_MINORS))
    oldest_minor = list(PY_MINORS)[-1]
    url = quarto_page(
        QUARTO_BLOCK.format(minor=newest_minor, app=VERSION_APP_PY),
        name="quarto-main-thread",
    )
    page.goto(url + "?webworker=0")
    expect_running_version(page, NEWEST_PY)
    page.evaluate("() => { window.__notReloaded = true; }")
    notice = page.locator(".shinylive-version-notice")
    expect(notice).to_have_text("")

    replace_pin_and_rerun(page, f"shiny=={OLDEST_PY}")
    expect(notice).to_have_text(
        f"This app requests shiny {oldest_minor}; this page runs {newest_minor}."
    )
    expect_running_version(page, NEWEST_PY)
    assert page.evaluate("() => window.__notReloaded === true")
    expect(page.locator(".shinylive-editor .cm-content")).to_contain_text(
        f"shiny=={OLDEST_PY}"
    )
    message = f"requested shiny {OLDEST_PY}, running {NEWEST_PY}"
    wait_until(
        page, lambda: message in terminal_text(page), f"no {message!r} in the terminal"
    )

    # Back on the engine's version, the notice clears.
    replace_pin_and_rerun(page, f"shiny=={NEWEST_PY}")
    expect(notice).to_have_text("")


R_MINORS = VERSIONS["r"]
NEWEST_R = next(iter(R_MINORS.values()))

VERSION_APP_R = """library(shiny)

ui <- fluidPage(h1(as.character(packageVersion("shiny")), id = "version"))
server <- function(input, output, session) { }
shinyApp(ui, server)
"""


def r_files(exact: str | None) -> dict[str, str]:
    files = {"app.R": VERSION_APP_R}
    if exact is not None:
        files["DESCRIPTION"] = f"Imports: shiny (== {exact})\n"
    return files


def r_image_is_bundled(minor: str) -> bool:
    """Whether the built site has a per-minor image; see R_SHINY_IMAGE_BASE_URL."""
    request = urllib.request.Request(
        f"{site_url()}/r/shinylive/webr/shiny-{minor}/library.data.gz", method="HEAD"
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status == 200
    except OSError:
        return False


def skip_without_r_image(minor: str) -> None:
    """Skip a test of the R version path when the build has no per-minor images.

    Such a build is version-unaware for R: no probe, no report, no restart.
    """
    if not r_image_is_bundled(minor):
        pytest.skip(
            f"no webr/shiny-{minor} image in this build (R_SHINY_IMAGE_BASE_URL unset)"
        )


@pytest.mark.parametrize("minor", list(R_MINORS))
def test_each_bundled_r_version_runs(page: Page, minor: str) -> None:
    skip_without_r_image(minor)
    exact = R_MINORS[minor]
    page.goto(app_url_for_files("r", r_files(exact)))
    expect_running_version(page, exact)
    assert "requested shiny" not in terminal_text(page)


@pytest.mark.allow_page_errors
def test_a_missing_r_image_falls_back_to_the_default_with_a_warning(page: Page) -> None:
    oldest_minor, oldest_exact = list(R_MINORS.items())[-1]
    skip_without_r_image(oldest_minor)
    errors = collect_console_errors(page)
    # The runtime probes the per-version image with a HEAD request; a 404 is
    # what a build without that image looks like.
    page.route(
        f"**/webr/shiny-{oldest_minor}/library.data.gz",
        lambda r: r.fulfill(status=404, body=""),
    )
    page.goto(app_url_for_files("r", r_files(oldest_exact)))
    wait_for_app_rendered(page)
    running = page.frame_locator(APP_FRAME).locator("#version").inner_text()
    assert running != oldest_exact
    assert f"requested shiny {oldest_exact}, running {running}" in terminal_text(page)
    expect_only_the_image_probe_failed(errors, oldest_minor)


def test_an_r_pin_outside_the_window_warns(page: Page) -> None:
    oldest_minor, oldest_exact = list(R_MINORS.items())[-1]
    skip_without_r_image(oldest_minor)
    page.goto(app_url_for_files("r", r_files("0.1.0")))
    expect_running_version(page, oldest_exact)
    assert "shiny 0.1.0 is outside the bundled versions" in terminal_text(page)


def test_a_pinned_r_app_in_a_build_without_r_images_ignores_the_pin(
    page: Page,
) -> None:
    """A build without per-minor R images runs every R app on the default image,
    with no probe, no version report, and no console error."""
    newest_minor = next(iter(R_MINORS))
    if r_image_is_bundled(newest_minor):
        pytest.skip("this build has per-minor R images (R_SHINY_IMAGE_BASE_URL set)")
    # conftest's fail_on_page_errors fails the test on any console error, which
    # includes a 404 from an image probe.
    page.goto(app_url_for_files("r", r_files(NEWEST_R)))
    wait_for_app_rendered(page)
    expect(page.frame_locator(APP_FRAME).locator("#version")).not_to_be_empty()
    assert "requested shiny" not in terminal_text(page)
