"""The few places Shiny's controllers need adjusting for these apps.

Everything else in the tests uses `shiny.playwright.controller` unchanged. Each
shim here exists for one of two reasons: R writes different markup from Python
for the same component, or an example app leaves a component's `id` unset and the
controller keys on it.
"""

from __future__ import annotations

import re
from typing import Optional

from playwright.sync_api import Page
from playwright.sync_api import expect as playwright_expect
from shiny.playwright import controller

# py-shiny spells this `shiny.playwright._types.Timeout`, which is private.
Timeout = Optional[float]


class OutputPlot(controller.OutputPlot):
    """`controller.OutputPlot`, with a check that a plot was actually drawn."""

    def expect_rendered(self, *, timeout: Timeout = None) -> None:
        """Expect that a plot was actually drawn.

        Both engines render matplotlib and base R plots to an inline base64 PNG,
        so a visible `<img>` with a data URL means the plot round-tripped through
        the app rather than the element merely existing.
        """
        playwright_expect(self.loc_img).to_be_visible(timeout=timeout)
        self.expect_img_src(re.compile(r"^data:image/"), timeout=timeout)


class NavPanel(controller.NavPanel):
    """`controller.NavPanel` for a navset that has no `id`.

    py-shiny keys on `ul#{id}`. None of shinylive's examples give their navsets
    an id, so this keys on the `data-tabsetid` bslib always writes, picking the
    `nth` navset in the app when there is more than one.
    """

    def __init__(self, page: Page, panel_value: str, *, nth: int = 0) -> None:
        # The id is only used to build locators, both of which are replaced here.
        super().__init__(page, id="navset", panel_value=panel_value)
        self.loc_container = page.locator("ul.nav[data-tabsetid]").nth(nth)
        self.loc = self.loc_container.locator(
            f"a[role='tab'][data-value='{panel_value}']"
        )


def sidebar(page: Page, *, nth: int = 0) -> controller.Sidebar:
    """`controller.Sidebar` for a sidebar whose id bslib generated.

    py-shiny keys on the sidebar's id; these apps call `sidebar()` without an id,
    so the id only exists once the page has rendered. The sidebar is an `<aside>`
    before shiny 1.9.0 and a `<div>` from 1.9.0 on, so match on class alone.
    """
    aside = page.locator("div.bslib-sidebar-layout > .sidebar").nth(nth)
    aside_id = aside.get_attribute("id")
    if aside_id is None:
        raise AssertionError("sidebar has no id to key on")
    return controller.Sidebar(page, aside_id)
