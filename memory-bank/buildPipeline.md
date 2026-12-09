---
title: Build Pipeline
description: What `make all`, `make ai-setup`/`ai-teardown` and the shared download cache, `scripts/build.ts`, `make dist`, and `_shinylive` actually do, where Pyodide, webR, the Pyodide folders of earlier shinylive releases, and the per-shiny-version R library images come from, what `R_SHINY_IMAGE_BASE_URL` switches on, and how build/, site/, and _shinylive/ relate. Read before changing the Makefile or build.ts, bumping Pyodide or webR, or when a build output is missing or stale.
---

# Build Pipeline

## Downloads and `make ai-setup`

Every file the build downloads goes into `downloads/` first and is copied from there: the Pyodide
tarball, the extra Pyodide packages (`downloads/pyodide-packages/`), the R library images
(`downloads/r-shiny-<version>/`, `downloads/r-shiny-image-<exact>/`), and the libsass wheel. The
earlier shinylive releases are the exception: their archives (about 400 MB each) go to a temp
folder and are deleted, and the finished `pyodide-<version>/` folder is saved instead, in
`downloads/shiny-releases/<folder>-<key>/`, keyed by a hash of that folder's `python_releases`
entries and the script's `STAMP_FORMAT`. Downloads go through `scripts/cached_download.sh` (Makefile) or
`_download_to()` in `scripts/pyodide_packages.py`. Both stop a stalled transfer after 60 seconds
and retry, write to a temp name and rename when complete (so a killed or parallel build never leaves
a partial file), and touch a file they reuse.

