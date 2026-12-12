---
title: Shiny Version Selection
description: How a Python app picks one of the available shiny versions at runtime. It covers shiny_versions.json (python, bundled_python, python_releases), how a py-shiny dev build is listed and matched, the pin in requirements.txt, the resolver (src/shiny-version.ts), the Pyodide folders of earlier releases with the HEAD-probe fallback, the "requested X, running Y" report, engine restart on re-run, the header-bar picker and its "Shiny x · Python y" labels, the Quarto shiny-version option, and why R has one shiny version and shows it as a plain header label. Read before changing any of these, App.tsx's engine startup, or shiny_versions.json.
---

# Shiny Version Selection

Each Python shiny version runs on exactly one Pyodide. A build bundles one py-shiny (the
`packages/py-shiny` submodule, py-shiny `main`) on its own Pyodide, and the site adds older
versions by copying in the Pyodide of the shinylive releases that shipped them. Today that is the
newest patch of 1.6 to 1.9: 1.6 to 1.8 on Pyodide 0.27.7, 1.9 on Pyodide 314.0.7. Exports and Quarto have only the bundled
shiny. R has one shiny version and ignores pins (see "R" below). A Python app
chooses a version by pinning shiny in its `requirements.txt`. One engine runs per page, so the
version is chosen before the engine starts, and a re-run that needs another version restarts the
engine.

How the bundled Python packages are built and the release folders are copied is in
`pythonPackageVersions.md`; the Makefile side is in
`buildPipeline.md`; the engines themselves are in `pythonEngine.md` and `rEngine.md`.

## The version list

- `shiny_versions.json` (repo root, tracked) — `python` (`{minor: exact}`, newest first),
  `python_releases` (`{minor: {release, shiny, pyodide, python}}`, hand-edited; see
  `pythonPackageVersions.md`), and `bundled_python` (the bundled Pyodide's Python, e.g. `"3.14"`). `scripts/update_shiny_versions.py` (`make update_shiny_versions`,
  stdlib-only, no network) writes it:
  - `python`: every `python_releases` entry, plus the bundled shiny read from
    `shinylive_lock.json`. A dev build is listed under the next minor, because it is the next
    release in the making: `1.9.1.dev30` is `"1.10"`. The script stops with an error when that key
    is already a release's key.
  - `make all` runs it after `update_packages_lock_local`. `--check` exits 1 when the file is
    stale.
- The runtime imports the file in `src/shiny-version.ts`, so esbuild bundles it into
  `shinylive.js` and nothing is fetched at startup. The Makefile also copies it to
  `build/shinylive/shiny_versions.json`.
- `shiny_version_cases.json` (repo root) — the resolver fixture: its own `available` versions and a
  list of cases (`files`, expected `minor`, `exact`, `requested`, `note`).
  `src/shiny-version.test.ts` runs every case. It is copied to `build/shinylive/` too, so the
  bundle and the release tarball include it.

## Where an app records its version

The first line of `requirements.txt` that names shiny (PEP 503 name normalization, extras such
as `shiny[theme]` and environment markers allowed). A `shiny @ <url>` line counts as unreadable.

Because the pin is an ordinary app file, it survives share links, gists, `app.json`, downloads,
and the `#code=` hash with no format change. `_install_requirements_from_dir` never passes
the pin line to micropip: it skips any name already installed, and shiny always is.

## Resolving (`resolveShinyVersion` in `src/shiny-version.ts`)

Pure functions, no I/O. The result is `{minor, exact, requested, note}`.

- No pin, or a shiny line with no version: the newest bundled version.
- Versions compare by their leading numeric parts (`parts()` stops at the first part that is not a
  number), so `1.9.1.dev30` compares as `1.9.1`. Range clauses treat a dev build as
  `<listed minor>.0`: `1.9.1.dev30` listed as `1.10` matches `>=1.10`, `<2`, and `==1.10.*`, but
  not `<1.10` or `==1.9.*`.
- An unreadable line: the newest, with a note that quotes the line.
- A single `==` clause picks a minor directly. `==1.6`, `==1.6.*`, and `==1.6.3` all mean the 1.6
  line and run its bundled patch. A minor outside the window runs the oldest bundled version (for
  an older pin) or the newest (for a newer one), with a note.
- Any other set of clauses: the newest bundled version that satisfies all of them. `!=1.8.*`
  excludes the whole minor. If nothing satisfies, an upper bound below the window gives the
  oldest, anything else the newest, with a note.
- `requested` is set only for an `==` pin with a full `x.y.z` (or `x.y.z.w`) version.

`shinyVersionMessage(resolved, actual)` returns `requested shiny <X>, running <Y>` when the
version the engine loaded differs from `requested` (if set) or from `exact`, else null.

## Startup

