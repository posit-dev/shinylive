---
title: Python Package Versions in Shinylive
description: Where the Python package versions come from. The bundled shiny (from the packages/ submodule, which follows py-shiny main or sits on a release tag) uses shinylive_requirements.json, shinylive_lock.json, and pyodide-lock.json, built by scripts/pyodide_packages.py; older shiny versions reuse the Pyodide of earlier shinylive releases (python_releases in shiny_versions.json, copied by scripts/fetch_shiny_releases.py into pyodide-<version>/ for the site only, with stock Pyodide packages loaded from the jsDelivr CDN to stay under the GitHub Pages 1 GB limit, so older versions need cdn.jsdelivr.net reachable at runtime). Also covers scripts/check_shiny_bundle.py, update_shiny.yml, how to add a release, and why py-shiny main's docs are not a safe guide when updating example apps.
---

# Python Package Versions in Shinylive

Python apps run against the wheels listed in `shinylive_lock.json`, on top of the base Pyodide
packages. The lockfile is generated from `shinylive_requirements.json` with
`make update_packages_lock`.

Only shiny is built from a git submodule, `packages/py-shiny` (`make packages`); its version is
read from the submodule's source by the `Makefile`. So the Shiny that examples see is the
submodule's commit, not the latest PyPI release. The submodule usually follows py-shiny `main`,
so the bundled shiny is often a dev build (for example `1.9.1.dev30`). To ship a release instead
of a dev build, check out its tag in the submodule (`git checkout v1.9.0`), run `make packages`
and `make all`, and drop that minor from `python_releases` (see "Adding a release"). Today it is
on `v1.9.0`, so the site shows no dev version. A manual `update_shiny.yml` run moves it back to
`main`.

For now, shinywidgets is also built from a submodule, `packages/py-shinywidgets`
(`make package-shinywidgets`, `"source": "local"`), so the site gets posit-dev/py-shinywidgets#562,
which lifts the `k3d<3.3` cap, before it is released. TODO(release): once that release is on PyPI,
remove the submodule and its `SHINYWIDGETS_*` Makefile rules, and pin the release as a `pypi`
source again.

Every other package, htmltools and faicons included, is a PyPI release pinned to an
exact version in `shinylive_requirements.json`, with its sha256 in `shinylive_lock.json`. Prefer
PyPI releases: build a package from a submodule only while you need unreleased code, for example
to debug or test a fix before its release, and move it back to a PyPI pin once that is released.
(htmltools, shinywidgets and faicons were submodules until they moved to PyPI pins.) To move a
pin, edit its `version` and splice the entry from `_get_pypi_package_info(name, version)` into the
lock. `make update_packages_lock` would also move every `"latest"` entry to its newest PyPI
release, so use it only when that is wanted.
`make check-packages` prints each bundled package next to its newest PyPI release and fails when a
shiny-family package (shiny, htmltools, shinyswatch, shinywidgets, faicons, shinychat) is behind.

That is the one shiny this build bundles, on the Pyodide in the `Makefile`. Each shiny version runs
on exactly one Pyodide, so older shiny versions are not built here: the site reuses the Pyodide
and packages of the shinylive release that shipped them (see "Older shiny versions" below). How an
app picks a version is in `shinyVersions.md`.

## The three files

- `shinylive_requirements.json` (hand-edited) — the top-level packages to add to Pyodide. Each
  entry has `name`, `source` (`"local"` or `"pypi"`), and `version` (`"latest"` or an exact
  version; ranges are not supported). Extra keys such as `comment` are ignored.
- `shinylive_lock.json` (generated, tracked) — every added package and its dependencies, with
  `version`, `filename`, `sha256`, `url`, `depends`, and `imports`. Local packages have
  `sha256: null` and `url: null`, because local wheel builds are not byte-for-byte reproducible.
- `build/shinylive/pyodide/pyodide-lock.json` (generated, not tracked) — Pyodide's own package
  index, which Pyodide reads at runtime. It is rebuilt from a saved copy of the original plus
  every package in `shinylive_lock.json`.

## `scripts/pyodide_packages.py`

One subcommand per Makefile target. All run inside `venv/` (made by `uv venv`, filled by `uv pip install`) with `requirements-dev.txt`
(`pkginfo`, `requirements-parser`, `packaging`) installed.