`make ai-setup` (what Conductor's setup script runs) makes `downloads/` a link to
`$(SHINYLIVE_USER_CACHE)/build-downloads` (`~/Library/Caches/shinylive/` on macOS, the same folder
the Python and R shinylive packages keep their assets in; their cleanup only removes
`shinylive-<version>` folders). It then checks out the submodules from bare mirrors in
`$(SHINYLIVE_USER_CACHE)/git-mirrors` (`scripts/submodules_from_mirrors.sh`: only new commits come
from GitHub, with full history and tags, and `--dissociate` so the checkout does not need the
mirror). Mirrors fetch only branches and tags, not GitHub's `refs/pull/*`; a mirror made earlier
with `git clone --mirror` is switched over on the next run. It then runs `make all`. So a new
worktree downloads nothing another worktree already has.

Builds touch the shared files they reuse, so a file's time shows when it was last used. The
Pyodide tarball is the exception: every worktree's `build/shinylive/pyodide` is compared with its
time, so touching it would make the other worktrees unpack Pyodide again. While `downloads/` is the
shared link, `scripts/fetch_shiny_releases.py` does not prune it, since worktrees on other branches
may list other releases; in a `downloads/` of its own it removes stock locks and saved release
folders that `python_releases` no longer uses.

`make ai-teardown` (Conductor's archive script) removes the link (never the cache), the worktree's
build output, `venv/` and `node_modules/`, and deletes shared files untouched for 90 days (a saved
release folder is removed whole, by the folder's time). It always keeps the Pyodide tarball of the
worktree's own `PYODIDE_VERSION`, since that file is never touched. It never prunes the git
mirrors. CI does not use the link; it caches only `downloads/shiny-releases` and
`downloads/pyodide-lock-*.json` (`ciAndRelease.md`).

## What `make all` does

`all` lists its prerequisites in order, and the Makefile is run serially, so they run top to
bottom:

1. `node_modules` — `npm ci`, only when `package.json` is newer.
2. `build/shinylive/style-resets.css` — copied from `src/style-resets.css`.
3. `build/shinylive/shiny_version_cases.json` — copied from the repo root (see
   `shinyVersions.md`).
4. `build/shinylive/pyodide` — downloads `pyodide-$(PYODIDE_VERSION).tar.bz2` from the Pyodide
   GitHub release into `downloads/`, then untars it into `build/shinylive/` (the tarball's top
   folder is `pyodide/`). `*test*.tar` and `node_modules` are left out.
5. `build/shinylive/webr` (the phony `webr` target, so it runs every time) — copies
   `node_modules/webr/dist/` (the npm `webr` version in `package.json`), then downloads the R
   library image: `library.data.gz` and `library.js.metadata`, the prebuilt R package library.
   - With `R_SHINY_IMAGE_BASE_URL` empty (the default), it downloads one image from the
     `r-wasm/shiny` release `v$(R_SHINY_VERSION)` into `webr/`.
   - With it set, it downloads `$(R_SHINY_IMAGE_BASE_URL)/v<exact>/` into `webr/shiny-<minor>/`
     for each R minor in `shiny_versions.json`, and copies the newest one to `webr/`.

   Finally a `sed` strips `if(!hasByteServing)` from `R.js` so Emscripten downloads whole files
   (GitHub Pages does not cache partial-content responses).
6. `pyodide_js` — copies `pyodide.mjs` to `src/pyodide/pyodide.js`, plus `pyodide.d.ts` and
   `ffi.d.ts`. These three files are tracked in git, so a Pyodide bump shows up as a diff in
   `src/pyodide/`. `scripts/build.ts` bundles them into the app and worker.
7. `pyodide_packages_local` — copies the shiny and libsass
   wheels from `packages/` into `build/shinylive/pyodide/`. Each copy depends on the wheel in
   `packages/`, so a missing wheel is built (or, for libsass, downloaded) here.
8. `update_packages_lock_local` — refreshes the local entries in `shinylive_lock.json`.
9. `shiny_versions_python` — `scripts/update_shiny_versions.py --python` lists the bundled shiny
   from the lock in `shiny_versions.json` (no network). Then
   `build/shinylive/shiny_versions.json` is copied from the repo root.
10. `retrieve_packages`, `update_pyodide_lock_json` — fetch the lock's wheels and write
    `pyodide/pyodide-lock.json`. See `pythonPackageVersions.md`.
11. `shiny_releases` — `scripts/fetch_shiny_releases.py` copies the Pyodide of each
    `python_releases` entry into `build/shinylive/pyodide-<pyodide>/`, with one
    `pyodide-lock-shiny-<minor>.json` per release. It copies a saved folder from
    `downloads/shiny-releases/` when one matches `python_releases`; otherwise it downloads each
    `shinylive-<version>.tar.gz` to a temp folder, builds the folder, and saves it. See
    `pythonPackageVersions.md`.
12. `check_shiny_bundle` — `scripts/check_shiny_bundle.py` (run as
    `python3 -m scripts.check_shiny_bundle`, since it imports from `scripts/`) checks the locks and files (and, with
    `R_SHINY_IMAGE_BASE_URL` set, the per-minor images) against `shiny_versions.json`, and fails
    the build on any mismatch.
13. `create_typeshed_json` and `copy_pyright` — the editor's type checker (below).
14. `build/export_template/index.html` and `build/export_template/edit/index.html` — copied from
    `export_template/`.
15. `_shinylive` — the only step that runs `scripts/build.ts`: `buildjs-prod`, then
    `cp -Lr site/. _shinylive/py`; then `buildjs-prod-r`, then `cp -Lr site/. _shinylive/r`.
    Each page starts only its own engine, so each copy drops the other language's files: `py/`
    loses `shinylive/webr/`, and `r/` loses `shinylive/pyodide/`, `shinylive/pyodide-<version>/`
    and `shinylive/pyright/`. In `py/`, `prune_unlisted_packages` also drops the wheels and zips
    in `pyodide/` that its `pyodide-lock.json` does not list.

Versions live at the top of the `Makefile`: `PYODIDE_VERSION`, `R_SHINY_VERSION` (the single R
image used when `R_SHINY_IMAGE_BASE_URL` is empty), and `LIBSASS_WHEEL`. The webR version is the
npm dependency. The shiny versions are in `shiny_versions.json`.

`R_SHINY_IMAGE_BASE_URL` is exported to `scripts/build.ts`, which defines
`process.env.R_SHINY_IMAGES` in the `app` context as whether the variable is non-empty. The R
runtime is version-aware only when it is true (`shinyVersions.md`). A build without it downloads
no `webr/shiny-<minor>/` images.

## What `make all` does not do

- `make submodules` — must be run first, or the wheel versions come out empty.
- `make packages` — runs `clean-packages` and rebuilds the shiny wheel.
  `make all` only builds a wheel when the file for the current version is missing, so new
  submodule code with an unchanged version keeps the old wheel. Run `make packages` after
  updating a submodule.
  Shiny serves each HTML dependency under `lib/<name>-<version>/`, and in Pyodide its
  `StaticFiles` (`shiny/http_staticfiles.py`) strips that prefix with an unescaped regex, so
  a `+` in a version (such as a local part, `+g<sha>`) made every file 404 (widgets render
  blank). `_set_static_files_route_path()` in `src/hooks/usePyodide.tsx` works around this
  by setting `scope["route_path"]`, which that class uses instead of the regex. A locally
  built wheel must still have no local part: py-shiny drops it with
  `local_scheme = "no-local-version"`. If you build another package from a submodule while
  debugging, drop it too, for example by setting `SETUPTOOLS_SCM_PRETEND_VERSION` (computed with
  `setuptools_scm`, in `requirements-dev.txt`), as the old shinywidgets rule did. The version is in the wheel's file name, Pyodide fetches the wheel with a raw `+` in
  the URL, and shinylive.io is served from S3, which reads a raw `+` in a path as a space
  (see rust-lang/crates.io#4891), so the wheel would not be found. Python versions allow
  letters such as a commit hash only after `+`, so the hash cannot be kept another way.
- `make update_packages_lock` — regenerates all of `shinylive_lock.json` from
  `shinylive_requirements.json`, with PyPI packages at the version each entry names (`latest` or
  exact). Run it after editing
  `shinylive_requirements.json`.
- `make update_shiny_versions` — recomputes `shiny_versions.json`, including the R window from
  CRAN. `make all` only refreshes the Python entries.
- `make dist`, `make test-deps`, `make test-scripts`, and the other tests.

`make all` does change tracked files: `shinylive_lock.json` (via `update_packages_lock_local`),
`shiny_versions.json` (via `shiny_versions_python`), and `src/pyodide/*`.

## `scripts/build.ts`

Flags (read from `process.argv`):

- `--prod` — minify and set `process.env.NODE_ENV` to `"production"`.
- `--r` — make `"r"` the engine written into the site HTML (default `"python"`).
- `--watch` — keep all four contexts watching.
- `--serve` — implies `--watch`, and serves the site.
- `--test-server` — serve without watching and without opening a browser (`npm run test-server`).
- `--metafile` — write `esbuild-metadata.json` for bundle size analysis.

`buildSiteHtml()` runs first. It copies each file in `site_template/` to `site/`, replacing
`{{APP_ENGINE}}` and `{{GOOGLE_TAG_MANAGER_SCRIPT}}` (filled only when `GOOGLE_TAG_MANAGER_ID` is
set, as in `.github/workflows/build.yml`). Because every run rewrites `site/*/index.html`, the
site's engine is whatever the last run chose. After `make all` that is R.

The four esbuild contexts in `buildmap`:

| Context | Entry points | Output |
| --- | --- | --- |
| `app` | `src/Components/App.tsx` (as `shinylive`), `src/Components/Editor.tsx` | `site/shinylive/` = `build/shinylive/`, code-split into `[name]-[hash]` chunks |
| `worker` | `pyodide-worker.ts`, `load-shinylive-sw.ts`, `run-python-blocks.ts`, `lzstring-worker.ts` | `build/shinylive/` |
| `codeblock-to-json` | `src/scripts/codeblock-to-json.ts` (es2022, used by Quarto) | `build/scripts/` |
| `shinylive-sw` | `src/shinylive-sw.ts` | `build/shinylive-sw.js` |

The `app` and `worker` contexts mark the Node-only imports inside `pyodide.js` (`node:fs`,
`node-fetch`, ...) as external. `worker` also leaves `./shinylive.js` external, since
`run-python-blocks.ts` loads the app bundle at runtime.

Plugins on the `app` context:

- `chunk-cleaner` — on each build start, deletes `build/shinylive/chunk-*` so old hashed chunks do
  not pile up.
- `example-builder` — on each build start, calls `buildExamples()` from
  `scripts/build_examples_json.ts`. It skips the work unless some file under `examples/` is newer
  than `build/shinylive/examples.json`. Otherwise it reads `examples/index.json` for the order and
  each app's `about.txt` for the title, and writes every file (base64 for binary) into
  `examples.json`. Example files are not esbuild watch inputs, so editing one does not trigger a
  rebuild or live reload.

`injectSocketPlugin` on the `shinylive-sw` context resolves `virtual:shinylive-inject-socket` by
running a separate unminified esbuild build of `src/shinylive-inject-socket.ts` and returning the
result as a text module. The service worker then serves that string as
`shinylive-inject-socket.js`. On a build error it still returns watch files, so watch mode
recovers once the shim is fixed.

## Serving and live reload

With `--serve` or `--test-server`, esbuild serves `site/` on port 3001, and a Node proxy on port
3000 adds `cross-origin-opener-policy: same-origin`,
`cross-origin-embedder-policy: credentialless`, and `cross-origin-resource-policy: cross-origin`.
When the proxy sends `/shinylive/shinylive.js`, it prepends a snippet that, on `localhost`,
listens to esbuild's `/esbuild` event stream and reloads the page on `change`. Only `--serve`
watches, so only it emits changes. With `--serve`, the browser opens `http://localhost:3000/examples`
after one second if no page has connected.

## Directory layout

- `build/` — the real output (git-ignored): `shinylive/` (bundles, `pyodide/` with the bundled
  shiny, `pyodide-<version>/` for earlier releases, `webr/` with any `shiny-<minor>/` images,
  `pyright/`, `examples.json`, `shiny_versions.json`, `shiny_version_cases.json`, CSS),
  `shinylive-sw.js`, `scripts/`, `export_template/`.
- `site/` — tracked except the generated `*/index.html`. `site/shinylive` and
  `site/shinylive-sw.js` are tracked symlinks into `build/`.
- `_shinylive/` — the deploy folder. Only `_redirects` and `favicon.ico` are tracked; `py/` and `r/`
  are copies of `site/` with symlinks resolved (`cp -L`), each with only its own language: `py/`
  has Pyodide (including the `pyodide-<version>/` folders, about 105 MB for 0.27.7, minus the
  wheels and zips in `pyodide/` that its lock does not list) and pyright, `r/` has webR.
  `build/scripts/` and `build/export_template/` are not in it. GitHub Pages allows 1 GB for a
  published site. `_shinylive/` is about 500 MiB (Dec 2026: `py/` 435 MiB, `r/` 65 MiB); keep large
  files out.
- `export_template/` — the HTML that the Python and R `shinylive export` commands fill in
  (`{{REL_PATH}}`, `{{APP_ENGINE}}`, `{{#title}}`, `include_in_head`, ...). `edit/index.html`
  redirects to `../index.html?_shinylive-mode=editor-terminal-viewer`.

## `make dist`

`dist` depends on `buildjs` (a non-minified, Python-default build), not on `all`. It copies
`build/` to `shinylive-$(SHINYLIVE_VERSION)/` (`cp -LR`), deletes the copy's
`shinylive/pyodide-[0-9]*` folders, runs `prune_unlisted_packages` on the copy's
`shinylive/pyodide/`, tars the copy into `dist/shinylive-<version>.tar.gz`, and removes the copy.
The copy is git-ignored, in case a failed run leaves it behind. So the tarball is `build/` with one
py-shiny (the bundled one), minus the wheels and zips that `pyodide-lock.json` does not list (see
`pythonPackageVersions.md`), and needs a prior `make all` for Pyodide, webR, and the wheels. `build.yml` runs it only on a
release, after checking that the tag matches `package.json`'s version.

## Editor type checking

- `scripts/create_typeshed.py` deletes `typings/<pkg>` and runs `pyright --createstub` for
  htmltools, shiny, shinywidgets, and shinyswatch, for Python `3.14` (hard-coded
  `PYODIDE_PYTHON_VERSION`). It stubs whatever versions are installed in `venv/`, not the bundled
  wheels. It bundles those stubs, `typeshed/stdlib` (the `typeshed` git submodule, minus a skip
  list), and a `pyrightconfig.json` into `build/shinylive/pyright/typeshed.en.json`.
- `copy_pyright` copies `src/pyright/` (a prebuilt browser `pyright.worker.js` from the
  `pyright-browser` branch of posit-dev/pyright; see `src/pyright/README.md`) into
  `build/shinylive/pyright/`. `src/language-server/pyright-client.ts` loads both files.
- `PYODIDE_PYTHON_VERSION` in `create_typeshed.py` and the Python tag in `LIBSASS_WHEEL` must be
  changed by hand when a Pyodide bump changes the Python version or platform tag. A Pyodide bump
  does not touch the `pyodide-<version>/` folders of earlier releases.