`runApp()` in `src/Components/App.tsx` decodes the start files, then, for a Python app,
applies the Quarto `shiny-version` option and calls the resolver. It passes the resolution and any
startup notes to `App` as the `shinyVersion` and `startupNotes` props. `App` calls `startEngine`,
which passes the minor to `ensurePyodideProxyHandlePromise`; `engineShinyMinors` records the
minor each singleton started with.

The engine then loads the files for that minor, with a fallback. For the bundled minor,
`initPyodide` uses `pyodide/` and its `pyodide-lock.json` with no probe. For a minor that
`pythonRelease(minor)` finds in `python_releases`, it sends a HEAD request (`assetExists` in
`src/engine-load-guard.ts`) for `pyodide-<pyodide>/pyodide-lock-shiny-<minor>.json`. If it is
there, that folder is the `indexURL`, that file the `lockFileURL`, and the folder's `pyodide.mjs`
the `loaderURL` (`pythonEngine.md`). If not, it falls back to `pyodide/` and the bundled shiny.

A failed probe is a 404, which Chromium logs on the console as "Failed to load resource". An export
or Quarto page has no `pyodide-<version>/` folders (`make dist` drops them, and
`tests/export_app.py` builds the same shape), so a Python app pinned to a release version takes the
fallback on every start, runs the bundled shiny, and prints `requested shiny X, running Y`.

After startup the engine reports the version it really loaded: `importlib.metadata.version("shiny")`
in Python (this avoids importing shiny at startup) and `utils::packageVersion("shiny")` in R. It is
`shinyVersion` on the proxy handle, and is empty when startup failed. For Python apps, an effect in
`App` prints
three kinds of message once per loaded version. Layouts with a terminal echo them there; the others
send them to `console.warn` with a `[shinylive]` prefix.

- Startup notes, from `applyShinyVersionOption` in `src/shiny-version-pin.ts`, about the Quarto
  `shiny-version` value.
- The resolver's note, from `resolveShinyVersion`, about a pin it could not honor exactly. It
  depends only on the files, so an export prints the same note as a full bundle.
- The version line, from `shinyVersionMessage`: `requested shiny X, running Y` whenever the version
  the engine loaded differs from the requested or resolved one. It compares against the loaded
  version, so it also reports a probe fallback, such as an export of an app pinned to a release
  version.

The source of each function lists the exact cases.

## Re-run and engine restart

Every run goes through `runAppWithVersion` in `App.tsx`, which resolves the current files again:

- Same minor as the running engine, or more than one `App` on the page uses this engine
  (`appInstances`): the engine is kept. If the minor, the note, or `requested` changed, the report
  prints again, and the version notice is set from this run's resolution.
- Pyodide on the main thread (`?webworker=0`) cannot be terminated. When the page starts from the
  files in `#code=` (`restoresFilesFromHash`: `runApp` got no `startFiles` and has
  `allowCodeUrl`), the files are written to `#code=` and the page reloads. A page that passes its
  files to `runApp` (Quarto, an export) would lose the edit on reload, so it keeps the engine and
  shows the version notice instead.