- `generate_lockfile` (`make update_packages_lock`) — reads every requirement. Local packages get
  their info from the one wheel in `packages/` whose name starts with `<name>-` (exactly one must
  exist), read with `pkginfo`. Both lock targets depend on those wheels in the Makefile
  (`LOCAL_WHEELS`), and each wheel's rule removes older copies before building. PyPI packages come from `https://pypi.org/pypi/<name>[/<version>]/json`;
  `_find_pypi_meta_with_wheel` takes the first `py3-none-any.whl`, and if the chosen release has
  none, walks back to the newest release that does. `_recurse_dependencies_lockfile` then adds
  each dependency that is not already in the lockfile or in the original Pyodide lock, always at
  the latest pure-Python version. Lockfile keys and both checks use the PEP 503 name
  (`packaging.utils.canonicalize_name`), because Pyodide looks packages up by it and parents
  spell dependencies either way (`jupyterlab_widgets`). Version constraints in dependencies
  are ignored. The whole file is replaced.
- `update_lockfile_local` (`make update_packages_lock_local`, part of `make all`) — refreshes only
  the `local` entries from the wheels in `packages/`, merges them into the existing lockfile, and
  fetches any dependency that is now missing. PyPI entries keep their pinned versions, and
  dependencies that are no longer needed are not removed.
- `retrieve_packages` (`make retrieve_packages`) — for each lockfile entry, copies local wheels
  from `packages/` and downloads PyPI wheels into `build/shinylive/pyodide/`. A file already on
  disk is kept if its SHA256 matches. Downloads are checked against the lockfile SHA256.
