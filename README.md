# Shinylive

Code for deploying Shiny applications that will run completely in the browser, using Pyodide and webR (Python and R compiled to WebAssembly).

- Current semi-stable version (deployed from `deploy` branch of this repo):
  - R: https://shinylive.io/r/examples/
  - Python: https://shinylive.io/py/examples/
- Latest dev version (deployed from `main` branch of this repo):
  - R: https://posit-dev.github.io/shinylive/r/examples/
  - Python: https://posit-dev.github.io/shinylive/py/examples/

## Prerequisites

Building Shinylive requires NodeJS and [uv](https://docs.astral.sh/uv/getting-started/installation/), which `make` uses to create the Python virtual environment in `venv/`.

## Build instructions

You must first initialize the git submodules. This only needs to be done once:

```bash
make submodules
```

After that, you can simply run `make all`:

```bash
make all
```

To build and serve the live Python Examples page:

```bash
make serve
```

To build and serve the live R Examples page:

```bash
make serve-r
```

This will also watch the source files in `src/` for changes, and will rebuild and auto-reload the web page when the files change.

To build the shinylive.tar.gz distribution file:

```bash
make dist
```

You may occasionally need to clean out the built artifacts and rebuild:

```sh
make clean
make submodules
make all
```

You can see many of the `make` targets by just running `make`:

```
$ make
submodules             Update git submodules to commits referenced in this repository
submodules-pull        Pull latest changes in git submodules
all                    Build everything _except_ the shinylive.tar.gz distribution file
dist                   Build shinylive distribution .tar.gz file
node_modules           Install node modules
pyodide_packages_local Copy local package wheels to the pyodide directory
buildjs                Build JS resources from src/ dir
buildjs-prod           Build JS resources for production (with minification)
watch                  Build JS resources and watch for changes
serve                  Build JS resources, watch for changes, and serve site
serve-prod             Build JS resources for production, watch for changes, and serve site
buildjs-r              Build JS resources with webR as the default engine
buildjs-prod-r         Build JS resources for production with webR as the default engine
serve-prod-r           Build JS resources for production and serve site with webR as the default engine
serve-r                Build JS resources and serve site with webR as the default engine
packages               Build the shiny wheel from the py-shiny submodule
update_packages_lock   Update the shinylive_lock.json file, based on shinylive_requirements.json
update_packages_lock_local Update the shinylive_lock.json file, but with local packages only
retrieve_packages      Download packages in shinylive_lock.json from PyPI
update_pyodide_lock_json Update pyodide/pyodide-lock.json to include packages in shinylive_lock.json
create_typeshed_json   Create the typeshed.json file which will be used by the shinylive type checker
copy_pyright           Copy src/pyright files to build directory
clean-packages         Remove built wheels from the packages/ directory
clean                  Remove all build files
distclean              Remove all build files, venv/, and downloads/
check_shiny_bundle     Check the built locks, wheels and images against shiny_versions.json
examples-check-index   Check that every example on disk is listed in examples/index.json
update_shiny_versions  Recompute shiny_versions.json: R from CRAN, Python from the releases and the lock
test-scripts           Run the tests for the Python build scripts in scripts/; needs no build
type-check             Type-check everything, including the unit tests (swc does not check types)
test-unit              Run the TypeScript unit tests (jest); needs no build and no Python
test-unit-coverage     Run the TypeScript unit tests and report coverage
test-deps              Install the Python dependencies for the tests in tests/
test-examples          Run the smoke and intent tests for every example app (needs `make all`)
test-examples-intent   Run only the example app intent tests (needs `make all`)
test-site              Run the site and static export tests (needs `make all`)
test-loader            Run the loader status and failure-mode tests (needs `make all`)
```

## Testing

There are two suites, split by what they need to run.

### TypeScript unit tests (jest)

Pure logic in `src/` -- parsing, encoding, path handling, the pieces that don't need a browser. They need no build and no Python, and the whole suite runs in about a second.

```bash
make test-unit
```

`make` installs dependencies first if they're stale. To skip that, or to leave jest running on a watch loop, use the scripts directly:

```bash
npm run test:unit
npm run test:unit:watch
```

Tests live next to the code they cover, as `src/**/*.test.ts` and `src/**/*.test.tsx`. The runner is configured in `jest.config.js`: jsdom for a DOM, `@swc/jest` to strip TypeScript, and the stubs in `testing-helpers/` for CSS and asset imports and for the browser globals jsdom lacks. swc does not type-check, so `make type-check` is what checks the tests' types, alongside the rest of `src/`. CI runs it in the same job as the tests, and a failure blocks the build.

Anything that needs a real browser, a running app, or Pyodide/webR belongs in the app tests below rather than here.

#### Coverage

```bash
make test-unit-coverage
```

The run prints a note under the table saying what the figures cover, because the number on its own is easy to misread -- see below.

Each file the tests load must reach 85% on its own for statements, branches, functions, and lines (`coverageThreshold` in `jest.config.js`). Below that, the run fails, locally and in CI. On a pull request, CI then posts a comment listing the files and metrics below the threshold, and deletes it once they are fixed. When every file meets the threshold there is no comment. 85% is the floor; the aim is still 100% (see `AGENTS.md`).

To exclude a line that can't be reached -- a defensive branch the types rule out, say -- mark it in the source:

```ts
/* v8 ignore next 3 */
if (thisCannotHappen) {
  return fallback;
}
```

Note the dialect. Coverage runs through v8, so it honours c8's `/* c8 ignore next */` and `/* v8 ignore next */` (plus `start`/`stop` to bracket a region), and _not_ istanbul's `/* istanbul ignore next */`, which is silently ignored. It has to be a `/* */` block comment; `//` does not work.

Coverage is collected only for the files the tests load, so the total moves as files enter and leave the suite. That is why the threshold applies to each file, not the total. It also says nothing about the roughly 85% of `src/` that is React, the editor and the engine proxies, which the app tests below cover instead.

### App tests (pytest driving Playwright)

Real browsers against the built `_shinylive/` output. Two halves, split by marker: the `examples` tests load every app in `examples/` and check for tracebacks, warnings, output errors and console errors -- driving each through its inputs, in the intent tests -- while the `site` tests cover the editor, apps loaded from a URL, and static exports.

```bash
make test-deps             # once
make all                   # the tests drive the built output
make test-examples         # every example app
make test-examples-intent  # only the intent tests
make test-site             # editor, URL loading, static export
```

See [tests/README.md](tests/README.md) for what each suite covers, the conventions to follow when adding to them, and `EXAMPLES_ENGINE` / `EXAMPLES_SHARD` for running part of the suite.

## Pulling changes

After pulling changes to the parent repo, you may need to tell it to update submodules.

```bash
git pull
make submodules
```

## Adding new packages or updating package versions

The `shinylive_lock.json` file lists specific versions of packages which will be included in the Shinylive distribution (in addition to the base Pyodide packages). This file is generated from `shinylive_requirements.json`.

If you add a package to `shinylive_requirements.json`, or want to update package versions, the lockfile must also be regenerated:

```
make update_packages_lock
```

`shiny_versions.json` lists the shiny versions an app can pick, for each language. The build, the runtime and the version picker all read this file.

- Python: each shiny version runs on exactly one Pyodide. The build bundles one py-shiny, built from the `packages/py-shiny` submodule (usually py-shiny's `main` branch, or a release tag such as `v1.9.0` when the site should show no dev version), on the Pyodide set in the `Makefile`. A dev build is listed under the next minor version, since it is the next release in the making (`1.9.1.dev30` is listed as `1.10`). Older versions come from earlier shinylive releases, listed by hand in `python_releases` (minor version, release tag, shiny version, Pyodide version, Python version). `make shiny_releases` (part of `make all`) downloads each release's `shinylive-<version>.tar.gz` into `downloads/` and copies its Pyodide files into `build/shinylive/pyodide-<pyodide version>/`. These folders are for the site only: `make dist` leaves them out, so exports and Quarto have only the bundled shiny. When main moves past a released py-shiny, add that shinylive release to `python_releases`.
- R: the newest patch release of each of the last five minor versions on CRAN. `make update_shiny_versions` recomputes them, and the "Update shiny versions" workflow does the same weekly and opens a pull request. Only a manual run of that workflow also pulls py-shiny's `main` and rebuilds the lock.

The R versions are available only in a bundle built with `R_SHINY_IMAGE_BASE_URL` set (see the `Makefile`): the build then downloads one webR library image per bundled R shiny minor version. With it empty (the default), the bundle has a single R library image, and every R app runs on it with no version picker.

## File overview

This an overview of some of the important files and directories in this project.

```
├── shinylive_requirements.json # List of packages to add on top of standard Pyodide installation.
├── shinylive_lock.json    # Lockfile generated from shinylive_requirements.json.
├── shiny_versions.json    # The shiny versions an app can pick, for each language.
├── shiny_version_cases.json # Pin resolution cases for the resolver's jest tests.
├── build                  # Generated JS/CSS/wasm components for shinylive (not committed to repo)
│   └── shinylive
│       ├── pyodide        # Pyodide with the bundled shiny.
│       └── pyodide-*      # Pyodide of earlier releases, with one pyodide-lock-shiny-<minor>.json per shiny minor (site only).
├── examples               # Shiny app examples used in Examples browser
├── packages               # Git submodule for py-shiny, used to build the shiny wheel.
│   └── py-shiny
├── export_template        # Files used for deployment via `shinylive deploy`
├── scripts
│   ├── fetch_shiny_releases.py # Copies the Pyodide of each release in python_releases into build/.
│   └── pyodide_packages.py # Script for downloading PyPI packages and inserting
│                           #   package metadata into pyodide's package.json.
│
├── src                    # TypeScript source files.
├── site                   # Example web site with shinylive, served by `make serve`.
└── _shinylive             # Directory containing files that are deployed to shinylive.io.
```