- Otherwise `restartEngine`: stop the app, `terminate()` the old proxy (the Pyodide worker), `loadStatusStore(engine).reset()`, `clearEngineSingleton`, start the engine for
  the new minor, and store the new promise in React state. `usePyodide` drops back to a
  not-ready handle when the promise changes. The Viewer's effect cleanup disposes its service
  worker registration, and the new Viewer registers a fresh `app_<id>` path. When the new viewer
  reports ready, the files run on it. The new worker can start another Pyodide version (for
  example the bundled one after a release's 0.27.7), so no page reload is needed.

Runs are serialized through `restartInFlightRef`: a run or stop requested during a restart
waits for it. A restart whose engine fails (`initError`, or a rejected promise) rejects, so later
runs are not blocked; the Editor and the viewer-only effect log the rejection with
`console.error`, and the Viewer shows the engine error. The Editor receives `editorViewerMethods`, and the viewer-only effect
depends on it. Its identity changes only when the first viewer becomes ready; otherwise each
restart would re-run the start files and restart back to their pin.

## The picker

`HeaderBar` renders a `<select>` labeled "Shiny" when `App` passes `shinyVersionPicker`. `App`
does that only when the `showVersionPicker` run option is set and the app is a Python app. The
`editor/` and `examples/` pages in `site_template/` set it; the `app/` page, Quarto, and exports
do not. Layout alone cannot gate it, because a Quarto block can produce `editor-terminal-viewer`.

- Options are the exact versions in `python`, newest first, labeled
  `Shiny 1.9.0 · Python 3.12` (`pythonVersionOf(minor)`), with the newest (the bundled shiny, which
  can be a dev build) marked "(latest)". There is no
  text label beside the select; its `aria-label` is "Shiny version". The
  value is the loaded version once the engine is ready, else the bundled version of the minor the
  engine is starting; a running version that is not in the list is added at the top.
- While the engine loads it has `aria-disabled="true"` (`busy`) and ignores changes. It is not
  `disabled`, so keyboard focus stays on it. It is usable again once the engine is ready or the
  load has failed.
- A pointer choice commits at once. On Windows and Linux an arrow key on a closed select fires
  `change` at once, so a change that follows a navigation key (arrows, Home/End, PageUp/PageDown,
  typeahead letters) only sets a pending value, which Enter or blur commits and Escape drops.
- Selecting a version calls `writeShinyPin` (`src/shiny-version-pin.ts`) on the editor's current
  files and sets the files at once; the Editor then runs them through `runAppWithVersion`, which
  restarts the engine. After that, when `updateUrlHashOnRerun` is set (the `examples/` page), it
  rewrites the `#code=` hash, and logs a failure to do so.
- A pick after a failed engine load sets `forceRestartRef`, so the next run restarts even on the
  same minor. If the first load failed, no viewer has started and the Editor runs nothing, so
  `onSelectVersion` calls `runAppWithVersion` itself.
- The tooltip's `aria-label` is on a wrapper with `role="group"`; the select's accessible name is
  "Shiny version".

`writeShinyPin` always writes `==<exact>`. In `requirements.txt` it rewrites the first shiny line
and keeps indentation, extras, and a trailing comment, or appends `shiny==<exact>`. A missing
file is created.

## Quarto `shiny-version` and several apps per page

`#| shiny-version: "1.6"` is passed to `runApp` like any other `#|` option (`quartoAndExport.md`).
R apps ignore it. For Python apps, `applyShinyVersionOption` runs before the resolver:

- The value must be a YAML string. Unquoted, `1.10` parses as the number 1.1. A non-string throws
  an error that shows the quoted form; `runApp` logs it with `console.error` and rethrows.
- An existing pin with a version clause, or an unreadable shiny line, wins, and a startup note
  says the option was ignored. An unversioned shiny line counts as no pin.
- Otherwise the pin is written: a full `x.y.z` (or `x.y.z.w`) value as given, a minor value as its bundled exact
  version.

The first `App` on a page to start an engine sets its version. A later `App` whose resolution
names another minor runs on the engine's version, and its Viewer shows a notice
(`.shinylive-version-notice`, "This app requests shiny A; this page runs B.", or "This app has no
shiny pin and defaults to shiny A; this page runs B." when the app has no versioned pin). Each run
that keeps the engine sets the notice again, so an edited pin updates or clears it. The notice is a
`role="status"` live region that every Viewer renders, empty when there is nothing to say; its text
is set after mount so that screen readers announce it.

## R

R has one shiny version: the one in the bundle's single webR library image, set by the Makefile's
`R_SHINY_VERSION` (`rEngine.md`). It has one version because rwasm always builds shiny from the
`r-wasm/shiny` `webr-safari` branch, so an image for an older shiny would need that branch moved
back. R apps never read `DESCRIPTION` for a version and ignore the `shiny-version` option.
`runApp` gives them the fixed placeholder `R_RESOLUTION` (empty `minor` and `exact`), and
`runAppWithVersion` runs their files on the one engine, so they have no version report, picker,
restart, or notice.

Where a Python app would show the picker (`showVersionPicker` set), an R app's header shows plain
text such as `Shiny 1.16.0` (class `shiny-version-label`, the `shinyVersionLabel` prop of
`HeaderBar`; the picker wins if both are given). It appears once the engine has loaded, and is
`packageVersion("shiny")` passed through `rShinyDisplayVersion`, which drops a trailing `.8000`
(r-wasm's marker for its webR build).

## Tests

- jest: `src/shiny-version.test.ts` (parsing, the shared fixture, dev build matching, and
  `pythonRelease`, `rShinyDisplayVersion`), `src/shiny-version-pin.test.ts`
  (pin writing and the Quarto option), `src/Components/HeaderBar.test.tsx` (the picker and the R
  label).
- Browser: `tests/test_site_shiny_version.py` (marker `site`, so it runs in `make test-site`). It
  covers every listed Python version, the lock fallback, an export of an app pinned to a release
  version (it runs the bundled shiny with a warning), the picker
  (including the `#code=` rewrite on `examples/` and a following unpinned example), restart and
  retry after a failed restart or a failed first load, `?webworker=0` on a page that reloads and on
  a Quarto page that keeps the engine, the Quarto option and its startup note, and two apps on one
  page (the notice and the `console.warn` report). The R tests check that a pinned R app runs the
  one R shiny with no report, that the R editor header shows the `Shiny <version>` label and no
  picker, and that the R app view has no label. See `browserTests.md`.
