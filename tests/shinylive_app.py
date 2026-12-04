"""Loading shinylive's apps, and handing them to Shiny's controllers.

The example tests drive apps through `shiny.playwright.controller`, the same
controllers py-shiny uses for its own tests. The site tests share the page
helpers here -- the terminal, the app iframe, waiting for an engine. See
./README.md.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

import lzstring
from playwright.sync_api import ConsoleMessage, FrameLocator, Locator, Page
from playwright.sync_api import expect as playwright_expect
from shiny.playwright.controller import OutputPlot as OutputPlotBase

# Analytics, which no test here is about. `make all` templates a Google Tag
# Manager loader into the site's pages when GOOGLE_TAG_MANAGER_ID is set
# (scripts/build.ts), which .github/workflows/build.yml does and test-apps.yml
# does not -- so the site tests are the only ones that meet it, and only on CI.
ANALYTICS_URL = re.compile(
    r"https?://([^/]+\.)?(googletagmanager|google-analytics)\.com/"
)


def is_benign_console_error(message: ConsoleMessage) -> bool:
    """Whether a console error is noise rather than an app problem.

    A missing favicon is not an app problem, and neither is the tag manager that
    `block_analytics` just aborted -- an aborted request reaches the console as
    `net::ERR_FAILED`. Shared with `fail_on_page_errors` in conftest.py so that a
    test opting out of that fixture and collecting console errors itself does not
    have to rediscover which ones to forgive. Getting this wrong is invisible
    locally, because the tag manager is only templated in on CI.
    """
    url = message.location["url"]
    return url.endswith("favicon.ico") or bool(ANALYTICS_URL.search(url))


# Where `make _shinylive` puts the built sites.
SHINYLIVE_DIR = Path(__file__).resolve().parent.parent / "_shinylive"


# Set by the `static_server` fixture once its server holds a port. Each xdist
# worker starts its own server, on a port the OS picks.
static_server_url: str | None = None


def site_url() -> str:
    """The URL of this worker's server for `_shinylive/`."""
    if static_server_url is None:
        raise RuntimeError("The `static_server` fixture has not started a server yet.")
    return static_server_url

# The iframe shinylive renders the app into.
APP_FRAME = ".app-frame"

# CodeMirror's "Mod" in the editor's key bindings, which is Cmd on a Mac and Ctrl
# everywhere else. It resolves that from the browser, so it follows the host.
MOD_KEY = "Meta" if sys.platform == "darwin" else "Control"

ENGINES = ("py", "r")

# Categories whose entries are not Shiny apps and so have nothing to test --
# selecting them loads a plain script into the editor and never starts an app.
NON_APP_CATEGORIES = ("Non-Apps",)


# ---------------------------------------------------------------------------
# The app under test
# ---------------------------------------------------------------------------


class ShinyliveApp:
    """The example app inside shinylive's iframe, in the shape of a `Page`.

    Shiny's controllers take a `Page`, because in py-shiny's own tests the app
    under test *is* the page. Shinylive renders it into an iframe instead.

    The controllers only ever reach for four things on that object: `locator()`,
    `keyboard`, `wait_for_timeout()` and `evaluate()`. Only the first has to be
    frame-relative -- keyboard and mouse events belong to the page whatever they
    are aimed at -- so this forwards `locator()` to the frame and everything else
    to the page underneath.
    """

    def __init__(self, page: Page) -> None:
        self.page = page
        self.frame: FrameLocator = page.frame_locator(APP_FRAME)

    def locator(self, *args: Any, **kwargs: Any) -> Locator:
        return self.frame.locator(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.page, name)


# ---------------------------------------------------------------------------
# The example index
# ---------------------------------------------------------------------------


def sanitize_title_for_url(title: str) -> str:
    """Kept in sync by hand with `sanitizeTitleForUrl()` in src/examples.ts.

    `open_example()` asserts that the example the site actually selected is the
    one we asked for, so drift here fails loudly rather than silently testing the
    wrong app.
    """
    return re.sub(r"[^a-z0-9-]", "", re.sub(r"[\s/]", "-", title.lower()))


def read_examples_json(engine: str) -> dict[str, Any]:
    """The examples.json that shipped in the built site.

    Reading the built file rather than examples/index.json means the test list
    matches exactly what the site serves, and `examples-check-index` already
    guarantees the two agree.
    """
    path = SHINYLIVE_DIR / engine / "shinylive" / "examples.json"
    if not path.exists():
        raise RuntimeError(
            f"{path} not found. Run `make all` before the example app tests."
        )
    engine_name = "python" if engine == "py" else "r"
    for entry in json.loads(path.read_text()):
        if entry["engine"] == engine_name:
            return entry
    raise RuntimeError(f"No {engine_name} examples found in {path}")


