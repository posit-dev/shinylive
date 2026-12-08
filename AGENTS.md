# AGENTS.md

This file provides guidance to coding agents (Claude Code, Codex, and others) when working with code in this repository.

Shinylive runs Shiny apps entirely in the browser: Python apps on Pyodide, R apps on webR. This repo builds the JS/CSS/wasm bundle (`build/`), the Examples/Editor site (`site/`), and the deployable `_shinylive/` directory. The Python and R `shinylive` packages (separate repos) consume the bundle for `shinylive export` and Quarto.

## Commands

Setup (once): `make submodules`, then `make all` (downloads Pyodide and webR, builds the shiny wheel from the `packages/py-shiny` submodule, copies the Pyodide of each earlier shinylive release listed in `shiny_versions.json`, checks the bundle against that file, builds everything). Python tooling lives in `venv/`, which `make` creates with [uv](https://docs.astral.sh/uv/getting-started/installation/); targets that use Python stop if `uv` is not installed. In a new worktree, `make ai-setup` does both and shares `downloads/` with every other worktree; `make ai-teardown` cleans up before the worktree is removed (Conductor runs both, from `.conductor/settings.toml`).

- `make serve` / `make serve-r` — build, watch `src/`, and serve the Python / R site with live reload
- `make buildjs` — rebuild only the JS from `src/` (`scripts/build.ts`, esbuild). `--prod` minifies, `--r` makes webR the default engine
- `make type-check` — `tsc --noEmit` over everything, including tests (swc does not check types)
- `make test-unit` — jest unit tests (`src/**/*.test.ts` and `.test.tsx`); no build or Python needed
- `npx jest src/utils.test.ts` / `npx jest -t "name"` — one test file / test name
- `make test-scripts` — pytest tests for the Python build scripts in `scripts/`; no build needed
- `make test-deps` — once, installs pytest deps, Shiny from the `packages/py-shiny` submodule (the bundled shiny), and chromium
- `make test-examples`, `make test-examples-intent`, `make test-site`, `make test-loader` — browser tests; need `make all` first
- `venv/bin/pytest tests/test_site_editor.py -k "name"` — one browser test
- `EXAMPLES_ENGINE=py|r` and `EXAMPLES_SHARD=1/3` — run part of the example suite; `SITE_SHARD=1/3` does the same for `make test-site`
- `make examples-check-index` — every example on disk must be listed in `examples/index.json`
- `make update_shiny_versions` — recompute `shiny_versions.json`: R from CRAN (the last five minors), Python from `python_releases` plus the bundled shiny in `shinylive_lock.json`
- `make update_packages_lock` — regenerate `shinylive_lock.json` after editing `shinylive_requirements.json`

Formatting is Prettier with `prettier-plugin-organize-imports`; ESLint config is in `package.json` (note `no-floating-promises` and `consistent-type-imports` are errors).

## Architecture

**Request flow.** A Shiny app has no real server. `src/shinylive-sw.ts` is a service worker that intercepts any request under `/app_<id>/` and hands it to the engine with `fetchASGI` (`src/messageporthttp.ts`). For Python, that calls the ASGI app looked up in Pyodide's `_shiny_app_registry`; for R, it goes through httpuv (`makeHttpuvRequest`). The service worker also injects `<script src="shinylive-inject-socket.js">` into app HTML. That shim (`src/shinylive-inject-socket.ts`) is bundled into the service worker as a string by `injectSocketPlugin` in `scripts/build.ts`, and replaces the app's WebSocket with a MessagePort channel (`src/messageportwebsocket*.ts`). Service workers only work over https or localhost, so the site must be served from `127.0.0.1`/`localhost`.

**Engines.** Pyodide runs in a web worker (`src/pyodide-worker.ts`) behind `src/pyodide-proxy.ts`; webR runs behind `src/webr-proxy.ts`. The React hooks `src/hooks/usePyodide.tsx` and `src/hooks/useWebR.tsx` start them and install Shiny. `runApp` resolves which bundled shiny version an app runs from its `requirements.txt` or `DESCRIPTION` before the engine starts, and a re-run that needs another version restarts the engine (`memory-bank/shinyVersions.md`). `src/Components/App.tsx` picks the engine (`AppEngine = "python" | "r"`) and the layout mode (examples browser, editor+terminal+viewer, app-only, exported app). It also reads the URL hash (`#code=`, `#gist=`, an example name, `h=0`).

**Build outputs.** `scripts/build.ts` runs four esbuild contexts: the app (`App.tsx`, `Editor.tsx` → `site/shinylive/`, which is a symlink into `build/shinylive/`), the workers, `codeblock-to-json` (used by Quarto), and the service worker (`build/shinylive-sw.js`). It also regenerates the examples JSON from `examples/` and writes `site/*.html` for the chosen engine. The `_shinylive` make target builds the site twice, once per engine, into `_shinylive/py` and `_shinylive/r`; each copy drops the other language's files (no webR in `py/`, no Pyodide or pyright in `r/`), since each page starts only its own engine. `export_template/` holds the HTML for `shinylive export`.

**Python packages.** Each shiny version runs on exactly one Pyodide. The build bundles one py-shiny, built from the `packages/py-shiny` submodule (py-shiny `main`, so often a dev build such as `1.9.1.dev30`), on the Pyodide in the `Makefile`, with the wheels pinned in `shinylive_lock.json`. Only shiny is built from a submodule; every other package, htmltools, shinywidgets and faicons included, is a pinned PyPI release. Prefer PyPI releases: build a package from a submodule only while you need unreleased code (for example to debug or test a fix), and move it back to a PyPI pin once that is released. `make check-packages` compares the bundled versions with PyPI. Older shiny versions keep the Pyodide and packages of the shinylive release that shipped them: `python_releases` in `shiny_versions.json` lists them, and `make shiny_releases` copies each release's Pyodide into `build/shinylive/pyodide-<version>/` for the site only; `make dist`, and so exports and Quarto, carry just the bundled shiny. The deployed site (`_shinylive/`, both `py/` and `r/`) must stay under the GitHub Pages 1 GB limit, so do not add large files to the site; for this reason the stock Pyodide packages of earlier releases load from the Pyodide CDN (jsDelivr) instead of being copied, so older shiny versions need cdn.jsdelivr.net at runtime; the bundled shiny does not. Examples have no pin, so they run the bundled shiny. Check its version in `shinylive_lock.json` before using a newer Shiny API in an example. See `memory-bank/pythonPackageVersions.md`. R apps choose a shiny version only in a build made with `R_SHINY_IMAGE_BASE_URL` set; by default R has one library image.

**Browser tests.** `tests/` is pytest + Playwright against the built `_shinylive/` over a static server. It does not depend on the Python `shinylive` package, which would be a circular dependency; `tests/export_app.py` assembles static exports from `build/` instead. Every test needs the `examples` or `site` marker. See `tests/README.md` before adding tests.

## Memory bank

`memory-bank/` holds architecture notes with YAML frontmatter (`title`, `description`). **Before exploring the codebase**, use the `memory-bank` skill (`.agents/skills/memory-bank/`) to list the documents and read the relevant ones. Update them when you learn something that would have saved time, or when you change the architecture they describe. Keep each document's frontmatter in sync with its content.

Project skills live in `.agents/skills/`; `.claude/skills` is a symlink to it.
