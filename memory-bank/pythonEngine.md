---
title: Python Engine (Pyodide)
description: How Pyodide is started (including which Pyodide folder, lock, and loader a shiny version uses, and engine restart), how the main thread talks to it (PyodideProxy, the web worker, ResultType), the Python helpers that start and stop Shiny apps (_shiny_app_registry, micropip installs, the queue that runs starts and stops one at a time), how output reaches the terminal, and the shared engine load-status pieces. Read before changing pyodide-proxy.ts, pyodide-worker.ts, usePyodide.tsx, or the loading screen.
---

# Python Engine (Pyodide)

How requests reach a running app (service worker, `fetchASGI`, WebSocket shim) is in
`requestFlow.md`. This document covers the engine itself. For R, see `rEngine.md`.

## Startup chain

`src/Components/App.tsx` calls `ensurePyodideProxyHandlePromise` (through `startEngine`) with the
shiny minor the app resolved to. It keeps one module-level promise per page, so every component
shares one Pyodide, and records the minor in `engineShinyMinors`. It runs:

1. `initPyodide` (`src/hooks/usePyodide.tsx`) — picks the Pyodide folder for the minor, checks
   its wasm, builds the proxy with `indexURL`, `lockFileURL`, and `loaderURL`, runs the setup
   Python (`load_python_pre`), reads the installed shiny version with `importlib.metadata`, and
   returns a `PyodideProxyHandle` with `ready: true` and `shinyVersion`. The bundled shiny uses
   `pyodide/` and its `pyodide-lock.json`, with no `loaderURL`. A minor from an earlier release
   (`pythonRelease(minor)`) uses `pyodide-<pyodide>/`, its `pyodide-lock-shiny-<minor>.json`,
   and `loaderURL = pyodide-<pyodide>/pyodide.mjs`, if a HEAD request finds that lock
   (`assetExists`); otherwise it falls back to the bundled setup. In that lock, stock Pyodide
   packages have an absolute jsDelivr URL as `file_name`, which Pyodide 0.27 resolves with
   `new URL(file_name, indexURL)`, so they load from the CDN (`pythonPackageVersions.md`). The
   service worker ignores other origins, so it does not touch those requests. See `shinyVersions.md`.
2. `initShiny` — only when the app mode needs Shiny (not `editor-terminal`). It does not import
   Shiny; it only calls `ensureOpenChannelListener` and sets `shinyReady: true`. Shiny is imported
   later, by `_start_app`.

`usePyodide` is a thin React hook that waits for that promise and stores the handle in state.
When it is given a new promise (an engine restart), it first resets the handle to not-ready.
`PyodideProxyHandle.runCode` runs REPL input with `printResult: true`; `tabComplete` goes through
Pyodide's console completer.

If `load_python_pre` throws, `initPyodide` still returns `ready: true` with `initError: true`
(the error is already recorded in the load-status store), and `shinyVersion` stays `""`. Errors
thrown before that point (unreachable wasm, failed `loadPyodide`) propagate, and `App.tsx` marks the
store `failed`.

## Engine restart

When a re-run or the version picker needs another shiny minor, `restartEngine` in `App.tsx` stops
the app, calls `PyodideProxy.terminate()`, resets the load-status store, clears the singleton with
`clearEngineSingleton`, and starts a new engine for the new minor. `WebWorkerPyodideProxy.terminate`
terminates the worker; `NormalPyodideProxy.terminate` throws, so with `?webworker=0` `App.tsx`
writes the files to `#code=` and reloads the page instead, on a page that starts from that hash.
Other pages keep the engine and show the version notice. The full flow is in `shinyVersions.md`.

## Loading another Pyodide version

A Pyodide loader only starts the runtime of its own version, and `src/pyodide/pyodide.js` (bundled
into the app and the worker) is the bundled version's loader. So `LoadPyodideConfig` has an
optional `loaderURL`, and `loadPyodideFrom()` in `src/pyodide-proxy.ts` calls the bundled
`loadPyodide` when it is unset, and otherwise dynamic-imports `loaderURL` and calls that module's
`loadPyodide` with the rest of the config. `NormalPyodideProxy.init` and the worker's `init`
message both use it. Since an engine restart makes a new worker, a restart can move between
Pyodide versions (for example 0.27.7 with Python 3.12 and the bundled 314 with Python 3.14) without
a page reload. The same setup Python in `usePyodide.tsx` runs on every one of these Pyodides, so
it has to work on each of their Python versions.