def example_app_titles(engine: str) -> list[str]:
    """Titles of every app worth testing, in the order the site lists them."""
    return [
        app["title"]
        for category in read_examples_json(engine)["examples"]
        if category["category"] not in NON_APP_CATEGORIES
        for app in category["apps"]
    ]


def titles_with_intent_tests(engine: str) -> set[str]:
    """Titles that `tests/test_examples_intent_<engine>.py` opens by name.

    Read from the source, so an intent test that passes its title in a variable
    is not found; its example then keeps a smoke test, which is the safe side.
    """
    source = (Path(__file__).parent / f"test_examples_intent_{engine}.py").read_text()
    return set(
        re.findall(rf'open_example\(\s*page,\s*"{engine}",\s*"([^"]+)"', source)
    )


# ---------------------------------------------------------------------------
# Loading an example
# ---------------------------------------------------------------------------

_LZ = lzstring.LZString()


def app_url_for_files(
    engine: str, files: Mapping[str, str], view: str = "editor"
) -> str:
    """A site URL whose hash encodes `files`, the way the share button encodes them.

    `view` is one of the site's pages: "editor", "examples" or "app". The same
    encoding loader_apps.app_url() uses, for callers that have their own files.
    """
    payload = [{"name": name, "content": content} for name, content in files.items()]
    code = _LZ.compressToEncodedURIComponent(json.dumps(payload))
    return f"{site_url()}/{engine}/{view}/#code={code}"


def open_example(page: Page, engine: str, title: str) -> Page:
    """Open one example in a fresh page and wait for its app to render.

    The return value is the running app, ready to hand to a controller. It is a
    `ShinyliveApp`; the cast is here rather than at every call site, because
    every controller wants a `Page`.

    Every example gets its own page rather than sharing one warm engine session.
    A warm session is faster in principle, but switching examples inside one
    races against the outgoing app: pending proxied requests hit a
    `_shiny_app_registry` key that has already been swapped (Python) or get a
    null channel response (webR), both of which surface as console errors that
    have nothing to do with the example. Serving from a local static file server
    makes a cold boot cheap enough -- a couple of seconds for Pyodide, a few for
    webR -- that isolation is the better trade.
    """
    url = f"{site_url()}/{engine}/examples/#{sanitize_title_for_url(title)}"
    page.goto(url, wait_until="domcontentloaded")

    wait_for_prompt(page, engine)

    # App.tsx falls back to the first example when a hash does not resolve, so
    # without this a typo would silently test the same app over and over.
    playwright_expect(
        page.locator(".shinylive-example-selector .example.selected h4.title"),
        f'expected the "{title}" example to be selected',
    ).to_have_text(title)

    wait_for_app_rendered(page)

    return cast(Page, ShinyliveApp(page))


def wait_for_prompt(page: Page, engine: str) -> None:
    """Wait for the REPL prompt, which means the engine has finished booting."""
    page.wait_for_function(
        # Python's prompt is ">>>", R's is ">".
        """(prompt) => {
            const div = document.querySelector(".shinylive-terminal");
            // xterm is attached to the element by Terminal.tsx.
            const xterm = div?.xterm;
            if (!xterm) return false;
            for (let i = 0; ; i++) {
                const line = xterm.buffer.normal.getLine(i);
                if (!line) return false;
                if (line.translateToString().includes(prompt)) return true;
            }
        }""",
        arg=">>>" if engine == "py" else ">",
        # webR is a much bigger download than Pyodide and boots correspondingly
        # slower, especially on a cold CI runner.
        timeout=5 * 60 * 1000,
    )


def wait_for_app_rendered(page: Page) -> None:
    """Wait for the app iframe to render something."""
    body = page.frame_locator(APP_FRAME).locator("body")
    error_log = page.locator(".shinylive-viewer .loading-wrapper-error .error-log pre")

    deadline = 3 * 60 * 1000
    waited = 0
    while waited < deadline:
        # Surface shinylive's own "Error starting app!" panel as soon as it
        # appears instead of waiting out the full timeout on an empty iframe.
        if error_log.count() > 0:
            raise AssertionError(
                f"shinylive failed to start the app: {error_log.inner_text()}"
            )
        try:
            if body.inner_text(timeout=1000).strip():
                break
        except Exception:
            pass
        page.wait_for_timeout(250)
        waited += 250
    else:
        raise AssertionError("app iframe never rendered anything")

    # Outputs render after the initial UI, and warnings reach the terminal later
    # still, so wait for both to land.
    wait_for_shiny_idle(page)
    wait_for_terminal_quiet(page)


