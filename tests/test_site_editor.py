"""The editor on the examples page: selecting an example, and running code.

Migrated from playwright/examples-viewer.spec.ts. These drive the site itself
rather than any one example app, so they run against the Python site only --
what is under test is the editor, not the engine behind it.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page
from playwright.sync_api import expect

from shinylive_app import (
    APP_FRAME,
    site_url,
    MOD_KEY,
    app_url_for_files,
    terminal_text,
    wait_for_app_rendered,
    wait_for_prompt,
    wait_until,
)

pytestmark = pytest.mark.site


def examples_url() -> str:
    return f"{site_url()}/py/examples/"


def test_selecting_an_example_updates_the_url(page: Page) -> None:
    page.goto(examples_url(), wait_until="domcontentloaded")

    # Clicked as soon as the list renders, which is well before the engine has
    # finished booting: switching examples out from under a *running* app races
    # the outgoing one, as open_example()'s docstring describes.
    page.locator(".shinylive-example-selector h4.title", has_text="App with plot").click()

    expect(page).to_have_url(f"{examples_url()}#app-with-plot")


def test_example_descriptions(page: Page) -> None:
    page.goto(examples_url(), wait_until="domcontentloaded")
    links = page.locator(".shinylive-example-selector .example a")
    about = page.locator(".shinylive-example-selector .about")
    expect(links.first).to_be_visible()

    # Only the selected example shows its description under its title.
    expect(about).to_have_count(1)
    expect(page.locator(".example.selected .about")).to_have_text(
        "A slider and a text output that doubles its value"
    )
    links.filter(has_text="CPU info").click()
    expect(about).to_have_count(1)
    expect(page.locator(".example.selected .about")).to_have_text("CPU load monitor")

    # Every example also has its description as a hover tooltip.
    expect(links.filter(has_text="CPU info")).to_have_attribute(
        "title", "CPU load monitor"
    )
    # make examples-check-index requires a description for every example.
    titles = links.evaluate_all("els => els.map(e => e.getAttribute('title'))")
    assert all(titles), titles


def test_running_a_new_script_in_the_terminal(page: Page) -> None:
    page.goto(examples_url(), wait_until="domcontentloaded")
    wait_for_prompt(page, "py")

    # Any name but app.py makes it a plain script rather than part of the app,
    # so Ctrl-Enter runs it in the terminal instead of restarting the app.
    page.get_by_label("Add a file").click()
    page.get_by_label("Name current file").fill("my_script.py")

    editor = page.locator(".cm-editor [role=textbox]")
    editor.press_sequentially('print("hello world")')
    # Mod-Enter runs the selection, or the current line when there is none.
    editor.press(f"{MOD_KEY}+Enter")

    expect_terminal_to_contain(page, '>>> print("hello world")')
    expect_terminal_to_contain(page, "hello world")


def test_file_tabs_by_keyboard_and_click(page: Page) -> None:
    """Each tab's close button sits next to the file name button, not inside
    it, so the keyboard can reach it."""
    page.goto(f"{examples_url()}#multiple-source-files", wait_until="domcontentloaded")
    names = page.locator(".editor-files .editor-filename")
    expect(names).to_have_text(["app.py", "utils.py"])
    # One click on the open file's name starts renaming it, even as the first
    # click on the page.
    names.first.click()
    rename = page.get_by_label("Name current file")
    expect(rename).to_be_focused()
    rename.press("Escape")
    expect(rename).to_have_count(0)

    # Shift+Tab from utils.py lands on app.py's close button, and Enter uses it.
    names.nth(1).focus()
    page.keyboard.press("Shift+Tab")
    expect(page.get_by_role("button", name="Close app.py")).to_be_focused()
    page.once("dialog", lambda d: d.accept())
    page.keyboard.press("Enter")
    expect(names).to_have_text(["utils.py"])


def test_share_dialog_keeps_keyboard_focus(page: Page) -> None:
    page.goto(examples_url(), wait_until="domcontentloaded")
    share = page.get_by_role("button", name="Create share link")
    share.click()

    dialog = page.get_by_role("dialog", name="Share")
    expect(dialog.get_by_label("Editor URL", exact=False)).to_be_focused()
    # Tab goes all the way around and never leaves the dialog.
    for _ in range(6):
        page.keyboard.press("Tab")
        assert dialog.evaluate("d => d.contains(document.activeElement)")
    expect(dialog.get_by_role("checkbox", name="Hide header", exact=True)).to_be_visible()

    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(share).to_be_focused()


def test_app_frame_has_a_title(page: Page) -> None:
    """Screen readers name the app's iframe by its title."""
    page.goto(examples_url(), wait_until="domcontentloaded")
    expect(page.locator(APP_FRAME)).to_have_attribute("title", "Shiny app")


RERUN_BUTTON = '.shinylive-editor button[aria-label^="Re-run app"]'


def test_rerunning_while_the_app_loads_runs_the_new_code(page: Page) -> None:
    """posit-dev/shinylive#298: a second Run during the first one's package
    loading used to fail with ModuleNotFoundError for the new import."""
    page.goto(
        app_url_for_files(
            "py", {"app.py": 'from shiny.express import ui\nui.h1("Start")\n'}
        )
    )
    wait_for_app_rendered(page)

    editor = page.locator(".shinylive-editor .cm-content")
    editor.click()
    page.keyboard.press(f"{MOD_KEY}+a")
    page.keyboard.insert_text(
        'import matplotlib\nfrom shiny.express import ui\nui.h1("First")\n'
    )
    page.locator(RERUN_BUTTON).click()

    # The first run is still loading matplotlib when the second run starts.
    loading = page.locator(".shinylive-viewer .loading-wrapper")
    expect(loading).to_be_visible()
    editor.click()
    page.keyboard.press(f"{MOD_KEY}+a")
    page.keyboard.insert_text(
        "import matplotlib\nimport scipy\n"
        'from shiny.express import ui\nui.h1("Second")\n'
    )
    assert loading.is_visible(), "the first run finished before the second began"
    page.locator(RERUN_BUTTON).click()

    expect(page.frame_locator(APP_FRAME).locator("h1")).to_have_text(
        "Second", timeout=3 * 60 * 1000
    )
    expect(page.locator(".shinylive-viewer .loading-wrapper-error")).to_have_count(0)
    # Before the fix, the first run imported the second run's app.py and
    # failed on the import that its packages did not include.
    assert "ModuleNotFoundError" not in terminal_text(page)


def expect_terminal_to_contain(page: Page, text: str) -> None:
    """Wait for `text` to appear in the shinylive terminal.

    The terminal is an xterm buffer rather than markup, so this polls the buffer
    instead of settling a locator the way playwright's expectations do.
    """
    wait_until(
        page,
        lambda: text in terminal_text(page),
        f"{text!r} never appeared in the terminal:\n{terminal_text(page)}",
    )


@pytest.mark.parametrize("engine", ["py", "r"])
def test_example_titles_fit_on_one_line(page: Page, engine: str) -> None:
    page.goto(f"{site_url()}/{engine}/examples/", wait_until="domcontentloaded")
    titles = page.locator(
        ".shinylive-example-selector .title, .shinylive-example-selector .category-title"
    )
    expect(titles.first).to_be_visible()

    wrapped = titles.evaluate_all(
        """els => els
          .filter(el => {
            const range = document.createRange();
            range.selectNodeContents(el);
            const tops = [...range.getClientRects()].map(r => Math.round(r.top));
            return new Set(tops).size > 1;
          })
          .map(el => el.textContent)"""
    )
    assert wrapped == []