## PyodideProxy: worker vs normal

`src/pyodide-proxy.ts` defines the `PyodideProxy` interface and two classes, chosen by
`loadPyodideProxy`:

- `WebWorkerPyodideProxy` (default) — starts `pyodide-worker.js` as a module worker. Each call is
  a message sent with a fresh `MessageChannel` (`postMessageAsync`); the reply comes back on that
  port. `openChannel` and `makeRequest` instead transfer the client's `MessagePort` straight to
  the worker and do not wait for a reply.
- `NormalPyodideProxy` — runs Pyodide on the main thread. Used when the page URL has
  `?webworker=0` (`pyodideProxyType` in `App.tsx`). Handy for debugging in devtools. It cannot be
  terminated.

Differences between the two that can bite:

- On error, the worker rewrites a `PythonError`'s message with `shortFormatLastTraceback`, sends
  it through `errorToPostableErrorObject` (`src/postable-error.ts`), and the proxy writes it to
  stderr and rethrows. `NormalPyodideProxy.runPyAsync` does the same, but
  `NormalPyodideProxy.callPyAsync` does neither: errors are thrown with the full traceback and
  nothing is written to stderr.
- `callJS` (put in Python globals by `setupPythonEnv`) returns the JS result in normal mode. In
  worker mode it posts a `callJS` non-reply message, the main thread calls the function on
  `self`, and the return value is dropped.
- `runPyAsync` calls `loadPackagesFromImports(code)` before running code, in both modes.
  `callPyAsync` does not.

A failed worker `init` resets `pyodideStatus` to `"none"`, and the proxy checks
`response.error`, so a failed boot is never reported as success.

## Messages (`src/pyodide-worker.ts`)

`InMessage` types: `init`, `loadPackagesFromImports`, `runPythonAsync`, `tabComplete`,
`callPyAsync`, `openChannel`, `makeRequest`. Replies are `ReplyMessageDone` (with `value` or
`error`) or `ReplyMessageTabCompletions`. Messages the worker sends on its own are
`NonReplyMessage`: `output` (stdout/stderr text) and `callJS`. `callPyAsync` takes a name path
(`["os", "path", "join"]`), starts from `pyodide.globals`, and awaits the result if async.

## ResultType and processReturnValue

A `PyProxy` cannot cross the worker boundary, so callers pick a `ResultType`:

- `"none"` (default) — return nothing.
- `"value"` — `toJs()` on a `PyProxy`, else the plain value. Only works for simple data.
- `"printed_value"` — `repr()` string.
- `"to_html"` — calls the Python `_to_html` helper; returns a `ToHtmlResult` (`type: "html"` or
  `"text"`). Used by `src/Components/OutputCell.tsx`.

`processReturnValue` does the conversion and is shared by both proxies; the caller destroys the
`PyProxy` afterward. `printResult: true` also writes `repr(result)` to stdout.

## setupPythonEnv

Runs once per Pyodide, in both modes. It sets `js_pyodide` (the JS Pyodide object, used by
`_load_packages_from_dir`), builds a `pyodide.console.PyodideConsole` over `__main__` and keeps
its `complete` function for tab completion, injects `callJS`, and defines
`_short_format_last_traceback` (which trims frames before `<console>`/`<exec>`). It returns these
as `PyUtils`.

## load_python_pre (in `usePyodide.tsx`)

The setup code run by `initPyodide`. Because it goes through `runPyAsync`, any `import` in its
text triggers a package load; that is why `_to_html` and `_format_py_code` use
`importlib.import_module` for matplotlib and black. It:

- Stubs `_multiprocessing` and `ipykernel`/`ipykernel.comm` in `sys.modules`.
- Sets `MPLBACKEND=AGG`, puts `""` on `sys.path`, imports `ssl`, runs `pyodide_http.patch_all()`.
- Defines `_save_files(files, destdir, rm_destdir=True)` — writes text or binary files.
- Defines `_install_requirements_from_dir` — reads `requirements.txt`, skips names already in
  `micropip.list()`, `micropip.install`s the rest (URLs are treated as wheels), and installs the
  requirements of `[extras]` by hand because micropip skips extras for installed packages. It
  prints `Installing ...` lines, so they show in the terminal.
- Defines `_load_packages_from_dir` — runs `loadPackagesFromImports` on every `.py` file.
- Defines `_to_html`, `_format_py_code` (installs `tomli` and `black` with micropip on first use;
  called by `formatCode` in `App.tsx`), `_shiny_app_registry = {}`, `ShinyExpressAppModule`,
  `_start_app`, and `_stop_app`.

## Starting and stopping an app

`src/Components/Viewer.tsx` owns this. `setupAppProxyPath` picks one `app_<random>` name per
Viewer and registers it with the service worker; reruns reuse that name. `runApp`:

1. `callPyAsync(["_save_files"], [files, "/home/pyodide/<appName>"])` (wipes the dir first).
2. `callPyAsync(["_start_app"], [appName], { dev_mode })`, which: replaces Shiny's bookmark
   save/restore with functions that raise `NotImplementedError` (if that API exists); adds the
   app dir to `sys.path`; installs `requirements.txt`; loads packages from imports;
   `importlib.invalidate_caches()`; sets `SHINY_DEV_MODE=1` during import if dev mode; imports
   `<appName>.app` or wraps an Express app with `ShinyExpressAppModule`; stores it in
   `_shiny_app_registry[appName]`; removes the app dir from `sys.path`.
3. Points the iframe at `<appName>/`.

Requests then find the app through `_shiny_app_registry["<appName>"].app.call_pyodide`
(`src/messageporthttp.ts`, `src/messageportwebsocket-channel.ts`; see `requestFlow.md`).

`stopApp` (called by `Editor.tsx` before each `runApp`) clears the iframe, then
`_stop_app(appName)` awaits `app.stop()` for a `shiny.App`, deletes the registry entry, and pops
from `sys.modules` every module whose name starts with the app name or whose `__file__` is under
`/home/pyodide`. That second rule also unloads non-app scripts saved to `/home/pyodide` by
`App.tsx`. Because the app dir is only on `sys.path` during startup, an `import` that runs later
(inside a function) can fail to find app-local modules.