# Error text for a page whose app is not using shinylive's socket. The Makefile
# passes it to `--rerun-except`: the whole CI job is broken when it happens, so a
# retry only waits out the same failure.
SOCKET_SHIM_MISSING = "shinylive socket shim missing"

# Resolves once Shiny connects, or as soon as it is clear it never will.
# shinylive-inject-socket.js sets `Shiny.createSocket` to return a
# MessagePort-backed socket, and Shiny uses it when it is set. Without it Shiny
# opens a real WebSocket, which 404s. Checking the shim is more reliable than
# checking `$socket`, which Shiny clears as soon as that WebSocket fails.
# The shim check goes first: `isConnected()` is only `!!$socket`, so it is
# briefly true for that doomed WebSocket too.
_WAIT_FOR_CONNECT_JS = """() => {
  const app = window.Shiny?.shinyapp;
  if (app && typeof window.Shiny.createSocket !== "function") return "no-shim";
  if (app?.isConnected?.()) return "connected";
  return false;
}"""


# Resolves `true` once Shiny has stayed idle for `duration` ms: an idle event
# starts the timer and a busy event cancels it, the same approach as shinytest2's
# `wait_for_idle()`. Resolves `false` if that does not happen within `timeout`
# ms, which is normal for an app that re-renders on a timer. Shiny fires these
# events with jQuery's `trigger()`, which only reaches jQuery handlers, so
# `addEventListener` would never see them. The duration also covers the gap
# between connecting and the server's first busy message, during which the app
# looks idle but has not started.
_WAIT_FOR_IDLE_JS = """([duration, timeout]) => new Promise((resolve) => {
  const $ = window.jQuery;
  let idleId = null;
  const cleanup = () => {
    $(document).off("shiny:busy", onBusy).off("shiny:idle", onIdle);
    clearTimeout(idleId);
    clearTimeout(timeoutId);
  };
  const timeoutId = setTimeout(() => { cleanup(); resolve(false); }, timeout);
  const onBusy = () => clearTimeout(idleId);
  const onIdle = () => {
    clearTimeout(idleId);
    idleId = setTimeout(() => { cleanup(); resolve(true); }, duration);
  };
  $(document).on("shiny:busy", onBusy).on("shiny:idle", onIdle);
  if (!document.documentElement.classList.contains("shiny-busy")) onIdle();
})"""


def wait_for_shiny_idle(
    page: Page, *, duration: int = 500, timeout: int = 5_000
) -> bool:
    """Wait until the app's Shiny session has been idle for `duration` ms.

    Waits for Shiny to report it is done rather than for a fixed time, so an
    output that takes a few seconds is waited for and a quick app is not held
    up. Returns whether it went idle within `timeout` ms. An app that re-renders on a timer, like the
    cpuinfo example, may never stay idle that long on a slow runner; callers that
    only want the app to settle carry on either way. Raises if Shiny never
    connects, and at once if shinylive's socket shim is missing.
    """
    handle = page.locator(APP_FRAME).element_handle()
    frame = handle.content_frame() if handle else None
    assert frame is not None, "app iframe has no document"
    state = frame.wait_for_function(
        _WAIT_FOR_CONNECT_JS, timeout=60_000
    ).json_value()
    if state == "no-shim":
        # posit-dev/shinylive#257: this breaks a whole CI job at a time (every
        # test in the job), in both engines. shinylive-inject-socket.js is
        # served, yet the shim never runs. The cause is unknown.
        raise AssertionError(
            f"{SOCKET_SHIM_MISSING}: `Shiny.createSocket` is not set, so Shiny "
            "opens a real WebSocket, which can never connect"
        )
    return frame.evaluate(_WAIT_FOR_IDLE_JS, [duration, timeout])


def wait_for_terminal_quiet(page: Page, *, quiet: int = 300) -> None:
    """Wait until the shinylive terminal has not changed for `quiet` ms.

    Output, warnings included, reaches the terminal from the engine's worker
    asynchronously, so it can land a moment after Shiny reports idle.
    """
    interval = 100
    last = terminal_text(page)
    unchanged = 0
    while unchanged < quiet:
        page.wait_for_timeout(interval)
        now = terminal_text(page)
        unchanged = unchanged + interval if now == last else 0
        last = now


# ---------------------------------------------------------------------------
# Terminal
# ---------------------------------------------------------------------------