- `update_pyodide_lock_json` (`make update_pyodide_lock_json`; the Python function is
  `update_pyodide_pyodide_lock_json`) — loads the original Pyodide lock via
  `orig_pyodide_lock()`, adds each lockfile package with `install_dir: "site"`, and computes the
  SHA256 of local wheels from `packages/`. It then appends `EXTRA_DEPENDENCIES` (jinja2 for pandas,
  setuptools for palmerpenguins, anyio for Pyodide's starlette) and drops `OMIT_DEPENDENCIES` (shiny
  from shinychat, to break a cycle). The result is written without indentation. Before writing, it
  fails if the new lock lists a file that is not on disk (except the `*-tests.zip` archives the
  Makefile never unpacks; keep that skip in sync with the Makefile's `tar --exclude`). The Make
  target depends on `retrieve_packages`, so lockfile wheels are there first.
- `prune_unlisted_packages <dir>` (run by `make _shinylive` and `make dist`) — deletes every
  `.whl` and `.zip` in a *copy* of the Pyodide directory (and a wheel's `.whl.metadata`) that the
  copy's `pyodide-lock.json` does not list: older versions from earlier lock files, Pyodide's
  copies of packages the lockfile replaces, and shared libraries Pyodide's tarball carries but its
  lock no longer names (an older `libopenblas`, `libopenssl`, test libraries). Pyodide only fetches
  a shared library when a loaded package lists it in `depends`, by the lock's `file_name`, so
  nothing can load these. Files Pyodide lists, such as `numpy_tests`, stay, and so does
  `python_stdlib.zip`, which Pyodide loads by name. It refuses to run on `build/shinylive/pyodide/`,
  which keeps every file, so dropping a replacement from
  `shinylive_requirements.json` brings Pyodide's own wheel back without a clean build. `make dist`
  copies `build/` to prune it, rather than tarring `build/` through a symlink. It only looks at
  `pyodide/`; the `pyodide-<version>/` folders of earlier releases are already trimmed by
  `fetch_shiny_releases.py`. `make test-scripts` (pytest over `scripts/`) tests this pruning and
  `orig_pyodide_lock()`.

`orig_pyodide_lock()` keeps `pyodide-lock.orig.json` next to `pyodide-lock.json`, so the script
can be run again without stacking additions. It copies the current file over it when the copy
is missing or when the current file has no `shiny` entry, which means Pyodide was just unpacked
(Pyodide 0.28 dropped `info.version`, so versions cannot be compared). This assumes Pyodide
never ships shiny. A current file that cannot be read raises an error rather than replacing
the saved copy.

Dependency filtering (`_filter_requires`): any requirement with a `;` marker is dropped, except
`platform_system == "Emscripten"` (kept for mizani's tzdata). Names in `AVOID_DEPEND_PACKAGES`
(`contextvars`, `websockets`, `ipykernel`, `widgetsnbextension`, `typing`, `python`) are never
listed as dependencies; the check uses the PEP 503 name. The `imports` value for PyPI packages
is guessed from the name PyPI reports, not the PEP 503 key, so dots survive (`python-` and `-py`
stripped, `-` to `_`).

A lockfile package that Pyodide also ships replaces Pyodide's entry, even when the lockfile
version is older. `update_pyodide_pyodide_lock_json` prints `<name> (replaces Pyodide's <version>)`
for each one, so check the `make all` output after a Pyodide bump.

## How submodule wheels get their version

The `Makefile` helper `_get_version` greps `^__version__ = ` in `__version.py`, `__init__.py`, or
`_version.py` of each package and builds file names like
`shiny-$(SHINY_VERSION)-py3-none-any.whl`. `uv build --wheel` builds them into `packages/`.
Because the rules are keyed on that file name:

- An uninitialized submodule gives an empty version and a broken file name.
- New submodule code with the same `__version__` does not rebuild the wheel in `make all`; use
  `make packages`.
- The lockfile records whatever version the wheel's metadata reports.

`make submodules` also fetches full history and tags for py-shiny, so version tooling that reads
git tags can work in that checkout.

## libsass

libsass has compiled code, so it is not a PyPI pure-Python wheel. It is built for Pyodide in
gadenbuie/libsass-python, and the Makefile downloads `$(LIBSASS_WHEEL)` (currently
`libsass-0.23.0-cp314-abi3-pyemscripten_2026_0_wasm32.whl`) from `pkg.garrickadenbuie.com` into
`packages/`. In `shinylive_requirements.json` it is a `local` package, so it is handled like the
submodule wheels from there on. The file name encodes the Python version and Pyodide ABI; when a
Pyodide bump changes either, a new wheel must be built in that repo (its `pyodide.yml` workflow)
and `LIBSASS_WHEEL` updated. `make clean-packages` deletes it too; `make all` downloads it again.

## Older shiny versions: earlier shinylive releases

`shiny_versions.json` has a hand-edited `python_releases` map: minor -> `{release, shiny, pyodide, python}`,
for example `"1.8": {"release": "v0.10.15", "shiny": "1.8.0", "pyodide": "0.27.7", "python": "3.12"}`. Today 1.6
to 1.8 come from releases v0.10.13 to v0.10.15, on Pyodide 0.27.7 (Python 3.12), and 1.9 from
v0.11.0, on Pyodide 314.0.7 (Python 3.14). Each minor has one entry, so v0.10.16 (1.9.0 on Python
3.12) is not listed. The list keeps five minors with the bundled shiny: when a new minor is
bundled, add the release that shipped the previous one and drop the oldest entry. The `python`
map is these releases plus one entry for the bundled shiny (`shinyVersions.md`). `bundled_python`
is the Python (major.minor) of the bundled Pyodide, which `update_shiny_versions.py` reads from
`build/shinylive/pyodide/pyodide-lock.json`. The picker shows these Python versions.

`scripts/fetch_shiny_releases.py` (`make shiny_releases`, part of `make all` after
`update_pyodide_lock_json`) builds them into the site:

- It groups the releases by Pyodide version. Each group gets one folder,
  `build/shinylive/pyodide-<pyodide>/`, and folders for a Pyodide no release uses any more are
  deleted.
- For each release it downloads
  `https://github.com/posit-dev/shinylive/releases/download/<tag>/shinylive-<version>.tar.gz`
  into a temp folder, extracts only `shinylive/pyodide/`, and deletes the archive. The finished
  folder is saved in `downloads/shiny-releases/`, keyed by `python_releases`, and copied from there
  by later builds, so the archives are downloaded only when `python_releases` changes (CI caches
  `downloads/shiny-releases` and `downloads/pyodide-lock-*.json`).
- It fails if the release has another Pyodide or shiny than the entry says. The Pyodide version
  is `info.version` in the release's `pyodide-lock.json` (Pyodide 0.27), or else the `version` in
  its `pyodide/package.json` (Pyodide 314's lock does not name it). A stock lock without
  `info.version` must have the same `info` (ABI, platform, Python) as the release's lock.
- It downloads stock Pyodide's lock,
  `https://cdn.jsdelivr.net/pyodide/v<pyodide>/full/pyodide-lock.json`, into
  `downloads/pyodide-lock-<pyodide>.json` (once). A package in the release's lock whose
  `file_name` and `sha256` match stock's entry gets the absolute CDN URL as its `file_name`, and is
  not copied (nor its `.metadata`). Pyodide 0.27.7 resolves `file_name` with
  `new URL(file_name, indexURL)`, so it fetches these from jsDelivr (which sends CORS and CORP
  headers, so the page's COEP `require-corp` allows them). So an older shiny version needs
  `cdn.jsdelivr.net` to be reachable when the app runs; there is no fallback to local copies.
  The bundled shiny does not: its `pyodide/` folder holds every package.
- Exception: a stock wheel that carries shared libraries in a `<name>.libs/` folder (fiona, h5py,
  netcdf4, pyheif, rasterio, shapely) stays local. Pyodide 0.27 searches
  `<site-packages>/<file_name before the first "-">.libs` for them, which a URL breaks: shapely
  from the CDN fails with `ImportError: dynamic module does not define module export function`.
  numpy, pandas, and scipy (with `openblas` from the CDN) load fine from the CDN.
- It copies the runtime files, plus only the `.whl` and `.zip` files the release's lock lists by a
  local name (and their `.metadata`), plus `python_stdlib.zip`. The release's lock is written as
  `pyodide-lock-shiny-<minor>.json`; its own `pyodide-lock.json` and `pyodide-lock.orig.json` are
  not copied.
- Releases in one folder share files. When two releases ship one file name with different bytes
  (a locally built wheel such as faicons), the later release's copy goes in a `<tag>/` subfolder,
  and that release's lock `file_name` points there. A wheel with a `<name>.libs/` folder cannot
  move there (Pyodide 0.27 would not find its libraries), so the script fails instead.
- A `build/.shiny-releases-pyodide-<version>.json` stamp (outside the site) records the releases
  the folder was built from and a `STAMP_FORMAT` number; when both are unchanged the folder is not
  copied again. Raise `STAMP_FORMAT` when the copy logic changes.
- Archives and stock locks in `downloads/` that no listed release uses are deleted. CI caches
  them under a key made from the release tags only (a tag fixes its Pyodide version), so other
  edits to `shiny_versions.json` reuse the cache.

The Pyodide 0.27.7 folder is about 105 MB (it was 693 MB before stock packages came from the CDN).
It ends up only in `_shinylive/py` (`make _shinylive` drops Pyodide from `_shinylive/r`), and the
site must stay under the GitHub Pages 1 GB limit (in Dec 2026 it is about 500 MiB in all),
but `make dist` removes `pyodide-[0-9]*` from its copy, so the assets release (and so
`shinylive export` and Quarto) carries only the bundled shiny.

At runtime, `initPyodide` loads a release's minor from that folder, with the folder's own
`pyodide.mjs` as the loader (`pythonEngine.md`).

Adding a release: once a shinylive release carries a py-shiny that main has moved past, add its
entry to `python_releases` (minor, tag, exact shiny, and the Pyodide and Python (major.minor) versions from its lock). Then
`make all` copies it in and lists it in `python`. `update_shiny_versions.py` refuses to run when
the bundled shiny's key is also a release's key, so the entry for a minor must be added only after
the bundled dev build has moved on to the next minor. When the bundled shiny is itself a release
(the submodule on a tag), the earlier shinylive release of that minor must be removed; once
`main` moves on, list the newer shinylive release that bundled it instead.

## `scripts/check_shiny_bundle.py`

`make check_shiny_bundle`, run by `make all` after `shiny_releases`. Stdlib-only. For Python it
checks:

- that `shiny_versions.json`'s `python` map has exactly one entry that is not in `python_releases`
  (the bundled shiny);
- that `pyodide/pyodide-lock.json` has that exact shiny, and that each release's
  `pyodide-<pyodide>/pyodide-lock-shiny-<minor>.json` has its shiny;
- that each of those locks has the Python that `bundled_python` or the release's `python` names;
- in each of those locks, that every `depends` name is in the lock (compared after PEP 503
  normalizing, since Pyodide's own lock spells some names with `_` or `.`), and that every file
  is on disk, except Pyodide's test archives (`*test*.tar`, `*-tests.zip`) and, in a release
  lock only, URLs under that release's Pyodide CDN folder (`CDN_URL` from
  `fetch_shiny_releases.py`). Any other URL is a problem.

## `.github/workflows/update_shiny.yml`

Runs weekly and on demand. It runs `make submodules`, then, on a manual run only,
`make submodules-pull-shiny` (moves `packages/py-shiny` to the tip of py-shiny `main`), then
`make all`. The weekly run keeps the py-shiny that `main` has, so py-shiny moves only when someone
starts the workflow by hand. On a fresh runner there are no wheels, so the Shiny wheel is built, `update_packages_lock_local` rewrites the shiny entry and
adds any new dependencies, and `update_shiny_versions` lists the new shiny in `shiny_versions.json`.
It does not run
`make update_packages_lock`, so PyPI pins stay as they are. When `shiny_versions.json`,
`shinylive_lock.json`, or `packages/py-shiny` changed, it opens or updates a pull request from the
`update-shiny-versions` branch. Details are in `ciAndRelease.md`.

## Updating example apps

py-shiny's docs and `api-examples/` on `main` can describe APIs the bundled wheel does not have
yet, because the submodule is only moved forward by `update_shiny.yml`. For example,
`@render.download_button` appeared on `main` before it was in the bundled wheel, and switching an
example to it would have broken that example.

Examples have no shiny pin, so they run the bundled shiny. Before replacing an API in an example,
check that the replacement exists in the bundled version: look up the version in
`shinylive_lock.json` (or the submodule's `__version__`), and inspect the symbol in an environment
with that version installed. An example that pins an older shiny runs on that release's Pyodide
(Python 3.12) on the site, but on the bundled shiny in an export.

`make test-deps` installs Shiny from the same submodule, so the test controllers match the markup
the bundled Shiny renders.
