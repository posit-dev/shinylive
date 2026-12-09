---
title: CI and Release
description: What each GitHub Actions workflow in .github/workflows/ runs and when, which tests gate the deploys to shinylive.io (from `deploy`) and GitHub Pages (from `main`), how update_shiny.yml moves the R versions weekly and the bundled py-shiny on a manual run, through a pull request, the cache of the earlier releases' finished Pyodide folders, and how a release is cut, its bundle uploaded, and later added to python_releases. Read before changing a workflow, debugging a red check, or making a release.
---

# CI and Release

There are five workflows. Only `build.yml` deploys anything. The three test workflows build their
own copy of shinylive and have no link to `build.yml`, so they can fail without blocking a deploy.

| Workflow (file) | Triggers | Gates a deploy? |
| --- | --- | --- |
| Build and deploy shinylive (`build.yml`) | push to `main` or `deploy`, PR to `main`, release published | yes, it is the deploy |
| Test example apps (`test-apps.yml`) | push to `main`, any PR | no |
| Test the loader (`test-loader.yml`) | push to `main`, any PR | no |
| Test with the shinylive packages (`test-packages.yml`) | push to `main`, any PR, weekly | no |
| Update shiny versions (`update_shiny.yml`) | weekly and manual (`workflow_dispatch`) | no; it opens a PR |

`test-apps.yml`, `test-loader.yml`, and `test-packages.yml` have a `concurrency` group that cancels the run for an older
commit on the same PR. `build.yml` has none.

Every workflow that runs `make all` (`build.yml`, `test-apps.yml`, `test-loader.yml`,
`test-packages.yml`, `update_shiny.yml`) first restores an `actions/cache` of `downloads/shiny-releases` (and the stock
Pyodide locks), keyed on a hash of `python_releases` and of `scripts/fetch_shiny_releases.py`.
These are the finished `pyodide-<version>/` folders of the older Python shiny versions, which
`make shiny_releases` copies instead of downloading the release archives again
(`pythonPackageVersions.md`). There are no restore-keys: a changed list builds from the archives.

## build.yml

Four jobs: `test-unit` and the `test-site` matrix run side by side; `build` waits for both, then
`deploy-gh-pages` waits for `build`.

**`test-unit`** needs no build. It runs `npm ci`, `npm run type-check` (`tsc --noEmit`), lint, the
format check, on Python 3.11, `make test-scripts` (pytest over the tests for the build scripts in `scripts/`),
then `npm run test:unit:coverage` (jest with coverage). A failure here stops the deploy.

Coverage is enforced per file. `coverageThreshold` in `jest.config.js` uses a glob key, so jest
checks each loaded file on its own against 85% for statements, branches, functions, and lines, and
the coverage step fails if any file is below. Then, even after a failure:

1. `testing-helpers/coverage-below.js` reads `coverage/coverage-summary.json` and writes a markdown
   table of the files and metrics below the threshold (empty when none are). A non-empty report goes
   to the run summary.
2. On a `pull_request` from a branch in this repo (`REPORT_COVERAGE`; fork PRs get a read-only
   token), `marocchino/sticky-pull-request-comment` (pinned by SHA, header `jest-coverage-report`)
   posts the report as one PR comment when it is non-empty, and deletes that comment when it is
   empty. A PR that meets the threshold has no coverage comment.

**`test-site`** is a matrix of `shard: [1, 2, 3, 4]` with `fail-fast: false`. Each job runs
`make submodules`, `make all` (with `GOOGLE_TAG_MANAGER_ID` set, as for the deployed build), then
`make test-site` with `SITE_SHARD=<n>/4`, which the Makefile turns into `--shard=<n>/4` (the same
`_ShardPlugin` as the example suite). So a broken editor, URL loading, static export, or shiny
version selection (`tests/test_site_shiny_version.py`) stops the deploy. The site tests boot an
engine each and run one at a time, so in one job they took about nine minutes; a second
`make all` per shard costs about two. Reports upload as `test-site-report-<n>` even on failure.

**`build`** (Python 3.11) does not run on `pull_request` events: a PR deploys nothing, and the
`test-site` jobs have already run `make all`. Otherwise it runs `make submodules` and `make all`
(with `GOOGLE_TAG_MANAGER_ID` set). `make all` here leaves `R_SHINY_IMAGE_BASE_URL` empty, so the
deployed R site has one shiny version. Then, depending on the ref and event:

- **`refs/heads/deploy` → shinylive.io.** Assumes the AWS role `ShinyliveDeploy`, gzips
  `_shinylive/r/shinylive/webr/R.wasm`, runs `aws s3 sync _shinylive s3://shinylive.io --delete`,
  fixes the content types of the webR `*.data`, `*.so` (wasm), and `*.js.metadata` files, uploads the
  gzipped `R.wasm` with `content-encoding: gzip`, and invalidates the CloudFront cache.
- **`refs/heads/main` → GitHub Pages artifact.** Uploads `_shinylive/` with
  `actions/upload-pages-artifact`.
- **`release` event → bundle.** See "Release" below.

**`deploy-gh-pages`** runs only on `refs/heads/main`, after `build`, and publishes the artifact with
`actions/deploy-pages` (environment `github-pages`, so posit-dev.github.io/shinylive).

PRs run `test-unit` and `test-site`; `build` shows as skipped, and `pr-done.yml` counts a skipped
check as passing. `pr-done` waits 60 s for the other check runs to appear, then polls every 20 s.
A job with `needs:` gets its check run only when its dependencies end, so `pr-done` can pass
without seeing it; that is safe only while no such job runs on PRs.

## test-apps.yml

- **`examples-check-index`** runs `make examples-check-index`: every example on disk must be listed
  in `examples/index.json`. No build needed.
- **`test-examples`** is a matrix of `engine: [py, r]` × `shard: [1, 2, 3, 4]`, eight jobs, with
  `fail-fast: false`. Each job runs `make submodules` and `make all`, then `make test-examples` with
  `EXAMPLES_ENGINE` and `EXAMPLES_SHARD=<n>/4`. The Makefile turns these into
  `-m "examples and <engine>"` and `--shard=<n>/4`; the shard plugin is `_ShardPlugin` in
  `tests/conftest.py`. On CI (`CI` set) failed tests get one rerun, except failures matching
  "shinylive socket shim missing". Reports upload as `test-examples-report-<engine>-<shard>`.

The split is by engine first because R examples take much longer than Python ones; sharding a
mixed list would leave one shard much slower than the rest. One job per shard gives each Pyodide or
webR boot a whole runner's memory.

## test-loader.yml

One job, `test-loader`: `make submodules`, `make all`, `make test-loader` (`-m loader`), and the
`test-loader-report` artifact. `make test-site` (`site and not loader`) and `make test-loader`
together cover every `site` test. The loader tests are split out because they are slow, which keeps
them off the deploy path.

## test-packages.yml

One job, `test-packages`, checks that the R and Python `shinylive` packages still work with this
commit's build. It moved here from r-shinylive's `integration` job, which built shinylive `main`
instead of the change under test. After `make all`:

1. Checks out posit-dev/r-shinylive `main` into `r-shinylive/` and installs it with its
   dependencies (`r-lib/actions`). Installs py-shinylive from GitHub `main`: its last release pins
   its own assets version and ignores `SHINYLIVE_ASSETS_VERSION`.
2. `shinylive::assets_install_copy(".")` copies `build/` into the assets cache as
   `shinylive-<package.json version>`. Both packages read the same cache folder.
3. With `TEST_ASSETS=TRUE` and `SHINYLIVE_ASSETS_VERSION` set to that version, runs
   `testthat::test_local("r-shinylive")`.
4. Adds the quarto-ext/shinylive extension to `.github/package-tests/quarto/`, renders
   `shinylive.qmd` (one `shinylive-r` and one `shinylive-python` block), and `cmp`s the page's
   `shinylive.js` with `build/shinylive/shinylive.js`, so the page must carry this build.

A package warns when the build's version is outside its default series (such as when
`package.json` moves to a new minor first); that is expected. The file is rendered by name because a project render skips files under a dot-folder
such as `.github`. The doc sets `engine: markdown`, so Jupyter is not needed. The weekly run catches
changes on the packages' side.

## update_shiny.yml

Runs weekly and on demand. It never pushes to `main`. Steps:

1. Records the tip of the `update-shiny-versions` branch (empty if it does not exist).
2. `make submodules`. On a manual run (`workflow_dispatch`) only, `make submodules-pull-shiny`
   then moves `packages/py-shiny` to the tip of py-shiny `main`. The weekly run keeps the py-shiny
   that `main` has.