def terminal_text(page: Page) -> str:
    """Everything the engine has written to the shinylive terminal.

    The body runs inside the page, so it cannot reference anything else in this
    file. Components/Terminal.tsx attaches the xterm object to the container
    element, which is the only handle we have on the buffer.

    xterm hard-wraps long lines, so one message can span several buffer lines.
    The continuations get rejoined here, otherwise we would be pattern-matching
    against half a warning at a time.
    """
    lines: list[str] = page.evaluate(
        """() => {
            const div = document.querySelector(".shinylive-terminal");
            const xterm = div?.xterm;
            if (!xterm) return [];
            const out = [];
            for (let i = 0; ; i++) {
                const line = xterm.buffer.normal.getLine(i);
                if (!line) break;
                const text = line.translateToString(true);
                if (line.isWrapped && out.length > 0) {
                    out[out.length - 1] += text;
                } else {
                    out.push(text);
                }
            }
            return out;
        }"""
    )
    return "\n".join(lines)


# Terminal output worth a human looking at.
#
# This is a deny-list rather than an allow-list of benign output: normal
# shinylive chatter (package loading, R startup banners, an app's own print()
# calls) is open-ended, but the failure signatures we care about are not.
#
# Note that this carries much less weight for R than for Python. Pyodide wires
# Python's stderr to the terminal (see App.tsx), so warnings and tracebacks land
# here; webR apps write nothing to it at all. R coverage comes from the output
# error and console error assertions instead.
_SUSPECT_PATTERNS = [
    re.compile(r"Traceback"),
    re.compile(r"Exception"),
    re.compile(r"\bError\b", re.IGNORECASE),
    re.compile(r"Warning\b"),
    re.compile(r"Deprecat", re.IGNORECASE),
]

# Lines matching _SUSPECT_PATTERNS that are known to be benign. Several examples
# run with `App(..., debug=True)`, which echoes every websocket frame to the
# terminal. Those frames carry an `"errors": {}` key and arbitrary app values, so
# they match the deny-list on content rather than on any real problem.
_ALLOWED_PATTERNS = [re.compile(r"^SEND: "), re.compile(r"^RECV: ")]


def suspect_terminal_lines(terminal: str) -> list[str]:
    return [
        line
        for line in (raw.strip() for raw in terminal.split("\n"))
        if line
        and any(p.search(line) for p in _SUSPECT_PATTERNS)
        and not any(p.search(line) for p in _ALLOWED_PATTERNS)
    ]


# ---------------------------------------------------------------------------
# Interacting with plots
# ---------------------------------------------------------------------------


def expect_plot_to_redraw(plot: OutputPlotBase, action: Callable[[], object]) -> None:
    """Run `action` and expect the plot to be redrawn.

    Both engines send plots down as inline base64 images, so a new `src` means
    the app really re-ran the plotting code.
    """
    before = plot.loc_img.get_attribute("src")
    action()
    playwright_expect(
        plot.loc_img, "expected the plot to be redrawn"
    ).not_to_have_attribute("src", before or "")


def brush(
    page: Page, plot: OutputPlotBase, x1: float, y1: float, x2: float, y2: float
) -> None:
    """Drag a brush across part of an interactive plot.

    The corners are fractions of the rendered image, so the region covers the
    same part of the data whatever size the plot came back at. Keep them well
    inside the image: Shiny ignores a drag that starts outside the plotting
    panel, so a brush begun in the axis margin silently does nothing.
    """
    plot.loc_img.scroll_into_view_if_needed()
    box = plot.loc_img.bounding_box()
    assert box is not None, f"plot #{plot.id} has no bounding box"

    def at(fx: float, fy: float) -> tuple[float, float]:
        return box["x"] + fx * box["width"], box["y"] + fy * box["height"]

    page.mouse.move(*at(x1, y1))
    page.mouse.down()
    # Two moves: shiny's brush handler needs to see the drag, not just the end.
    page.mouse.move(*at((x1 + x2) / 2, y2))
    page.mouse.move(*at(x2, y2))
    page.mouse.up()
    # Shiny debounces brush input by 300ms, so the coordinates have not reached
    # the server yet when the mouse comes up.
    page.wait_for_timeout(500)


def wait_until(
    page: Page,
    predicate: Callable[[], bool],
    message: str,
    *,
    timeout: float = 10_000,
) -> None:
    """Poll `predicate` until it holds or `timeout` milliseconds elapse.

    For the handful of assertions that are about a value changing rather than a
    locator settling, which is all playwright's own expectations cover.
    """
    interval = 250
    for _ in range(round(timeout / interval)):
        if predicate():
            return
        page.wait_for_timeout(interval)
    raise AssertionError(message)


def wait_for_input_debounce(page: Page) -> None:
    """Let a just-changed input reach the server.

    Shiny debounces slider input by 250ms, and flushes mid-drag as well as on
    release, so an action taken immediately after `InputSlider.set()` can be
    processed while the server still holds an earlier value from the drag. Only
    needed when nothing observable confirms the new value has landed -- an app
    that renders it will settle on its own.
    """
    page.wait_for_timeout(500)