Each Viewer passes its `runApp` and `stopApp` through `makeAppRunQueue()`
(`src/app-run-queue.ts`), so they run one at a time, in order, for both engines. Without it, a
second Run during the first run's package loading overwrote the app dir, and the first run then
imported the new `app.py` before its packages were loaded (`ModuleNotFoundError`,
posit-dev/shinylive#298). A queued start that has not begun is skipped when a later start is
queued behind it.

## stdout and stderr

`App.tsx` passes `terminalInterface.echo` / `.error` as stdout/stderr. `Terminal.tsx` points them
at xterm (`error` in red) once it mounts; before that they log to the console. In worker mode,
Pyodide's `stdout`/`stderr` options post `output` messages that `WebWorkerPyodideProxy`'s
`onmessage` forwards to the callbacks. In worker mode, Python errors from `runPyAsync` and
`callPyAsync` also go to stderr through the proxy, so an app that fails in `_start_app` shows its
traceback both in the terminal and in the Viewer error.

## Load status (shared with R)

- `src/load-status.ts` — one observable store per engine (`loadStatusStore("python" | "r")`),
  kept at module level because loading starts before React mounts. Stages: `idle`,
  `engine-download`, `engine-start`, `ready`, `failed`. `set()` cannot leave `failed`, so a later
  error cannot hide the first cause; only `reset()`, called by an engine restart, returns the
  store to `idle`. `get()` returns a stable object (required by
  `useSyncExternalStore`).
- `src/engine-load-guard.ts` — `checkEngineAssetReachable` fetches `pyodide.asm.wasm` (or
  `R.wasm`) and checks the HTTP status and the `\0asm` magic bytes, then cancels the body. This
  exists because `loadPyodide()` and webR's `init()` hang forever on a missing wasm. A valid but
  wrong wasm still hangs; there is no timeout. `assetExists` is a plain HEAD check, used for the
  optional per-version lock (`pyodide-<version>/pyodide-lock-shiny-<minor>.json`) and webR image
  files.
- `src/hooks/useLoadStatus.ts` — `useSyncExternalStore` wrapper.
- `src/Components/LoadingStatus.tsx` — spinner with the stage text, shown at once (no delay). At
  `ready` the text follows the app start step (`appStage` in the store): "Starting Shiny…"
  (`import shiny`, about a second on a fresh engine), "Installing requirements…" (only with a
  requirements.txt), "Loading packages…", then "Running app.py…" (the app's own imports, often the
  longest). The two download steps add "(3 of 7)" while downloads are in flight. `_start_app`
  reports each step through `_report_app_stage`, which calls `js.shinyliveAppStage` (defined by
  the worker, which posts an `appStage` non-reply message); on a main-thread Pyodide the function
  is absent and the text stays "Starting app…". R reports no steps; its `ready` text stays
  "Loading packages and starting app…", since R's `.start_app` installs any missing R packages
  (`webr::install`). After the app starts the screen hides, before the app page has connected
  and drawn its first outputs.
  For Python, `StageLine` splits the text at its first space into two equal grid columns that meet
  under the centre of the animation, so the line does not jump sideways as the text changes. R
  shows one plain centred line and no progress bar.
  For Python, a thin bar sits between the animation and the text. `progressFraction` gives each
  step a share (`STEPS`, from step times measured on a cached load), and the two download
  steps fill their share by count. The last step (running the app) has no share, so reaching it
  fills the bar; the loading screen goes away when it finishes. `setAppStage` starts the count over, so each step counts only
  its own downloads. The total still grows within a step as Pyodide finds more imports, so the
  component holds the furthest point reached and the bar never moves backwards. Viewer passes a
  new `runId` on every `runApp`, and `LoadingStatus` uses it as the `key` of `ProgressBar` only, so
  the bar starts over while the hex animation keeps running (keying all of `LoadingStatus` would
  replay the animation's fade-in at each start). The run id also goes to `_start_app(run_id=...)`
  and back with each step: a re-run can begin while the older `_start_app` is still running in the
  worker, so `setAppStage` ignores steps whose id is not the one given to `resetAppProgress`. In the
  worker, `createCountingSwitch` (src/package-downloads.ts) turns download counting off when the
  newest start reaches "app-run" or ends (`_start_app` reports the end in a `finally`, so failures
  count too) and on again at its next step, so fetches made by a running app are not counted.
- **Known limit, pages with several apps:** the load-status store is one per engine, and a page runs
  one engine for all its apps (a Quarto page with several Python apps), so app steps and download
  counts from different apps would mix: app B's start resets app A's step, and every screen shows
  whichever app reported last. Each Viewer registers with `registerViewer()`; while more than one
  Viewer is on the engine, the loading screen hides the app steps and counts once the engine is
  ready, showing only "Starting app…" with a full bar (one last step, like R). The engine steps are shown,
  since the engine really is shared. Showing per-app steps would need `_start_app` to send its app
  name and the store to key the step by app; download counts still could not be split per app,
  because they come from one shared `fetch` wrapper.
- `src/package-downloads.ts` — `countPackageDownloads` wraps the worker's global `fetch` and
  counts `.whl`/`.zip` downloads (started, and finished once a clone of the body is read).
  Pyodide's `loadPackage` only logs "Loading a, b, c" and "Loaded a, b, c" per batch, so fetch is
  the only per-package signal; it also catches micropip wheels. The worker posts the totals as a
  `packageDownloads` non-reply message, `WebWorkerPyodideProxy` passes them to
  `setPackageDownloads`, and `Viewer` calls `resetAppProgress()` before each Python app
  start. The total grows in steps, one per `loadPackagesFromImports` batch. Worker mode only;
  R has no count.

For Python, `initPyodide` sets `engine-download` before the wasm check and `loadPyodideProxy`
(so it covers download and interpreter boot), `engine-start` before `load_python_pre`, then
`ready`. `Viewer.tsx` shows `ViewerError` with `kind="engine"` when the store is `failed`.