3. `make all`. It builds the shiny wheel, refreshes the local entries of `shinylive_lock.json`,
   lists the new shiny in the `python` map of `shiny_versions.json` (a dev build under the next
   minor), and runs `check_shiny_bundle`. PyPI pins are not re-resolved.
4. `scripts/update_shiny_versions.py` recomputes the R window from CRAN.
5. If `shiny_versions.json`, `shinylive_lock.json`, or `packages/py-shiny` changed, commits them
   to `update-shiny-versions` and force-pushes with a lease on the tip from step 1, so the push
   fails if someone pushed to the branch during the run. It then edits the title and body of the
   open PR from that branch, or creates one against `main`. The title is
   "build: pull the latest py-shiny" when `packages/py-shiny` moved, else
   "build: move the bundled R shiny versions forward".
6. While the PR from that branch is open, the run stops before step 5 rewrites the branch when the
   branch has a commit the workflow did not make, such as a maintainer's fix or amend on the PR.
   A weekly run also stops when the open PR moves `packages/py-shiny`, since rebuilding the branch
   without the pull would drop it. It logs a warning. Once the PR is merged or closed, the next run
   rebuilds the branch.

The checkout sets `persist-credentials: false`; only the push and the `gh` calls use a token. A PR
opened with the default `github.token` triggers no `pull_request` workflows, so the workflow uses
the repository secret `UPDATE_SHINY_TOKEN` (a fine-grained PAT with contents and pull-requests
write) when it exists, and falls back to `github.token`, in which case the PR has no checks.

## Release

The external Python and R `shinylive` packages and the Quarto extension use a versioned bundle
attached to a GitHub release (what is in it: `quartoAndExport.md`). The step-by-step procedure
is the `release-shinylive-assets` skill (`.agents/skills/release-shinylive-assets/`).

On their `main` branches, both packages pick up every patch release in their default series
(`SHINYLIVE_ASSETS_VERSION_DEFAULT`, such as `"0.10.*"`) with no package release; older releases
of them (py-shinylive 0.8.13, r-shinylive 0.5.0) pin one exact version instead. So once released
from `main`, a patch release reaches every export and Quarto user at once; a change to the bundle's shape (a new Pyodide, webR, or Python) needs a minor
release, which users get only after the packages move their series.

A release PR is titled `release: vX.Y.Z` (for example
[posit-dev/shinylive#253](https://github.com/posit-dev/shinylive/issues/253) for v0.10.16). It
always bumps `"version"` in `package.json` and the matching lines in `package-lock.json`. Some
also move PyPI pins in `shinylive_requirements.json` and `shinylive_lock.json` (run
`make check-packages` to see which are behind), or update
examples and tests for a new Shiny version (for example
[posit-dev/shinylive#249](https://github.com/posit-dev/shinylive/issues/249)). The bundled py-shiny
moves through `update_shiny.yml` PRs. There is no changelog file.

A release's tarball is also where the site gets that release's py-shiny later. Once main has moved
past the py-shiny a release carries, add the release to `python_releases` in
`shiny_versions.json` (minor, tag, exact shiny, Pyodide and Python versions), so the site keeps offering that
shiny version (`pythonPackageVersions.md`).

After the PR merges, publishing a GitHub release runs `build.yml` with `event_name == 'release'`. In
the `build` job, which runs after the `test-site` jobs pass and then runs `make all`:

1. **Check that version number matches release tag**: `github.ref` must equal
   `refs/tags/v<package.json version>`, so tag `v0.10.16` needs `"version": "0.10.16"`. A mismatch
   fails the job.
2. `make dist`: copies `build/` to `shinylive-<version>/`, removes the `pyodide-<version>/`
   folders of earlier releases and the wheels that `pyodide-lock.json` does not list, and writes
   `dist/shinylive-<version>.tar.gz` (`buildPipeline.md`). `dist` only depends on `buildjs`, so it
   relies on the `make all` that ran earlier for Pyodide, webR, and the wheels. The tarball carries
   one py-shiny, the bundled one, and also contains `shinylive/shiny_versions.json` and
   `shinylive/shiny_version_cases.json`.
3. `svenstaro/upload-release-action` uploads `dist/*.tar.gz` to the release, overwriting any file
   with the same name.

A release does not deploy shinylive.io. That happens only when the `deploy` branch is pushed.
